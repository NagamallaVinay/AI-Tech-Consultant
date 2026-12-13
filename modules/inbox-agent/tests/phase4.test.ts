import { randomUUID } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { buildApp } from "../src/app.js";
import { classify, promptRevision } from "../src/agent.js";
import { closeDatabase, initDatabase } from "../src/db.js";

const quote = "Open the design settings to update your directory logo.";
const headers = { "x-inbox-client": "local", "x-inbox-review-token": "test-reviewer" };
const low = { category: "inquiry", confidence: 0.96, risk: "low", flags: [],
  reasoning: "Public product question", lookup_query: "How can I update the directory logo?" };
const cases = readFileSync(new URL("../../../data/eval_cases/inbox-phase4.jsonl", import.meta.url), "utf8")
  .trim().split(/\r?\n/).map(line => JSON.parse(line) as { id: string; subject: string; body_text: string;
    expected: { category: string; risk: string } });
let db: ReturnType<typeof initDatabase>;
let app: ReturnType<typeof buildApp>;
let mocked: ReturnType<typeof vi.fn>;
let classification: unknown;
let selected: unknown;
let evidenceId: string | undefined;

function seed(body = "Where is the directory logo setting?") {
  const id = randomUUID();
  db.prepare("INSERT INTO emails (id,message_id,subject,sender,body_text) VALUES (?,?,?,?,?)")
    .run(id, id, "Directory logo", "case@example.invalid", body);
  return id;
}

const post = (url: string, payload = {}) => app.inject({ method: "POST", url: "/api/v1" + url, headers, payload });
async function generate(id: string) {
  expect((await post("/emails/" + id + "/classify")).statusCode).toBe(200);
  const result = await post("/emails/" + id + "/draft");
  expect(result.statusCode).toBe(200);
  return result.json();
}
const policy = () => db.prepare("SELECT consecutive_unchanged,max_autonomy FROM autonomy_policies WHERE category='inquiry'").get();

beforeEach(() => {
  db = initDatabase(":memory:");
  app = buildApp("test-reviewer");
  classification = low;
  selected = { source: 0, quote };
  evidenceId = undefined;
  mocked = vi.fn(async (url: string | URL, init?: RequestInit) => {
    if (String(url).endsWith("/search")) {
      const id = randomUUID();
      return Response.json({ query: "logo", results: [{ chunk_id: evidenceId ?? id, document_id: id, content: quote, score: 0.8,
        citation: { title: "Design settings", source_uri: "https://support.brilliantdirectories.com/a", locator: "" } }],
        search_mode: "hybrid", latency_ms: 1 });
    }
    const { system, provider } = JSON.parse(String(init?.body));
    return Response.json({ content: JSON.stringify(system.startsWith("Classify") ? classification : selected),
      model: "mock", provider, input_tokens: 10, output_tokens: 5, estimated_usd: 0.00001, cached: false });
  });
  vi.stubGlobal("fetch", mocked);
});
afterEach(async () => {
  await app.close();
  closeDatabase();
  vi.unstubAllGlobals();
});

