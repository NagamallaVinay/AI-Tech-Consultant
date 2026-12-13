import { useState } from "react";
import { Badge, Empty, Operations, PageTitle, Panel, State, dollars, explain, inbox, kb, meeting, number, percent, stamp, useLoad, type Operation } from "../ui";

interface Comparison {
  provider: string; model: string | null; outcome: string; exact_match: boolean | null; latency_ms: number;
  estimated_usd: number | null; input_tokens: number | null; output_tokens: number | null;
}
interface Run {
  id: string; suite: "retrieval" | "models"; status: string; created_at: string; error: string | null;
  result: null | { cases: number; documents?: number; recall_at_5?: number; mrr_at_5?: number; median_ms?: number;
    comparisons?: Comparison[]; details?: { id: string; rank: number | null; latency_ms: number }[]; };
}

const history = async () => (await kb.get<Run[]>("/eval/results")).data;
const inboxStats = async () => (await inbox.get<{ operations: Operation[]; feedback: { edit_type: string; samples: number }[] }>("/metrics")).data;
const meetingStats = async () => (await meeting.get<{ operations: Operation[] }>("/summary")).data;
const knowledgeStats = async () => (await kb.get<{ feedback: { mean_rating: number | null; samples: number } }>("/workspace/summary")).data;

export default function EvalTab() {
  const runs = useLoad(history, 5000);
  const mail = useLoad(inboxStats);
  const mi = useLoad(meetingStats);
  const docs = useLoad(knowledgeStats);
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const active = runs.data?.some(row => row.status === "running");

  async function run(suite: Run["suite"]) {
    setError(""); setBusy(true);
    try {
      await kb.post("/eval/run", { suite }, { headers: token ? { Authorization: "Bearer " + token } : {} });
      await runs.refresh();
    } catch (failure) { setError(explain(failure, "Evaluation could not be started.")); }
    finally { setBusy(false); }
  }

  return <><PageTitle title="Evaluations">Retrieval quality, controlled model comparisons, and observed operating costs.</PageTitle>
    <div className="stack">
      <Panel title="Run an evaluation">
        <div className="toolbar"><button className="primary" onClick={() => void run("retrieval")} disabled={busy || active}>Run retrieval benchmark</button>
          <label>Operator token<input type="password" className="form-input" autoComplete="off" value={token} onChange={event => setToken(event.target.value)} /></label>
          <button onClick={() => void run("models")} disabled={busy || active || !token}>Compare Gemini and NVIDIA</button></div>
        <small>The retrieval benchmark uses local search. The comparison uses one synthetic case per provider under the existing API limits.</small>
        {error && <div className="notice notice-error" role="alert">{error}</div>}
      </Panel>
      <Panel title="Evaluation history">
        <State busy={!runs.data && runs.busy} error={runs.error} retry={() => void runs.refresh()}>
          {runs.data?.length ? runs.data.map(row => <details key={row.id} open={row.id === runs.data?.[0]?.id}>
            <summary>{row.suite === "retrieval" ? "Knowledge retrieval" : "Model comparison"} · {stamp(row.created_at)} · <Badge value={row.status} /></summary>
            {row.error && <div role="alert" className="notice notice-error">{row.error}</div>}
            {row.result?.details && <>
              <div className="metric-strip">{[
                ["Cases", number(row.result.cases)], ["Recall@5", percent(row.result.recall_at_5)],
                ["MRR@5", percent(row.result.mrr_at_5)], ["Median latency", number(row.result.median_ms) + " ms"],
              ].map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>
              <div className="table-container"><table><thead><tr><th>Case</th><th>Rank in top five</th><th>Latency</th></tr></thead>
                <tbody>{row.result.details.map(item => <tr key={item.id}><td>{item.id}</td><td>{item.rank ?? "Miss"}</td><td>{item.latency_ms} ms</td></tr>)}</tbody></table></div>
            </>}
            {row.result?.comparisons && <div className="table-container"><table><thead><tr>
              <th>Provider</th><th>Exact match</th><th>Latency</th><th>Tokens in / out</th><th>Est. cost</th>
            </tr></thead><tbody>{row.result.comparisons.map(item => <tr key={item.provider}><td>{item.provider}<small>{item.model}</small></td>
              <td>{item.exact_match == null ? item.outcome : item.exact_match ? "Pass" : "Fail"}</td><td>{item.latency_ms} ms</td>
              <td>{number(item.input_tokens)} / {number(item.output_tokens)}</td><td>{dollars(item.estimated_usd, 7)}</td></tr>)}</tbody></table></div>}
          </details>) : <Empty>No evaluations have been recorded.</Empty>}
        </State>
      </Panel>
      <Panel title="Knowledge answer feedback"><State error={docs.error} busy={docs.busy}>
        {docs.data?.feedback.samples ? <p>{docs.data.feedback.mean_rating?.toFixed(2)} / 5 from {number(docs.data.feedback.samples)} ratings</p>
          : <Empty>No answer ratings yet.</Empty>}
      </State></Panel>
      <Panel title="Inbox Agent telemetry"><State error={mail.error} busy={mail.busy}>
        {mail.data?.feedback.map(row => <span className="badge" key={row.edit_type}>{row.edit_type} · {row.samples}</span>)}
        <Operations rows={mail.data?.operations ?? []} />
      </State></Panel>
      <Panel title="Meeting Intelligence telemetry"><State error={mi.error} busy={mi.busy}>
        <Operations rows={mi.data?.operations ?? []} />
      </State></Panel>
    </div></>;
}
