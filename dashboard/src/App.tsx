import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";

const tabs = [
  { path: "/knowledge", label: "Knowledge", icon: "🧠" },
  { path: "/inbox", label: "Inbox", icon: "📧" },
  { path: "/meeting", label: "Meeting", icon: "🤝" },
  { path: "/eval", label: "Evaluation", icon: "📊" },
  { path: "/mcp", label: "MCP Tools", icon: "🔧" },
] as const;

function App() {
  const [activeTab, setActiveTab] = useState("/knowledge");

  return (
    <div className="app">
      <header className="header">
        <div className="header-content">
          <a href="/" className="logo">AI Business Assistant</a>
          <nav className="nav-tabs" role="tablist">
            {tabs.map((tab) => (
              <NavLink
                key={tab.path}
                to={tab.path}
                className={({ isActive }) => `nav-tab ${isActive ? "active" : ""}`}
                role="tab"
                aria-selected={activeTab === tab.path}
                onClick={() => setActiveTab(tab.path)}
              >
                <span>{tab.icon}</span> {tab.label}
              </NavLink>
            ))}
          </nav>
          <div className="status-indicator">
            <span className="status-dot status-healthy"></span>
            <span>All services healthy</span>
          </div>
        </div>
      </header>
      <main className="main">
        <Outlet />
      </main>
    </div>
  );
}

export default App;