"""Durable transcript processing, scope snapshots and simulated proposal delivery."""
import asyncio
import json
import logging
import re
from contextlib import contextmanager
from time import perf_counter, time
from uuid import uuid4

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

from ai_assistant_shared.db import get_db
from ai_assistant_shared.model_policy import ModelLimitError
from meeting_intelligence.agents import (
    AgentTools, ClarificationAgent, EstimationAgent, InvalidAgentOutput, ProposalAgent,
    blocked, evidence_offset, transcript_chunks,
)


logger = logging.getLogger(__name__)

@contextmanager
def meeting_db(settings, write=False):
    with get_db(settings.meeting_intelligence_db_path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db


def require_row(db, table, identifier):
    sql = {
        "meetings": "SELECT * FROM meetings WHERE id=?",
        "requirements": "SELECT * FROM requirements WHERE id=?",
        "proposals": "SELECT * FROM proposals WHERE id=?",
    }
    row = db.execute(sql[table], (identifier,)).fetchone()
    if not row:
        raise HTTPException(404, "Record not found")
    return row


def init_workflow(settings):
    # Phase 4 databases retain their original tables and documents.
    with meeting_db(settings, write=True) as db:
        def extend(table, columns):
            existing = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
            for name, sql_type in columns.items():
                if name not in existing:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}")

        extend("meetings", {"project_id": "TEXT", "baseline_version": "INTEGER",
                            "source_kind": "TEXT NOT NULL DEFAULT 'unlabeled'"})
        extend("scope_versions", {"meeting_id": "TEXT"})
        extend("requirements", {"scope_key": "TEXT", "metadata": "TEXT NOT NULL DEFAULT '{}'"})
        extend("task_estimates", {"task_key": "TEXT"})
        extend("proposals", {"scope_version": "INTEGER", "rejected_by": "TEXT", "rejection_reason": "TEXT"})
        db.execute("""CREATE TABLE IF NOT EXISTS meeting_transcripts (
            meeting_id TEXT NOT NULL REFERENCES meetings(id), position INTEGER NOT NULL, text TEXT NOT NULL,
            PRIMARY KEY(meeting_id,position))""")
        db.execute("""CREATE TABLE IF NOT EXISTS meeting_jobs (
            id TEXT PRIMARY KEY, meeting_id TEXT NOT NULL UNIQUE REFERENCES meetings(id),
            status TEXT NOT NULL, stage TEXT NOT NULL, lease TEXT, lease_until REAL, error TEXT,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS meeting_checkpoints (
            job_id TEXT NOT NULL REFERENCES meeting_jobs(id), step TEXT NOT NULL, value TEXT NOT NULL,
            PRIMARY KEY(job_id,step))""")
        db.execute("""CREATE TABLE IF NOT EXISTS meeting_metrics (
            id INTEGER PRIMARY KEY, meeting_id TEXT NOT NULL, operation TEXT NOT NULL, prompt_version TEXT NOT NULL,
            provider TEXT, model TEXT, outcome TEXT NOT NULL, latency_ms INTEGER NOT NULL,
            input_tokens INTEGER, output_tokens INTEGER, estimated_usd REAL, cached INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS proposal_deliveries (
            proposal_id TEXT PRIMARY KEY REFERENCES proposals(id), simulated INTEGER NOT NULL CHECK(simulated=1),
            delivered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")


def latest_scope(db, project_id):
    return db.execute("SELECT * FROM scope_versions WHERE project_id=? ORDER BY version DESC LIMIT 1",
                      (project_id,)).fetchone()


def snapshot(db, project_id, version):
    row = db.execute("SELECT * FROM scope_versions WHERE project_id=? AND version=?", (project_id, version)).fetchone()
    if row is None:
        raise HTTPException(404, "Scope version not found")
    return json.loads(row["requirements_snapshot"])


def meeting_scope(db, meeting_id):
    row = db.execute("SELECT * FROM scope_versions WHERE meeting_id=? ORDER BY version DESC LIMIT 1",
                     (meeting_id,)).fetchone()
    if row is None:
        raise HTTPException(409, "Process the meeting before requesting its scope")
    return row, json.loads(row["requirements_snapshot"])


def compare_scope(base, current):
    before = {item["key"]: item for item in base if item["priority"] != "won't"}
    after = {item["key"]: item for item in current if item["priority"] != "won't"}
    fields = ("requirement", "priority", "category", "acceptance")
    return {
        "added": [item for key, item in after.items() if key not in before],
        "modified": [{"baseline": before[key], "current": item} for key, item in after.items()
                     if key in before and any(before[key].get(field) != item.get(field) for field in fields)],
        "removed": [item for key, item in before.items() if key not in after],
        "out_of_scope": [item for item in current if item["priority"] == "won't"],
    }


def apply_decisions(baseline, events):
    items = {item["key"]: item for item in baseline}
    touched = set()
    for event in events:
        key, action = event["key"], event["action"]
        old = items.get(key)
        quote = " ".join(source["quote"] for source in event["source_quotes"])
        explicit_removal = bool(re.search(r"\b(remove|drop|defer|exclude|no longer|out of scope|not (?:required|needed)|do not need|don't need|skip)\b",
                                          quote, re.I))
        if action == "remove" and old and explicit_removal:
            items.pop(key)
            touched.add(key)
        elif (action == "exclude" or event["priority"] == "won't") and (explicit_removal or key.startswith("manual-")):
            items[key] = {**event, "priority": "won't"}
            touched.add(key)
        elif event["priority"] != "won't" and (
            (action == "change" and old) or
            (action == "add" and not old and all(previous["requirement"].casefold() != event["requirement"].casefold()
                                                for previous in items.values()))
        ):
            items[key] = event
            touched.add(key)
        # An unknown change/remove/confirm and a repeated add cannot change prior scope.
    return list(items.values()), touched


class MeetingWorkflow:
    LEASE_SECONDS = 240

    def __init__(self, settings, registry, transport=None):
        self.settings = settings
        self.registry = registry
        self.transport = transport

    def claim(self, meeting_id):
        with meeting_db(self.settings, write=True) as db:
            meeting = require_row(db, "meetings", meeting_id)
            if not (meeting["transcript_text"] or db.execute(
                    "SELECT 1 FROM meeting_transcripts WHERE meeting_id=?", (meeting_id,)).fetchone()):
                raise HTTPException(422, "Upload at least one transcript")
            job = db.execute("SELECT * FROM meeting_jobs WHERE meeting_id=?", (meeting_id,)).fetchone()
            if job and (job["status"] == "completed" or
                        (job["status"] == "running" and job["lease_until"] > time())):
                return dict(job), None
            token = str(uuid4())
            if job:
                job_id = job["id"]
                db.execute("""UPDATE meeting_jobs SET status='running',lease=?,lease_until=?,error=NULL,
                              updated_at=CURRENT_TIMESTAMP WHERE id=?""", (token, time() + self.LEASE_SECONDS, job_id))
            else:
                job_id = str(uuid4())
                db.execute("""INSERT INTO meeting_jobs (id,meeting_id,status,stage,lease,lease_until)
                              VALUES (?,?,'running','extraction',?,?)""",
                           (job_id, meeting_id, token, time() + self.LEASE_SECONDS))
            db.execute("UPDATE meetings SET status='processing',updated_at=CURRENT_TIMESTAMP WHERE id=?", (meeting_id,))
            return dict(db.execute("SELECT * FROM meeting_jobs WHERE id=?", (job_id,)).fetchone()), token

    def check_lease(self, db, job_id, token, stage):
        cursor = db.execute("""UPDATE meeting_jobs SET stage=?,lease_until=?,updated_at=CURRENT_TIMESTAMP
                             WHERE id=? AND lease=? AND status='running' AND lease_until>?""",
                            (stage, time() + self.LEASE_SECONDS, job_id, token, time()))
        if cursor.rowcount != 1:
            raise HTTPException(409, "Meeting job lease ended")

    async def run(self, meeting_id, job_id, token):
        started = perf_counter()
        settings = self.settings
        tools = AgentTools(settings, self.registry)
        outcome = "failed"
        error = "Processing failed. Resume after checking the input and service configuration."
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{settings.knowledge_brain_port}",
                                         timeout=20, trust_env=False, transport=self.transport) as client:
                tools.client = client
                await self.process(meeting_id, job_id, token, tools)
            outcome, error = "completed", None
        except ModelLimitError:
            outcome, error = "paused", "Provider budget reached. Completed steps are saved."
        except (httpx.HTTPError, TimeoutError, KeyError):
            outcome, error = "paused", "A provider or Knowledge Brain is unavailable. Completed steps are saved."
        except (ValidationError, InvalidAgentOutput):
            outcome, error = "paused", "Transcript or model output failed safety or evidence validation."
        except HTTPException as exc:
            error = exc.detail
        except asyncio.CancelledError:
            outcome, error = "paused", "Processing interrupted. Completed steps are saved."
            raise
        except Exception as exc:
            logger.error("Meeting workflow failed: %s", type(exc).__name__)
        finally:
            with meeting_db(settings, write=True) as db:
                if outcome != "completed":
                    changed = db.execute("""UPDATE meeting_jobs SET status=?,error=?,lease=NULL,lease_until=NULL,
                                           updated_at=CURRENT_TIMESTAMP WHERE id=? AND lease=?""",
                                         (outcome, error, job_id, token)).rowcount
                    if changed:
                        db.execute("UPDATE meetings SET status=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                                   (outcome, meeting_id))
            tools.metric(meeting_id, "workflow", started, outcome)

    async def process(self, meeting_id, job_id, token, tools):
        with meeting_db(self.settings, write=True) as db:
            self.check_lease(db, job_id, token, "extraction")
            meeting = dict(require_row(db, "meetings", meeting_id))
            transcripts = [r["text"] for r in db.execute(
                "SELECT text FROM meeting_transcripts WHERE meeting_id=? ORDER BY position", (meeting_id,))]
            if not transcripts:
                transcripts = [meeting["transcript_text"]]
            baseline_version = meeting["baseline_version"]
            project = meeting["project_id"] or meeting_id
            baseline = snapshot(db, project, baseline_version)["items"] if baseline_version else []
            checkpoints = {r["step"]: json.loads(r["value"]) for r in db.execute(
                "SELECT step,value FROM meeting_checkpoints WHERE job_id=?", (job_id,))}
            manual = db.execute("""SELECT * FROM requirements WHERE meeting_id=? AND scope_key LIKE 'manual-%'
                AND version=(SELECT MAX(version) FROM requirements WHERE meeting_id=?) ORDER BY rowid""",
                (meeting_id, meeting_id)).fetchall()
        if any(blocked(text) for text in transcripts):
            raise InvalidAgentOutput("Unsafe transcript")

        def save(step, data, stage):
            with meeting_db(self.settings, write=True) as db:
                self.check_lease(db, job_id, token, stage)
                db.execute("INSERT INTO meeting_checkpoints VALUES (?,?,?)", (job_id, step, json.dumps(data)))

        events = [{
            "key": row["scope_key"], "requirement": row["requirement"], "category": row["category"],
            "priority": row["priority"], "action": "add", "source_quotes": [],
            "acceptance": "", "capability_query": "", "complexity": "unknown",
        } for row in manual]
        seen = set()
        for n, (index, offset, text) in enumerate(transcript_chunks(
                transcripts, self.settings.mi_transcript_chunk_size, self.settings.mi_transcript_overlap)):
            step = f"chunk:{n}"
            if step not in checkpoints:
                candidate_items, _ = apply_decisions(baseline, events)
                context = {
                    "prior_scope": [{"key": item["key"], "requirement": item["requirement"][:110]}
                                    for item in baseline[:40]],
                    "recent_requirements": [{"key": item["key"], "requirement": item["requirement"][:110]}
                                            for item in candidate_items[-12:]],
                    "preceding_transcript_context": transcripts[index][max(0, offset - 500):offset],
                }
                extracted = await tools.extract(meeting_id, text, context)
                data = []
                for item in extracted:
                    start = offset + evidence_offset(item, text)
                    data.append({**item.model_dump(exclude={"quote"}), "source_quotes": [{
                        "meeting_id": meeting_id, "transcript_index": index + 1, "start": start,
                        "end": start + len(item.quote), "quote": item.quote}]})
                save(step, data, "extraction")
            else:
                data = checkpoints[step]
            for item in data:
                source = item["source_quotes"][0]
                identity = (item["key"], source["transcript_index"], source["start"], item["action"])
                if identity not in seen:
                    seen.add(identity)
                    events.append(item)

        current, touched = apply_decisions(baseline, events)
        diff = compare_scope(baseline, current)
        changed = {item["key"] for item in diff["added"]} | {item["current"]["key"] for item in diff["modified"]}
        estimator, clarifier = EstimationAgent(self.settings), ClarificationAgent()
        tasks = []
        start = perf_counter()
        for item in current:
            key = item["key"]
            if key not in touched:
                continue
            step = "capability:" + key
            if item["priority"] == "won't" or item["category"] != "functional":
                verification = {"status": "unknown", "evidence": [], "note": "No product capability asserted."}
            elif step in checkpoints:
                verification = checkpoints[step]
            else:
                with meeting_db(self.settings, write=True) as db:
                    self.check_lease(db, job_id, token, "capability")
                verification = await tools.capability(meeting_id, item["requirement"], item["capability_query"])
                save(step, verification, "capability")
            item["verification"] = verification
            item["questions"] = clarifier.run(item, verification["status"]) if item["priority"] != "won't" else []
            if key in changed:
                tasks.extend(estimator.run(item, verification["status"]))
        tools.metric(meeting_id, "scope", start, "ok" if current else "no_requirements")
        price = estimator.price(tasks)
        quoted = [item for item in current if item["key"] in changed]
        scope, timeline = ProposalAgent().run(meeting["title"], meeting["source_kind"], quoted, diff, tasks, price,
                                               baseline_version is not None)
        self.publish(meeting, job_id, token, project, baseline, current, events, tasks, price, scope, timeline)

    def publish(self, meeting, job_id, token, project, baseline, items, events, tasks, price, scope, timeline):
        with meeting_db(self.settings, write=True) as db:
            self.check_lease(db, job_id, token, "publish")
            latest = latest_scope(db, project)
            if (latest["version"] if latest else None) != meeting["baseline_version"]:
                raise HTTPException(409, "Project scope advanced. Create a follow-up from the latest scope.")
            version = (latest["version"] if latest else 0) + 1
            meeting_id = meeting["id"]
            original = {item["key"]: item.get("requirement_id") for item in baseline}
            req_version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM requirements WHERE meeting_id=?",
                                     (meeting_id,)).fetchone()[0]
            requirement_ids = {}
            for item in items:
                req_id = str(uuid4())
                item["requirement_id"] = req_id
                requirement_ids[item["key"]] = req_id
                verification = item.get("verification", {"status": "unknown", "evidence": [], "note": None})
                db.execute("""INSERT INTO requirements (id,meeting_id,version,parent_id,requirement,category,priority,
                           source_quotes,verified,verification_notes,scope_key,metadata) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                           (req_id, meeting_id, req_version, original.get(item["key"]), item["requirement"],
                            item["category"], item["priority"], json.dumps(item["source_quotes"]),
                            verification["status"] == "supported", verification["note"], item["key"], json.dumps(item)))
                insert_verification(db, req_id, item["requirement"], verification)
            for task in tasks:
                insert_task(db, requirement_ids[task["key"].split(":")[0]], task)
            data = {"items": items, "decisions": events, "tasks": tasks, "price": price,
                    "assumptions": [item["requirement"] for item in items
                                    if item["category"] in {"assumption", "constraint"} and item["priority"] != "won't"]}
            db.execute("""INSERT INTO scope_versions (id,project_id,version,requirements_snapshot,baseline_version,meeting_id)
                       VALUES (?,?,?,?,?,?)""",
                       (str(uuid4()), project, version, json.dumps(data), meeting["baseline_version"], meeting_id))
            if items or (baseline and events):
                add_proposal(db, meeting_id, version, scope, timeline, price)
            db.execute("""UPDATE meeting_jobs SET status='completed',stage='completed',error=NULL,lease=NULL,
                       lease_until=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=? AND lease=?""", (job_id, token))
            db.execute("UPDATE meetings SET status='completed',updated_at=CURRENT_TIMESTAMP WHERE id=?", (meeting_id,))


