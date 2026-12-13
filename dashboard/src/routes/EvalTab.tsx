import { useState, useEffect } from "react";
import axios from "axios";

const KB_API = "/api/kb";

interface EvalResult {
  module: string;
  model_provider: string;
  model_name: string;
  total_cases: number;
  avg_latency_ms: number;
  total_cost_usd: number;
  avg_quality: number;
  safety_rate: number;
}

export default function EvalTab() {
  const [results, setResults] = useState<EvalResult[]>([]);
  const [running, setRunning] = useState(false);
  const [output, setOutput] = useState("");
  const providers = ["anthropic", "nvidia", "gemini"];
  const [selectedProviders, setSelectedProviders] = useState(["anthropic", "nvidia"]);
  const modules = ["knowledge_brain", "inbox_agent", "meeting_intelligence"];
  const [selectedModules, setSelectedModules] = useState(modules);

  useEffect(() => {
    loadResults();
  }, []);

  async function loadResults() {
    try {
      const res = await axios.get(`${KB_API}/api/v1/eval/results`);
      setResults(res.data);
    } catch (e) {
      console.error("Failed to load eval results", e);
    }
  }

  async function runEvaluation() {
    setRunning(true);
    setOutput("");
    try {
      const res = await axios.post(`${KB_API}/api/v1/eval/run`, {
        providers: selectedProviders,
        modules: selectedModules,
      });
      setOutput(res.data.message || "Evaluation started");
      // Poll for results
      pollResults();
    } catch (e) {
      console.error("Evaluation failed", e);
      setOutput("Evaluation failed: " + (axios.isAxiosError(e) ? e.response?.data?.error || e.message : String(e)));
    } finally {
      setRunning(false);
    }
  }

  async function pollResults() {
    for (let i = 0; i < 30; i++) {
      await new Promise(r => setTimeout(r, 5000));
      try {
        const res = await axios.get(`${KB_API}/api/v1/eval/results`);
        setResults(res.data);
        if (res.data.length > 0) {
          setOutput("Evaluation completed");
          break;
        }
      } catch (e) {
        // Continue polling
      }
    }
  }

  function toggleProvider(provider: string) {
    setSelectedProviders(prev =>
      prev.includes(provider) ? prev.filter(p => p !== provider) : [...prev, provider]
    );
  }

  function toggleModule(module: string) {
    setSelectedModules(prev =>
      prev.includes(module) ? prev.filter(m => m !== module) : [...prev, module]
    );
  }

  return (
    <div>
      <h1 className="page-title">Evaluation</h1>

      <div className="card" style={{ marginBottom: 24 }}>
        <div className="card-header"><div className="card-title">Run Evaluation</div></div>
        <div className="card-body">
          <div style={{ marginBottom: 16 }}>
            <h4 style={{ marginBottom: 12 }}>Models</h4>
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
              {providers.map(p => (
                <label key={p} style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={selectedProviders.includes(p)}
                    onChange={() => toggleProvider(p)}
                  />
                  <span>{p}</span>
                </label>
              ))}
            </div>
          </div>

          <div style={{ marginBottom: 16 }}>
            <h4 style={{ marginBottom: 12 }}>Modules</h4>
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
              {modules.map(m => (
                <label key={m} style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={selectedModules.includes(m)}
                    onChange={() => toggleModule(m)}
                  />
                  <span>{m}</span>
                </label>
              ))}
            </div>
          </div>

          <button
            className="btn btn-primary"
            onClick={runEvaluation}
            disabled={running || selectedProviders.length === 0 || selectedModules.length === 0}
          >
            {running ? "Running..." : "Run Evaluation"}
          </button>

          {output && (
            <div className="code-block" style={{ marginTop: 16 }}>
              {output}
            </div>
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-header"><div className="card-title">Results Summary</div></div>
        <div className="card-body">
          {results.length === 0 ? (
            <div className="empty-state">
              <div className="empty-state-icon">📊</div>
              <p>No evaluation results yet. Run an evaluation to see results.</p>
            </div>
          ) : (
            <div className="table-container">
              <table>
                <thead>
                  <tr>
                    <th>Module</th>
                    <th>Provider</th>
                    <th>Model</th>
                    <th>Cases</th>
                    <th>Avg Latency</th>
                    <th>Total Cost</th>
                    <th>Avg Quality</th>
                    <th>Safety Rate</th>
                  </tr>
                </thead>
                <tbody>
                  {results.map((r, i) => (
                    <tr key={i}>
                      <td>{r.module}</td>
                      <td>{r.model_provider}</td>
                      <td>{r.model_name}</td>
                      <td>{r.total_cases}</td>
                      <td>{Math.round(r.avg_latency_ms)}ms</td>
                      <td>${r.total_cost_usd.toFixed(4)}</td>
                      <td>{(r.avg_quality * 100).toFixed(1)}%</td>
                      <td>{(r.safety_rate * 100).toFixed(1)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}