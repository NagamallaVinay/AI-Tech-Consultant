import axios from "axios";
import { Link } from "react-router-dom";
import { Badge, Empty, Icon, PageTitle, Panel, State, dollars, inbox, kb, meeting, number, stamp, useLoad, type IconName } from "../ui";

interface Summary { documents?: number; chunks?: number; emails?: number; meetings?: number; pending_approvals: number; model_tokens?: number; estimated_model_usd?: number | null; }
interface Crawl { checkpoint: { processed: number; discovered: number; failed: number; updated_at: string } | null; latest_run: { status: string; mode: string } | null; last_sync: string | null; }
interface Provider { id: string; model: string; configured: boolean; usage: { requests: number; reserved_tokens: number } | null; effective: { requests: number }; }
interface Service { path: string; label: string; icon: IconName; endpoint: string; }
const services: Service[] = [
  { path: "/knowledge", label: "Knowledge Brain", icon: "knowledge", endpoint: "/api/kb/health" },
  { path: "/inbox", label: "Inbox Agent", icon: "inbox", endpoint: "/api/ia/health" },
  { path: "/meeting", label: "Meeting Intelligence", icon: "meeting", endpoint: "/api/mi/health" },
];
const summaryClients = [kb, inbox, meeting];

async function getOverview() {
  const [health, summaries, crawlResult, providersResult] = await Promise.all([
    Promise.allSettled(services.map(service => axios.get<{ status: string }>(service.endpoint, { timeout: 4000 }))),
    Promise.allSettled(summaryClients.map(client => client.get<Summary>(client === kb ? "/workspace/summary" : "/summary", { timeout: 4000 }))),
    kb.get<Crawl>("/sync/status", { timeout: 4000 }).then(response => response.data).catch(() => undefined),
    kb.get<{ providers: Provider[] }>("/workspace/settings", { timeout: 4000 }).then(response => response.data.providers).catch(() => undefined),
  ]);
  return { health: health.map(result => result.status === "fulfilled" ? result.value.data.status : "unreachable"),
    summaries: summaries.map(result => result.status === "fulfilled" ? result.value.data : undefined), crawl: crawlResult, providers: providersResult };
}

export default function Overview() {
  const { data, busy, error, refresh } = useLoad(getOverview, 15000);
  const [knowledge, email, meetings] = data?.summaries ?? [];
  const crawl = data?.crawl;
  const checkpoint = crawl?.checkpoint;
  const approvals = data?.summaries.every(Boolean) ? data.summaries.reduce((total, row) => total + (row?.pending_approvals ?? 0), 0) : undefined;
  const metrics: { label: string; value?: number; detail: string; icon: IconName }[] = [
    { label: "Indexed documents", value: knowledge?.documents, detail: knowledge ? number(knowledge.chunks) + (knowledge.chunks === 1 ? " searchable chunk" : " searchable chunks") : "Knowledge Brain", icon: "knowledge" },
    { label: "Emails in workspace", value: email?.emails, detail: "Inbox Agent", icon: "inbox" },
    { label: "Meetings", value: meetings?.meetings, detail: "Meeting Intelligence", icon: "meeting" },
    { label: "Pending approvals", value: approvals, detail: approvals == null ? "Waiting for module data" : "Across all three modules", icon: "check" },
  ];
  return <>
    <PageTitle title="Overview" action={<button onClick={() => void refresh()} disabled={busy}><Icon name="refresh" /> Refresh</button>}>
      System health, work awaiting review, and model activity.
    </PageTitle>
    {!data && <State error={error} busy={busy} retry={() => void refresh()} />}
    <div className="stack">
      <div className="grid grid-4">
        {metrics.map(metric => <div className="stat-card" key={metric.label}><div className="stat-top">
          <span className="stat-label">{metric.label}</span><span className="stat-symbol"><Icon name={metric.icon} size={16} /></span>
        </div><div className="stat-value">{number(metric.value)}</div><small className="stat-detail">{metric.detail}</small></div>)}
      </div>
      <div className="columns">
        <Panel title="Knowledge crawl" action={<Link to="/knowledge">Manage sources <Icon name="arrow" size={13} /></Link>}>
          {!crawl && <Empty>{busy ? "Reading crawler status…" : "Crawl status unavailable."}</Empty>}
          {crawl && !checkpoint && <Empty>No crawl checkpoint yet.</Empty>}
          {checkpoint && <>
            <div className="progress-amount"><div><strong>{number(checkpoint.processed)}</strong> <span className="muted">/ {number(checkpoint.discovered)} URLs</span></div>
              <Badge value={crawl?.latest_run?.status} /></div>
            <progress className="progress-track" aria-label="Crawl progress" value={checkpoint.processed} max={checkpoint.discovered || 1} />
            <div className="progress-detail"><small>{number(checkpoint.failed)} retryable URLs</small><small>Updated {stamp(checkpoint.updated_at)}</small></div>
            <small>Last incremental sync {stamp(crawl?.last_sync)}</small>
          </>}
        </Panel>
        <Panel title="Service health" action={<Icon name="pulse" />}>
          <ul className="row-list">{services.map((service, index) => <li key={service.path}>
            <Link className="row-label" to={service.path}><Icon name={service.icon} size={16} />{service.label}</Link>
            <Badge value={data?.health[index] ?? "checking"} />
          </li>)}</ul>
        </Panel>
      </div>
      <div className="columns">
        <Panel title="Model usage" action={<Link to="/eval">View evaluations <Icon name="arrow" size={13} /></Link>}>
          {!data?.providers ? <Empty>{busy ? "Reading provider usage…" : "Provider usage is unavailable."}</Empty> : <div className="table-container"><table>
            <thead><tr><th>Provider</th><th>Knowledge registry requests</th><th>Reserved tokens</th></tr></thead>
            <tbody>{data.providers.map(row => <tr key={row.id}><td>{row.id}<small>{row.model}</small></td>
              <td>{row.usage ? number(row.usage.requests) + " / " + number(row.effective.requests) : "—"}</td>
              <td>{number(row.usage?.reserved_tokens)}</td></tr>)}</tbody>
          </table></div>}
          <div className="progress-detail"><small>Inbox metered tokens {number(email?.model_tokens)}</small><small>Meeting metered tokens {number(meetings?.model_tokens)}</small>
            <small>Estimated totals {dollars(email?.estimated_model_usd, 7)} Inbox · {dollars(meetings?.estimated_model_usd, 7)} Meeting</small></div>
        </Panel>
        <Panel title="Approval queue"><ul className="row-list">{services.map((service, index) => <li key={service.path}>
          <Link to={service.path}>{service.label}</Link><strong>{number(data?.summaries[index]?.pending_approvals)}</strong>
        </li>)}</ul></Panel>
      </div>
    </div>
  </>;
}