def insert_verification(db, req_id, requirement, verification):
    identifier = str(uuid4())
    db.execute("""INSERT INTO capability_verifications (id,requirement_id,capability_name,status,evidence,gap_description)
               VALUES (?,?,?,?,?,?)""", (identifier, req_id, requirement, verification["status"],
               json.dumps(verification["evidence"]), verification["note"]))
    return identifier


def insert_task(db, req_id, task):
    db.execute("""INSERT INTO task_estimates (id,requirement_id,task_name,role,estimate_hours,confidence,dependencies,task_key)
               VALUES (?,?,?,?,?,?,?,?)""", (str(uuid4()), req_id, task["task_name"], task["role"],
               task["estimate_hours"], task["confidence"], json.dumps(task["dependencies"]), task["key"]))


def add_proposal(db, meeting_id, scope_version, scope, timeline, price):
    existing = db.execute("SELECT id,version,status FROM proposals WHERE meeting_id=? ORDER BY version DESC LIMIT 1",
                          (meeting_id,)).fetchone()
    version = existing["version"] + 1 if existing else 1
    proposal = str(uuid4())
    db.execute("""INSERT INTO proposals (id,meeting_id,version,parent_id,scope_version,scope_markdown,timeline_markdown,
               cost_estimate,status) VALUES (?,?,?,?,?,?,?,?,'draft')""",
               (proposal, meeting_id, version, existing["id"] if existing else None, scope_version, scope, timeline,
                json.dumps(price)))
    return require_row(db, "proposals", proposal)
