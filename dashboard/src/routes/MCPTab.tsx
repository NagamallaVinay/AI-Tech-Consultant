import { useState } from "react";
import axios from "axios";

const KB_API = "/api/kb";

interface MCPTool {
  name: string;
  description: string;
  inputSchema: Record<string, unknown>;
}

export default function MCPTab() {
  const [tools, setTools] = useState<MCPTool[]>([]);
  const [selectedTool, setSelectedTool] = useState<string>("");
  const [toolInput, setToolInput] = useState("");
  const [result, setResult] = useState<string>("");
  const [loading, setLoading] = useState(false);

  const toolSchemas: Record<string, string> = {
    search_knowledge_base: JSON.stringify({
      query: "your search query",
      top_k: 10,
      search_mode: "hybrid",
    }, null, 2),
    ingest_url: JSON.stringify({
      url: "https://example.com/page",
      source_type: "web",
      metadata: {},
    }, null, 2),
  };

  async function loadTools() {
    try {
      const res = await axios.get(`${KB_API}/api/v1/mcp/tools`);
      // Parse the MCP tool definitions
      const toolsData = JSON.parse(res.data.tools || "[]");
      setTools(toolsData);
    } catch (e) {
      console.error("Failed to load MCP tools", e);
    }
  }

  async function callTool() {
    if (!selectedTool || !toolInput.trim()) return;
    setLoading(true);
    try {
      const input = JSON.parse(toolInput);
      const res = await axios.post(`${KB_API}/api/v1/mcp/call`, {
        tool: selectedTool,
        arguments: input,
      });
      setResult(res.data.content?.[0]?.text || JSON.stringify(res.data, null, 2));
    } catch (e) {
      setResult("Error: " + (axios.isAxiosError(e) ? e.response?.data?.error || e.message : String(e)));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <h1 className="page-title">MCP Tools</h1>

      <div className="grid grid-2" style={{ marginBottom: 24, gap: 16 }}>
        <div className="card">
          <div className="card-header">
            <div className="card-title">Available Tools</div>
            <button className="btn btn-secondary btn-sm" onClick={loadTools}>Refresh</button>
          </div>
          <div className="card-body">
            {tools.length === 0 ? (
              <div className="empty-state">
                <div className="empty-state-icon">🔧</div>
                <p>No tools loaded. Click Refresh to load MCP tools.</p>
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                {tools.map(tool => (
                  <div
                    key={tool.name}
                    className={`card ${selectedTool === tool.name ? "border-primary" : ""}`}
                    style={{ cursor: "pointer", borderWidth: selectedTool === tool.name ? 2 : 1 }}
                    onClick={() => {
                      setSelectedTool(tool.name);
                      setToolInput(toolSchemas[tool.name] || "{}");
                    }}
                  >
                    <div className="card-body" style={{ padding: 16 }}>
                      <div style={{ fontWeight: 600, marginBottom: 4 }}>{tool.name}</div>
                      <div style={{ fontSize: "0.875rem", color: "var(--text-muted)" }}>{tool.description}</div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="card">
          <div className="card-header"><div className="card-title">Invoke Tool</div></div>
          <div className="card-body">
            {selectedTool ? (
              <>
                <div className="form-group">
                  <label className="form-label">Selected Tool: {selectedTool}</label>
                </div>
                <div className="form-group">
                  <label className="form-label">Input (JSON)</label>
                  <textarea
                    className="form-textarea font-mono"
                    value={toolInput}
                    onChange={e => setToolInput(e.target.value)}
                    placeholder='{"query": "example search", "top_k": 5}'
                    rows={8}
                  />
                </div>
                <button className="btn btn-primary" onClick={callTool} disabled={loading}>
                  {loading ? "Invoking..." : "Invoke Tool"}
                </button>
                {result && (
                  <div className="code-block" style={{ marginTop: 16 }}>
                    {result}
                  </div>
                )}
              </>
            ) : (
              <div className="empty-state">
                <div className="empty-state-icon">👈</div>
                <p>Select a tool from the left to invoke it.</p>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}