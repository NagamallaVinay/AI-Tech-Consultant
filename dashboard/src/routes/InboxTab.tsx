import { useEffect, useState } from "react";
import { Badge, Empty, PageTitle, explain } from "../ui";
import axios from "axios";

const api = axios.create({ baseURL: "/api/ia/api/v1" });
const categories = ["inquiry", "request", "complaint", "internal", "spam", "billing", "legal", "security"];

interface Email {
  id: string;
  subject: string;
  sender: string;
  body_text: string;
  category: string | null;
  risk: string | null;
  classification_id: string | null;
  reasoning: string | null;
  confidence: number | null;
}

interface Draft {
  id: string;
  version: number;
  body_text: string;
  status: string;
  prompt_version: string | null;
  citations: { chunk_id: string; doc_title: string; snippet: string; source_uri?: string }[];
}

interface Policy {
  category: string;
  max_autonomy: string;
  consecutive_unchanged: number;
}

export default function InboxTab() {
  const [emails, setEmails] = useState<Email[]>([]);
  const [selected, setSelected] = useState<Email | null>(null);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [body, setBody] = useState("");
  const [feedbackType, setFeedbackType] = useState("fact");
  const [reviewer, setReviewer] = useState("");
  const [token, setToken] = useState("");
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [filter, setFilter] = useState("");
  const [queueStatus, setQueueStatus] = useState("");
  const [initial, setInitial] = useState(true);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const current = drafts[0];
  const headers = { "X-Inbox-Client": "local", "X-Inbox-Review-Token": token };

  async function refresh(id?: string) {
    const [list, policyList] = await Promise.all([
      api.get("/emails", { params: { page, category: filter || undefined, status: queueStatus || undefined, limit: 20 } }),
      api.get("/policies"),
    ]);
    setEmails(list.data.emails);
    setPages(Math.max(1, list.data.pagination.pages));
    setPolicies(policyList.data);
    if (id) {
      const [email, history] = await Promise.all([api.get("/emails/" + id), api.get("/emails/" + id + "/drafts")]);
      setSelected(email.data);
      setDrafts(history.data);
      setBody(["draft", "sent"].includes(history.data[0]?.status) ? history.data[0].body_text : "");
    }
  }

  useEffect(() => { void refresh().catch(error => setMessage(explain(error, "Inbox could not be loaded."))).finally(() => setInitial(false)); }, [page, filter, queueStatus]);

  async function action(task: () => Promise<unknown>, id?: string) {
    setBusy(true);
    setMessage("");
    try {
      await task();
      await refresh(id);
    } catch (error) {
      setMessage(explain(error, "Inbox request failed."));
    } finally {
      setBusy(false);
    }
  }

  const post = (path: string, payload: object = {}) => api.post(path, payload, { headers });
  const pending = current?.status === "draft";
  const changed = body.trim() !== current?.body_text;
  const canWrite = !busy && Boolean(token);
  const canSend = canWrite && Boolean(reviewer.trim());

  return (
    <div>
      <PageTitle title="Inbox Agent">Classify incoming email, review grounded replies, and monitor simulated delivery.</PageTitle>
      <div className="toolbar" style={{ marginBottom: 14 }}><label>Reviewer name <input value={reviewer} onChange={event => setReviewer(event.target.value)} /></label>{" "}
      <label>Reviewer token <input type="password" value={token} autoComplete="off" onChange={event => setToken(event.target.value)} /></label></div>
      {message && <p role="alert">{message}</p>}
      <div className="columns">
        <section className="card card-body">
          <h2 className="card-title">Email queue</h2>
          <div className="toolbar" style={{ marginBottom: 8 }}><label>Category{" "}
            <select value={filter} onChange={event => { setFilter(event.target.value); setPage(1); }}>
              <option value="">All categories</option>
              {categories.map(category => <option key={category}>{category}</option>)}
            </select>
          </label>
          <label>Delivery status{" "}
            <select value={queueStatus} onChange={event => { setQueueStatus(event.target.value); setPage(1); }}>
              <option value="">All statuses</option><option value="pending">Pending</option><option value="sent">Simulated sent</option>
            </select>
          </label></div>
          <div>
            <button disabled={busy || page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
            {" "}{page} / {pages}{" "}
            <button disabled={busy || page >= pages} onClick={() => setPage(page + 1)}>Next</button>
          </div>
          <div className="table-container"><table>
            <thead><tr><th>Subject</th><th>Category</th><th>Risk</th></tr></thead>
            <tbody>{emails.map(email => (
              <tr key={email.id}>
                <td><button disabled={busy} onClick={() => void action(async () => {}, email.id)}>{email.subject}</button></td>
                <td>{email.classification_id ? email.category : "Unclassified"}</td>
                <td><Badge value={email.risk} /></td>
              </tr>
            ))}</tbody>
          </table></div>
          {initial ? <p role="status">Loading inbox…</p> : !emails.length && <Empty>No emails match these filters.</Empty>}
        </section>
        <div className="stack">
      {selected && <section className="card card-body">
        <h2 className="card-title">{selected.subject}</h2>
        <div className="toolbar"><span>{selected.sender}</span><Badge value={selected.risk} />
          {selected.classification_id && selected.confidence != null && <small>{Math.round(selected.confidence * 100)}% confidence</small>}</div>
        {selected.classification_id && selected.reasoning && <small>{selected.reasoning}</small>}
        <p style={{ whiteSpace: "pre-wrap" }}>{selected.body_text}</p>
        {current?.status !== "sent" && <>
          <div>
            {!selected.classification_id && <button disabled={!canWrite} onClick={() =>
              void action(() => post("/emails/" + selected.id + "/classify"), selected.id)}>Classify</button>}
            {selected.classification_id && selected.category !== "spam" && !pending && <button disabled={!canWrite} onClick={() =>
              void action(() => post("/emails/" + selected.id + "/draft"), selected.id)}>Generate draft</button>}
          </div>
          <label className="form-label" htmlFor="inbox-reply">{pending ? "Draft reply" : "Manual reply"}</label>
          <textarea id="inbox-reply" className="form-textarea" rows={10} maxLength={12000}
            value={body} onChange={event => setBody(event.target.value)} />
          {pending ? <div>
            <button disabled={!canWrite || !changed || !body.trim()} onClick={() => void action(() =>
              api.patch("/drafts/" + current.id, { body_text: body }, { headers }), selected.id)}>Save edit</button>{" "}
            <button disabled={!canSend || changed} onClick={() => void action(() =>
              post("/drafts/" + current.id + "/approve", { approved_by: reviewer }), selected.id)}>Approve and simulate send</button>{" "}
            <button disabled={!canWrite} onClick={() => void action(() =>
              post("/drafts/" + current.id + "/reject"), selected.id)}>Reject draft</button>
          </div> : <button disabled={!canSend || !body.trim()} onClick={() => void action(() =>
            post("/emails/" + selected.id + "/manual-reply", { approved_by: reviewer, body_text: body }), selected.id)}>
            Simulate manual reply
          </button>}
        </>}
        {current?.status === "sent" && <div>
          <label className="form-label" htmlFor="inbox-feedback">Correction for future drafts</label>
          <textarea id="inbox-feedback" className="form-textarea" rows={4} maxLength={12000}
            value={body} onChange={event => setBody(event.target.value)} />
          <label>Feedback type{" "}
            <select value={feedbackType} onChange={event => setFeedbackType(event.target.value)}>
              {["fact", "tone", "structure", "citation", "content"].map(type => <option key={type}>{type}</option>)}
            </select>
          </label>{" "}
          <button disabled={!canWrite || !changed || !body.trim()} onClick={() => void action(async () => {
            await post("/feedback", { draft_id: current.id, edited_draft: body, edit_type: feedbackType });
            setMessage("Correction recorded.");
          }, selected.id)}>Record correction</button>
        </div>}
        {drafts.map(draft => <details key={draft.id} open={draft.id === current?.id}>
          <summary>Version {draft.version} · {draft.status}{draft.prompt_version && " · " + draft.prompt_version}</summary>
          <p style={{ whiteSpace: "pre-wrap" }}>{draft.body_text}</p>
          {draft.citations.map(citation => <blockquote key={citation.chunk_id}>{citation.snippet} <cite>{citation.source_uri?.startsWith("https://support.brilliantdirectories.com/") ?
              <a href={citation.source_uri} target="_blank" rel="noreferrer">{citation.doc_title}</a> : citation.doc_title}</cite></blockquote>)}
        </details>)}
      </section>}
        <section className="card card-body">
          <h2 className="card-title">Autonomy policies</h2>
          <table>
            <thead><tr><th>Category</th><th>Mode</th><th>Unchanged approvals</th></tr></thead>
            <tbody>{policies.map(policy => (
              <tr key={policy.category}>
                <td>{policy.category}</td><td><Badge value={policy.max_autonomy} /></td><td>{policy.consecutive_unchanged} / 20</td>
              </tr>
            ))}</tbody>
          </table>
        </section>
        </div>
      </div>
    </div>
  );
}
