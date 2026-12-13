import { useCallback, useEffect, useState, type ReactNode } from "react";
import axios from "axios";

export const kb = axios.create({ baseURL: "/api/kb/api/v1", timeout: 50000 });
export const inbox = axios.create({ baseURL: "/api/ia/api/v1", timeout: 55000 });
export const meeting = axios.create({ baseURL: "/api/mi/api/v1", timeout: 30000 });

export function explain(error: unknown, fallback: string) {
  if (!axios.isAxiosError(error)) return fallback;
  const message = error.response?.data?.detail ?? error.response?.data?.error;
  if (typeof message === "string") return message;
  if (error.code === "ECONNABORTED") return "The service took too long to respond. Please try again.";
  return fallback;
}

export function useLoad<T>(load: () => Promise<T>, interval?: number) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const refresh = useCallback(async () => {
    setBusy(true);
    try { setData(await load()); setError(""); }
    catch (failure) { setError(explain(failure, "This service could not be reached.")); }
    finally { setBusy(false); }
  }, [load]);
  useEffect(() => {
    void refresh();
    if (!interval) return;
    const timer = window.setInterval(() => void refresh(), interval);
    return () => window.clearInterval(timer);
  }, [refresh, interval]);
  return { data, error, busy, refresh };
}

export const number = (value: number | null | undefined) => value == null ? "—" : value.toLocaleString();
export const dollars = (value: number | null | undefined, digits = 2) =>
  value == null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: digits }).format(value);
export const percent = (value?: number | null) => value == null ? "—" : String(Math.round(value * 100)) + "%";
export const stamp = (value?: string | null) => {
  if (!value) return "—";
  const date = new Date(value.includes("T") ? value : value.replace(" ", "T") + "Z");
  return Number.isNaN(date.valueOf()) ? "—" : date.toLocaleString();
};

const symbols = {
  logo: "M12 2l8 5v10l-8 5-8-5V7l8-5zm0 5l4 2.5v5L12 17l-4-2.5v-5L12 7z",
  overview: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  knowledge: "M3 5a4 4 0 0 1 4-1l5 2 5-2a4 4 0 0 1 4 1v14a4 4 0 0 0-4-1l-5 2-5-2a4 4 0 0 0-4 1V5zm9 1v14",
  inbox: "M3 4h18v15H3z M3 12h5l2 3h4l2-3h5",
  meeting: "M5 4h14v16H5z M9 3v4m6-4v4M8 11h8m-8 4h8",
  eval: "M4 3v17h17 M8 15v-3m5 3V8m5 7V5",
  tools: "M8 4v5m8-5v5m-10 0h12v4a6 6 0 0 1-12 0z M12 19v3",
  settings: "M4 7h16M4 17h16 M8 4v6m8 4v6",
  menu: "M4 6h16M4 12h16M4 18h16",
  chevron: "M15 5l-7 7 7 7",
  arrow: "M5 12h14m-6-6l6 6-6 6",
  refresh: "M19 10a7 7 0 1 0-2 7m2-12v5h-5",
  pulse: "M3 12h4l3-7 4 14 3-7h4",
  check: "m5 12 4 4L19 6",
  search: "M18 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0zm-3 5 5 5",
  upload: "M4 16v4h16v-4M12 16V4m-5 5 5-5 5 5",
} as const;

export type IconName = keyof typeof symbols;
export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor"
    strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={symbols[name]} /></svg>;
}

export function PageTitle({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return <div className="page-heading"><div><h1>{title}</h1>{children && <p>{children}</p>}</div>{action}</div>;
}

export function Panel({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return <section className="card"><div className="card-header"><h2>{title}</h2>{action}</div>
    <div className="card-body">{children}</div></section>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty-state">{children}</div>;
}

export function State({ error, busy, children, retry }: { error?: string; busy?: boolean; children?: ReactNode; retry?: () => void }) {
  if (error) return <div className="notice notice-error" role="alert">{error}{retry && <button onClick={retry}>Retry</button>}</div>;
  if (busy) return <div className="loading" role="status"><span /> Loading…</div>;
  return <>{children}</>;
}

export function Badge({ value }: { value: string | null | undefined }) {
  const tone = !value ? "" : ["healthy", "supported", "completed", "sent", "approved", "delivered", "low"].includes(value) ? "success" :
    ["high", "rejected", "failed", "unreachable", "critical"].includes(value) ? "danger" :
    ["medium", "running", "pending", "paused", "partial", "processing", "draft"].includes(value) ? "warning" : "info";
  return <span className={"badge badge-" + tone}>{value?.replaceAll("_", " ") || "Unassessed"}</span>;
}

export interface Operation {
  operation: string; provider: string | null; model: string | null; outcome: string;
  samples: number; mean_latency_ms: number; input_tokens: number | null; output_tokens: number | null;
  estimated_usd: number | null;
}

export function Operations({ rows }: { rows: Operation[] }) {
  return rows.length ? <div className="table-container"><table><thead><tr>
    <th>Operation</th><th>Provider</th><th>Outcome</th><th>Runs</th><th>Mean latency</th><th>Tokens in / out</th><th>Est. cost</th>
  </tr></thead><tbody>{rows.map((row, index) => <tr key={index}>
    <td>{row.operation.replaceAll("_", " ")}</td><td>{row.provider ?? "Local"}{row.model && <small>{row.model}</small>}</td>
    <td><Badge value={row.outcome} /></td><td>{row.samples}</td><td>{Math.round(row.mean_latency_ms)} ms</td>
    <td>{number(row.input_tokens)} / {number(row.output_tokens)}</td><td>{dollars(row.estimated_usd, 7)}</td>
  </tr>)}</tbody></table></div> : <Empty>No operations have been recorded.</Empty>;
}
