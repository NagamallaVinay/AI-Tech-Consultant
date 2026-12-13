import { useEffect, useRef, useState } from "react";
import axios from "axios";

const api = axios.create({ baseURL: "/api/mi/api/v1" });

interface Meeting {
  id: string;
  title: string;
  status: string;
  source_kind: "recorded" | "synthetic" | "unlabeled";
  baseline_version: number | null;
  project_id: string;
}

interface Job {
  status: string;
  stage?: string;
  chunks: number;
  error?: string;
}

interface Item {
  requirement: string;
  priority: string;
  id: string;
  verified: boolean;
  questions: string[];
  source_quotes: { quote: string; transcript_index: number }[];
  metadata: { verification?: { status: string; evidence: { chunk_id: string; title: string; quote: string }[] } };
}

interface Quote {
  id: string;
  version: number;
  status: string;
  scope_markdown: string;
  timeline_markdown: string;
  cost_estimate: { total_hours?: number; total_cost_usd?: number };
}

interface Scope {
  scope_version: number;
  baseline_version: number | null;
  project_id: string;
}

interface ScopeDiff {
  added: Item[];
  removed: Item[];
  out_of_scope: Item[];
  modified: { baseline: Item; current: Item }[];
}

export default function MeetingTab() {
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [selected, setSelected] = useState<Meeting | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [requirements, setRequirements] = useState<Item[]>([]);
  const [proposals, setProposals] = useState<Quote[]>([]);
  const [diff, setDiff] = useState<ScopeDiff | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [title, setTitle] = useState("");
  const [pasted, setPasted] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [source, setSource] = useState<Meeting["source_kind"]>("unlabeled");
  const [baseline, setBaseline] = useState("");
  const [reviewer, setReviewer] = useState("");
  const [token, setToken] = useState("");
  const [reason, setReason] = useState("");

  async function loadMeetings() {
    const response = await api.get<Meeting[]>("/meetings");
    setMeetings(response.data);
  }

  async function show(id: string) {
    const prefix = "/meetings/" + id;
    const [meeting, progress, reqs, quotes] = await Promise.all([
      api.get<Meeting>(prefix), api.get<Job>(prefix + "/job"), api.get<Item[]>(prefix + "/requirements"),
      api.get<Quote[]>(prefix + "/proposals"),
    ]);
    let comparison: ScopeDiff | null = null;
    if (meeting.data.baseline_version && progress.data.status === "completed") {
      const { data: scope } = await api.get<Scope>(prefix + "/scope");
      const response = await api.get<ScopeDiff>("/projects/" + scope.project_id + "/scope/diff", {
        params: { baseline_version: scope.baseline_version, compare_version: scope.scope_version },
      });
      comparison = response.data;
    }
    setSelected(meeting.data);
    setJob(progress.data);
    setRequirements(reqs.data);
    setProposals(quotes.data);
    setDiff(comparison);
  }

  useEffect(() => {
    void loadMeetings().catch(() => setError("Meeting Intelligence could not be loaded."));
  }, []);

  const selectedId = selected?.id;
  useEffect(() => {
    if (!selectedId || job?.status !== "running") return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const { data } = await api.get<Job>("/meetings/" + selectedId + "/job");
        if (!active) return;
        setJob(data);
        if (data.status === "running") timer = setTimeout(poll, 2000);
        else await Promise.all([show(selectedId!), loadMeetings()]);
      } catch {
        if (active) setError("Could not refresh workflow progress. Select the meeting to retry.");
      }
    }
    timer = setTimeout(poll, 1300);
    return () => { active = false; clearTimeout(timer); };
  }, [selectedId, job?.status]);

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await task();
    } catch (failure) {
      setError(axios.isAxiosError(failure) ? failure.response?.data?.detail ?? "Meeting request failed." : "Meeting request failed.");
    } finally {
      setBusy(false);
    }
  }

  async function create() {
    const data = new FormData();
    data.append("title", title);
    data.append("source_kind", source);
    if (baseline) data.append("follow_up_to", baseline);
    if (pasted.trim()) data.append("transcript", new Blob([pasted], { type: "text/plain" }), "transcript.txt");
    files.forEach(file => data.append("transcript", file));
    const response = await api.post<Meeting>("/meetings", data);
    setTitle("");
    setPasted("");
    setFiles([]);
    if (fileInput.current) fileInput.current.value = "";
    await Promise.all([loadMeetings(), show(response.data.id)]);
  }

  const current = proposals[0];
  const reviewHeaders = { "X-MI-Review-Token": token };
  const disabled = busy || job?.status === "running";
  const reviewReady = !disabled && Boolean(token && reviewer.trim());

  async function review(action: "approve" | "reject" | "deliver") {
    if (!selected || !current) return;
    const endpoint = "/proposals/" + current.id + "/" + action;
    await api.post(endpoint, action === "approve" ? { approved_by: reviewer } : undefined, {
      headers: reviewHeaders, params: action === "reject" ? { rejected_by: reviewer, reason } : undefined,
    });
    await show(selected.id);
  }

  return (
    <div>
      <h1 className="page-title">Meeting Intelligence</h1>
      {error && <p role="alert">{error}</p>}
      <div className="grid grid-2" style={{ gap: 16 }}>
        <section className="card card-body">
          <h2 className="card-title">Add meeting</h2>
          <label>Title <input className="form-input" value={title} onChange={event => setTitle(event.target.value)} maxLength={200} /></label>
          <label>Transcript source{" "}
            <select value={source} onChange={event => setSource(event.target.value as Meeting["source_kind"])}>
              <option value="unlabeled">Unlabelled</option><option value="recorded">Recorded meeting</option>
              <option value="synthetic">Synthetic fixture</option>
            </select>
          </label>
          <label className="form-label">Follow-up to{" "}
            <select value={baseline} onChange={event => setBaseline(event.target.value)}>
              <option value="">New project</option>
              {meetings.filter(meeting => meeting.status === "completed").map(meeting =>
                <option key={meeting.id} value={meeting.id}>{meeting.title}</option>)}
            </select>
          </label>
          <label>Transcript text <textarea className="form-textarea" rows={5} value={pasted}
            onChange={event => setPasted(event.target.value)} /></label>
          <label className="form-label">Or add transcript files in order{" "}
            <input ref={fileInput} type="file" multiple accept=".txt,.vtt,.srt,text/plain"
              onChange={event => setFiles(Array.from(event.target.files ?? []))} />
          </label>
          <button disabled={busy || !title.trim() || (!pasted.trim() && !files.length)} onClick={() => void run(create)}>Create meeting</button>
        </section>
        <section className="card card-body">
          <h2 className="card-title">Meetings</h2>
          <table><thead><tr><th>Meeting</th><th>Source</th><th>Status</th></tr></thead>
            <tbody>{meetings.map(meeting => <tr key={meeting.id}>
              <td><button disabled={busy} onClick={() => void run(() => show(meeting.id))}>{meeting.title}</button></td>
              <td>{meeting.source_kind}</td><td>{meeting.status}</td>
            </tr>)}</tbody>
          </table>
        </section>
      </div>
      {selected && <section className="card card-body" style={{ marginTop: 16 }}>
        <h2 className="card-title">{selected.title}</h2>
        <p role="status">{job?.status} {job?.stage && "· " + job.stage} · {job?.chunks ?? 0} transcript chunks processed</p>
        {job?.error && <p>{job.error}</p>}
        {job?.status !== "completed" && <button disabled={disabled} onClick={() => void run(async () => {
          await api.post("/meetings/" + selected.id + "/process");
          await show(selected.id);
        })}>{job?.status === "new" ? "Process transcripts with Gemini" : "Resume processing"}</button>}
        <h3>Requirements</h3>
        {requirements.map(item => <details key={item.id}>
          <summary>{item.requirement} · {item.priority}{item.verified ? " · verified capability" : ""}</summary>
          {item.source_quotes.map((citation, index) => <blockquote key={index}>
            {citation.quote} <cite>Transcript {citation.transcript_index}</cite>
          </blockquote>)}
          {item.metadata.verification?.evidence.map(evidence => <blockquote key={evidence.chunk_id}>
            {evidence.quote} <cite>{evidence.title}</cite>
          </blockquote>)}
          {item.questions.map(question => <p key={question}>{question}</p>)}
        </details>)}
        {diff && <>
          <h3>Follow-up scope changes</h3>
          <ul>
            {diff.added.map(item => <li key={item.requirement}>Added · {item.requirement}</li>)}
            {diff.modified.map(item => <li key={item.current.requirement}>Changed · {item.current.requirement}</li>)}
            {diff.removed.map(item => <li key={item.requirement}>Removed · {item.requirement}</li>)}
            {diff.out_of_scope.map(item => <li key={item.requirement}>Excluded · {item.requirement}</li>)}
          </ul>
        </>}
        <h3>Proposals</h3>
        {current && <div>
          <p>Delivery is simulated and requires human approval.</p>
          <label>Reviewer name <input value={reviewer} onChange={event => setReviewer(event.target.value)} /></label>{" "}
          <label>Reviewer token <input type="password" value={token} onChange={event => setToken(event.target.value)} /></label>
          {current.status === "draft" && <div>
            <button disabled={!reviewReady} onClick={() => void run(() => review("approve"))}>Approve proposal</button>{" "}
            <label>Rejection reason <input value={reason} onChange={event => setReason(event.target.value)} /></label>{" "}
            <button disabled={!reviewReady || !reason.trim()} onClick={() => void run(() => review("reject"))}>Reject</button>
          </div>}
          {current.status === "approved" && <button disabled={disabled || !token} onClick={() => void run(() => review("deliver"))}>
            Simulate delivery
          </button>}
        </div>}
        {proposals.map(proposal => <details key={proposal.id} open={proposal.id === current?.id}>
          <summary>Version {proposal.version} · {proposal.status}</summary>
          <div style={{ whiteSpace: "pre-wrap" }}>{proposal.scope_markdown}</div>
          <div style={{ whiteSpace: "pre-wrap" }}>{proposal.timeline_markdown}</div>
        </details>)}
      </section>}
    </div>
  );
}
