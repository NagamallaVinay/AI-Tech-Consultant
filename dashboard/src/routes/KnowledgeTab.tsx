import { useState, useEffect } from "react";
import axios from "axios";

const KB_API = "/api/kb";

interface HealthResponse {
  status: string;
  service: string;
  version: string;
  dependencies: Record<string, string>;
}

interface SearchResult {
  chunk_id: string;
  document_id: string;
  content: string;
  score: number;
  citation: {
    title: string;
    source_uri: string;
    locator: string;
  };
}

interface SearchResponse {
  results: SearchResult[];
  query: string;
  search_mode: string;
  latency_ms: number;
}

interface AnswerResponse {
  conversation_id: string;
  escalation_id?: string;
  abstention_reason?: string;
  answer: string;
  citations: SearchResult[];
  abstained: boolean;
  confidence: number;
  latency_ms: number;
}

export default function KnowledgeTab() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [query, setQuery] = useState("");
  const [searchResults, setSearchResults] = useState<SearchResult[]>([]);
  const [answer, setAnswer] = useState<AnswerResponse | null>(null);
  const [conversation, setConversation] = useState<string>();
  const [turns, setTurns] = useState<{ query: string; answer: string }[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [searchMode, setSearchMode] = useState<"hybrid" | "vector" | "keyword">("hybrid");
  const [topK, setTopK] = useState(10);

  useEffect(() => {
    checkHealth();
  }, []);

  async function checkHealth() {
    try {
      const res = await axios.get(`${KB_API}/health`);
      setHealth(res.data);
    } catch (e) {
      console.error("Health check failed", e);
    }
  }

  async function handleSearch() {
    if (!query.trim()) return;
    setError("");
    setLoading(true);
    try {
      const res = await axios.post<SearchResponse>(`${KB_API}/api/v1/search`, {
        query,
        top_k: topK,
        search_mode: searchMode,
        rerank: true,
      });
      setSearchResults(res.data.results);
      setAnswer(null);
    } catch (e) {
      setError(axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Search failed.");
    } finally {
      setLoading(false);
    }
  }

  async function handleAnswer() {
    if (!query.trim()) return;
    setError("");
    setLoading(true);
    try {
      const res = await axios.post<AnswerResponse>(`${KB_API}/api/v1/answer`, {
        query,
        top_k: 5,
        conversation_id: conversation,
      });
      setAnswer(res.data);
      setConversation(res.data.conversation_id);
      setTurns((previous) => [...previous.slice(-9), { query, answer: res.data.answer }]);
      setSearchResults(res.data.citations);
    } catch (e) {
      setError(axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Answer request failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <h1 className="page-title">Knowledge Brain</h1>

      <div className="grid grid-4" style={{ marginBottom: 24 }}>
        <div className="stat-card">
          <div className="stat-label">Service Status</div>
          <div className="stat-value">
            <span className="status-indicator">
              <span className={`status-dot ${health?.status === "healthy" ? "status-healthy" : "status-down"}`}></span>
              {health?.status || "unknown"}
            </span>
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Version</div>
          <div className="stat-value">{health?.version || "-"}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Database</div>
          <div className="stat-value">
            <span className="badge badge-success">{health?.dependencies?.database || "unknown"}</span>
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Model Registry</div>
          <div className="stat-value">
            <span className="badge badge-info">{health?.dependencies?.model_registry || "unknown"}</span>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <div className="card-title">Search & Answer</div>
        </div>
        <div className="card-body">
          <div className="form-group">
            <label className="form-label">Query</label>
            <textarea
              className="form-textarea"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Enter your question or search query..."
              rows={3}
            />
          </div>

          <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end" }}>
            <div className="form-group" style={{ flex: 1, minWidth: 150 }}>
              <label className="form-label">Search Mode</label>
              <select className="form-select" value={searchMode} onChange={(e) => setSearchMode(e.target.value as any)}>
                <option value="hybrid">Hybrid (Vector + Keyword)</option>
                <option value="vector">Vector Only</option>
                <option value="keyword">Keyword Only</option>
              </select>
            </div>
            <div className="form-group" style={{ minWidth: 100 }}>
              <label className="form-label">Top K</label>
              <input type="number" className="form-input" value={topK} onChange={(e) => setTopK(Number(e.target.value))} min={1} max={50} />
            </div>
            <button className="btn btn-primary" onClick={handleSearch} disabled={loading || !query.trim()}>
              {loading ? "Searching..." : "Search"}
            </button>
            <button className="btn btn-secondary" onClick={handleAnswer} disabled={loading || !query.trim()}>
              {loading ? "Answering..." : "Get Grounded Answer"}
            </button>
          </div>
        </div>
      </div>

      {error && <p role="alert">{error}</p>}
      {turns.length > 0 && (
        <div className="card" style={{ marginTop: 16 }}>
          <div className="card-header">
            <div className="card-title">Conversation</div>
            <button className="btn btn-secondary" type="button" disabled={loading} onClick={() => {
              setConversation(undefined);
              setTurns([]);
              setAnswer(null);
              setSearchResults([]);
            }}>New conversation</button>
          </div>
          <div className="card-body" aria-live="polite">
            {turns.slice(0, -1).map((turn, i) => (
              <div key={i}><strong>{turn.query}</strong><p>{turn.answer}</p></div>
            ))}
            <strong>{turns[turns.length - 1]?.query}</strong>
          </div>
        </div>
      )}

      {answer && (
        <div className="card" style={{ marginTop: 16 }}>
          <div className="card-header">
            <div className="card-title">Grounded Answer</div>
            <div className="badge badge-info">{answer.latency_ms}ms</div>
          </div>
          <div className="card-body">
            <div style={{ whiteSpace: "pre-wrap", marginBottom: 16 }}>{answer.answer}</div>
            <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
              <span className={`badge ${answer.abstained ? "badge-warning" : "badge-success"}`}>
                {answer.abstained ? "Abstained" : "Answered"}
              </span>
              {answer.escalation_id && <span>Queued for expert review</span>}
              {answer.abstention_reason === "provider_unavailable" && <span>Model temporarily unavailable</span>}
            </div>
          </div>
        </div>
      )}

      {searchResults.length > 0 && (
        <div className="card" style={{ marginTop: 16 }}>
          <div className="card-header">
            <div className="card-title">Search Results ({searchResults.length})</div>
          </div>
          <div className="card-body">
            <div className="table-container">
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Score</th>
                    <th>Content Preview</th>
                    <th>Citation</th>
                  </tr>
                </thead>
                <tbody>
                  {searchResults.map((result, i) => (
                    <tr key={result.chunk_id}>
                      <td>{i + 1}</td>
                      <td><span className="badge badge-info">{Math.round(result.score * 100)}%</span></td>
                      <td style={{ maxWidth: 400 }}>{result.content.slice(0, 200)}...</td>
                      <td>
                        <div><strong>{
                          result.citation.source_uri.startsWith("https://") || result.citation.source_uri.startsWith("http://") ||
                            result.citation.source_uri.startsWith("/api/v1/documents/") ? (
                            <a href={result.citation.source_uri.startsWith("/api/v1/") ? KB_API + result.citation.source_uri : result.citation.source_uri}
                              target="_blank" rel="noreferrer">{result.citation.title}</a>
                          ) : result.citation.title
                        }</strong></div>
                        <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>{result.citation.locator}</div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {(!answer && searchResults.length === 0 && !loading) && (
        <div className="card">
          <div className="card-body empty-state">
            <div className="empty-state-icon">🔍</div>
            <p>Enter a query above to search the knowledge base or get a grounded answer.</p>
          </div>
        </div>
      )}
    </div>
  );
}