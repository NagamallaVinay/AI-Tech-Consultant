import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { Icon, kb, useLoad, type IconName } from "./ui";

const primary: { path: string; label: string; icon: IconName }[] = [
  { path: "/overview", label: "Overview", icon: "overview" },
  { path: "/knowledge", label: "Knowledge Brain", icon: "knowledge" },
  { path: "/inbox", label: "Inbox Agent", icon: "inbox" },
  { path: "/meeting", label: "Meeting Intelligence", icon: "meeting" },
];
const workspace: typeof primary = [
  { path: "/eval", label: "Evaluations", icon: "eval" },
  { path: "/settings", label: "Settings", icon: "settings" },
];
type Theme = "system" | "light" | "dark";
const companyInfo = async () => (await kb.get<{ company: string }>("/workspace/settings")).data;

export default function App() {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("sidebar") === "compact");
  const [drawer, setDrawer] = useState(false);
  const [theme, setTheme] = useState<Theme>(() => {
    const value = localStorage.getItem("theme");
    return value === "light" || value === "dark" ? value : "system";
  });
  const { pathname } = useLocation();
  const { data, refresh } = useLoad(companyInfo);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("theme", theme);
  }, [theme]);
  useEffect(() => {
    localStorage.setItem("sidebar", collapsed ? "compact" : "wide");
  }, [collapsed]);
  useEffect(() => { setDrawer(false); }, [pathname]);
  useEffect(() => {
    function close(event: KeyboardEvent) { if (event.key === "Escape") setDrawer(false); }
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, []);
  const title = [...primary, ...workspace].find(item => item.path === pathname)?.label ?? "Workspace";

  function links(items: typeof primary) {
    return items.map(({ path, label, icon }) => <NavLink key={path} to={path} title={label} aria-label={label}
      className={({ isActive }) => "side-link" + (isActive ? " active" : "")}>
      <Icon name={icon} /><span>{label}</span>
    </NavLink>);
  }

  return <div className={`shell ${collapsed ? "compact" : ""} ${drawer ? "drawer-open" : ""}`}>
    <a className="skip-link" href="#main-content">Skip to content</a>
    {drawer && <button className="drawer-backdrop" aria-label="Close navigation" onClick={() => setDrawer(false)} />}
    <aside className="sidebar" id="sidebar">
      <NavLink className="brand" to="/overview" aria-label="AI Tech Consultant home">
        <span className="brand-mark"><Icon name="logo" size={24} /></span>
        <span className="brand-copy"><strong>AI Tech Consultant</strong><small>Operations workspace</small></span>
      </NavLink>
      <nav aria-label="Main navigation">
        <div className="nav-group">Workspace</div>{links(primary)}
        <div className="nav-group">Administration</div>{links(workspace)}
      </nav>
      <div className="sidebar-bottom">
        <div className="workspace-name"><span className="workspace-initial">{data?.company?.slice(0, 1) || "W"}</span>
          <span><strong>{data?.company ?? "Local workspace"}</strong><small>Local environment</small></span></div>
        <button className="collapse-button" onClick={() => setCollapsed(!collapsed)} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-controls="sidebar" title={collapsed ? "Expand sidebar" : "Collapse sidebar"}><Icon name="chevron" /></button>
      </div>
    </aside>
    <div className="stage">
      <header className="topbar">
        <div className="breadcrumb"><button className="mobile-menu" onClick={() => setDrawer(!drawer)} aria-expanded={drawer}
          aria-controls="sidebar" aria-label="Open navigation"><Icon name="menu" /></button><span>Workspace</span><span aria-hidden="true">/</span><strong>{title}</strong></div>
        <label className="theme-select"><span>Theme</span><select aria-label="Theme" value={theme} onChange={event => setTheme(event.target.value as Theme)}>
          <option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option>
        </select></label>
      </header>
      <main className="main" id="main-content" tabIndex={-1}><Outlet context={{ refreshCompany: refresh }} /></main>
    </div>
  </div>;
}