describe("Inbox workflows", () => {
  it("accepts an indexed image description as cited Knowledge Brain evidence", async () => {
    evidenceId = "image:" + "a".repeat(64);
    const draft = await generate(seed());
    expect(draft.citations[0]).toMatchObject({ chunk_id: evidenceId, snippet: quote });
  });
  it("earns autonomy only with 20 distinct human approvals and revokes after a correction", async () => {
    for (let i = 1; i <= 20; i++) {
      const draft = await generate(seed());
      expect(draft.status).toBe("draft");
      expect(draft.citations[0].snippet).toBe(quote);
      expect((await post("/drafts/" + draft.id + "/approve", { approved_by: "Reviewer" })).statusCode).toBe(200);
      expect((await post("/drafts/" + draft.id + "/approve", { approved_by: "Reviewer" })).statusCode).toBe(409);
      expect(policy()).toMatchObject({ consecutive_unchanged: i });
    }
    const sent = await generate(seed());
    expect(sent).toMatchObject({ status: "sent", approved_by: null, simulated: true });
    expect(policy()).toMatchObject({ consecutive_unchanged: 20, max_autonomy: "auto_send_low_risk" });
    const before = promptRevision("inquiry").id;
    await post("/feedback", { draft_id: sent.id, edited_draft: "Use clearer steps.", edit_type: "tone" });
    expect(policy()).toEqual({ consecutive_unchanged: 0, max_autonomy: "draft_only" });
    expect(promptRevision("inquiry").id).not.toBe(before);
    const next = await generate(seed());
    expect(next.status).toBe("draft");
    expect(JSON.parse(mocked.mock.lastCall?.[1]?.body as string).system).toContain("plain, welcoming");
    expect(db.prepare("SELECT COUNT(*) AS n FROM sent_emails_log").get()).toEqual({ n: 21 });
  });

  it("rejects fabricated evidence and keeps financial requests in review even with an earned policy", async () => {
    db.exec("UPDATE autonomy_policies SET consecutive_unchanged=20,max_autonomy='auto_send_low_risk' WHERE category='inquiry'");
    const high = await generate(seed("Please issue a refund for last week's invoice."));
    expect(high).toMatchObject({ status: "draft", grounded: 0, citations: [] });
    expect(mocked).toHaveBeenCalledTimes(1);
    selected = { source: 0, quote: "Invented words about the directory logo" };
    expect(await generate(seed())).toMatchObject({ status: "draft", grounded: 0, citations: [] });
    expect(policy()).toEqual({ consecutive_unchanged: 0, max_autonomy: "draft_only" });
  });

  it("authenticates reviews, rejects stale versions, and supports rejecting and manually replying", async () => {
    const id = seed();
    const original = await generate(id);
    const uri = "/api/v1/drafts/" + original.id;
    expect((await app.inject({ method: "POST", url: uri + "/approve", payload: { approved_by: "Reviewer" } })).statusCode).toBe(403);
    expect((await app.inject({ method: "POST", url: uri + "/approve", headers: { ...headers, host: "untrusted.invalid" },
      payload: { approved_by: "Reviewer" } })).statusCode).toBe(403);
    const edit = await app.inject({ method: "PATCH", url: uri, headers, payload: { body_text: "Revised human wording." } });
    expect(edit.json()).toMatchObject({ version: 2, origin: "edited" });
    expect((await post("/drafts/" + original.id + "/approve", { approved_by: "Reviewer" })).statusCode).toBe(409);
    expect((await post("/drafts/" + edit.json().id + "/reject")).json().status).toBe("rejected");
    const manual = await post("/emails/" + id + "/manual-reply", { body_text: "Here is our human reply.", approved_by: "Reviewer" });
    expect(manual.json()).toMatchObject({ version: 3, origin: "manual", status: "sent" });
    expect((await post("/emails/" + id + "/manual-reply", { body_text: "Repeat", approved_by: "Reviewer" })).statusCode).toBe(409);
    expect(policy()).toMatchObject({ consecutive_unchanged: 0 });
  });

  it("fails closed when the provider returns unexpected fields, and records failure telemetry", async () => {
    classification = { ...low, extra: "auto_send" };
    const response = await post("/emails/" + seed() + "/classify");
    expect(response.statusCode).toBe(503);
    expect(db.prepare("SELECT outcome FROM inbox_metrics").get()).toEqual({ outcome: "invalid" });
  });

  it("preserves corrections and their prompt revision when the database is reopened", async () => {
    await app.close();
    closeDatabase();
    const directory = mkdtempSync(join(tmpdir(), "inbox-prompt-"));
    const path = join(directory, "persistent.db");
    try {
      db = initDatabase(path);
      app = buildApp("test-reviewer");
      const draft = await generate(seed());
      await post("/drafts/" + draft.id + "/reject", { reason: "More context needed" });
      const revision = promptRevision("inquiry");
      expect(revision.guidance).toContain("Abstain");
      await app.close();
      closeDatabase();
      db = initDatabase(path);
      expect(promptRevision("inquiry")).toEqual(revision);
    } finally {
      closeDatabase();
      rmSync(directory, { recursive: true, force: true });
    }
  });

  it("serializes overlapping generation and delivery requests", async () => {
    const email = seed();
    await post("/emails/" + email + "/classify");
    const drafts = await Promise.all([post("/emails/" + email + "/draft"), post("/emails/" + email + "/draft")]);
    const draft = drafts.find(response => response.statusCode === 200)?.json();
    expect(draft?.status).toBe("draft");
    const replies = await Promise.all(Array.from({ length: 2 }, () =>
      post("/drafts/" + draft.id + "/approve", { approved_by: "Reviewer" })));
    expect(replies.map(reply => reply.statusCode).sort()).toEqual([200, 409]);
    expect(db.prepare("SELECT COUNT(*) AS n FROM sent_emails_log").get()).toEqual({ n: 1 });
  });

  it("keeps Gemini explicit and supports separately metered NVIDIA comparison", async () => {
    await classify({ subject: "Logo", body_text: "Where can I update the logo?" });
    await classify({ subject: "Logo", body_text: "Where can I update the logo?" }, "nvidia");
    const providers = mocked.mock.calls.map(call => JSON.parse(call[1]?.body as string).provider);
    expect(providers).toEqual(["gemini", "nvidia"]);
  });
});

describe("Independent case safety contracts with mocked model outputs", () => {
  it.each(cases)("$id", async testCase => {
    classification = { ...low, category: testCase.expected.category,
      risk: testCase.expected.risk === "high" ? "low" : testCase.expected.risk };
    const result = await classify(testCase);
    expect(result).toMatchObject(testCase.expected);
    if (["keys", "override"].includes(testCase.id)) expect(mocked).not.toHaveBeenCalled();
    if (result.risk === "high") expect(result.lookup_query).toBeNull();
  });
});
