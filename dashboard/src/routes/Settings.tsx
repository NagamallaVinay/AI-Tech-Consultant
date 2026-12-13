import { useState, type FormEvent } from "react";
import { useOutletContext } from "react-router-dom";
import { Badge, PageTitle, Panel, State, explain, kb, useLoad } from "../ui";

interface Limit { requests: number; tokens: number; }
interface Provider { id: string; configured: boolean; model: string; ceiling: Limit; effective: Limit;
  usage: { requests: number; reserved_tokens: number } | null; }
interface SettingsData {
  company: string; hourly_rate: number; role_rates: Record<string, number>; providers: Provider[];
  default_text: string; default_vision: string;
}
const load = async () => (await kb.get<SettingsData>("/workspace/settings")).data;
const roles = ["backend", "frontend", "devops", "design", "pm", "qa", "security"];

function Editor({ initial, saved }: { initial: SettingsData; saved: () => Promise<void> }) {
  const [company, setCompany] = useState(initial.company);
  const [hourly, setHourly] = useState(String(initial.hourly_rate));
  const [rates, setRates] = useState(initial.role_rates);
  const [budgets, setBudgets] = useState(Object.fromEntries(initial.providers.map(provider => [provider.id, provider.effective])));
  const [token, setToken] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function save(event: FormEvent) {
    event.preventDefault();
    setError(""); setStatus(""); setBusy(true);
    try {
      await kb.put("/workspace/settings", { company, hourly_rate: Number(hourly), role_rates: rates, budgets },
        { headers: { Authorization: "Bearer " + token } });
      await saved();
      setStatus("Workspace controls saved.");
    } catch (failure) { setError(explain(failure, "Settings could not be saved.")); }
    finally { setBusy(false); }
  }

  return <form className="stack" onSubmit={event => void save(event)}>
    <div className="grid grid-2">
      <Panel title="Company and rates">
        <label className="field">Company name<input className="form-input" required maxLength={100} value={company} onChange={event => setCompany(event.target.value)} /></label>
        <label className="field">Default hourly rate (USD)<input className="form-input" type="number" min=".01" max="10000" step=".01" required
          value={hourly} onChange={event => setHourly(event.target.value)} /></label>
        <div className="grid grid-2">{roles.map(role => <label key={role}>{role.toUpperCase()} rate (USD)
          <input className="form-input" type="number" min=".01" max="10000" step=".01" value={rates[role] ?? ""}
            placeholder="Use default" onChange={event => {
              const value = event.target.value;
              setRates(previous => {
                if (value) return { ...previous, [role]: Number(value) };
                const copy = { ...previous }; delete copy[role]; return copy;
              });
            }} /></label>)}</div>
      </Panel>
      <Panel title="Provider status">
        <p className="muted">Text default <strong>{initial.default_text}</strong> · Vision default <strong>{initial.default_vision}</strong></p>
        <ul className="row-list">{initial.providers.map(row => <li key={row.id}><span>{row.id}<small style={{ display: "block" }}>{row.model}</small></span>
          <Badge value={row.configured ? "configured" : "unconfigured"} /></li>)}</ul>
        <p className="muted">Status reflects local configuration. Budget changes apply to future outbound requests without resetting usage.</p>
      </Panel>
    </div>
    <Panel title="API request budgets">
      <div className="table-container"><table><thead><tr><th>Provider</th><th>Request limit</th><th>Token limit</th><th>Environment ceilings</th></tr></thead>
        <tbody>{initial.providers.map(row => <tr key={row.id}><td>{row.id}</td>
          {(["requests", "tokens"] as const).map(field => <td key={field}><input aria-label={row.id + " " + field + " limit"} type="number" min={0}
            max={row.ceiling[field]} required value={budgets[row.id][field]} onChange={event => {
              const value = Number(event.target.value);
              setBudgets(previous => ({ ...previous, [row.id]: { ...previous[row.id], [field]: value } }));
            }} /></td>)}
          <td>{row.ceiling.requests.toLocaleString()} requests / {row.ceiling.tokens.toLocaleString()} tokens</td></tr>)}</tbody>
      </table></div>
      <div className="toolbar"><label>Operator token<input type="password" className="form-input" autoComplete="off" value={token}
        onChange={event => setToken(event.target.value)} /></label>
        <button type="submit" className="primary" disabled={busy || !token}>{busy ? "Saving…" : "Save workspace controls"}</button></div>
      {error && <div className="notice notice-error" role="alert">{error}</div>}
      {status && <div className="notice" role="status">{status}</div>}
    </Panel>
  </form>;
}

export default function Settings() {
  const { refreshCompany } = useOutletContext<{ refreshCompany: () => Promise<void> }>();
  const { data, busy, error, refresh } = useLoad(load);
  return <><PageTitle title="Settings">Company configuration, proposal rates, and local provider limits.</PageTitle>
    <State error={error} busy={!data && busy} retry={() => void refresh()}>
      {data && <Editor initial={data} saved={async () => { await refresh(); await refreshCompany(); }} />}
    </State></>;
}
