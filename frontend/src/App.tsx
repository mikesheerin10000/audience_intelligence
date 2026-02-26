import { NavLink, Route, Routes } from "react-router-dom";

import DailyBrief from "./pages/DailyBrief";
import KindleDiscovery from "./pages/KindleDiscovery";
import TopicDetail from "./pages/TopicDetail";
import Backtests from "./pages/Backtests";
import SourceHealth from "./pages/SourceHealth";
import SourceConfig from "./pages/SourceConfig";
import Operations from "./pages/Operations";
import Settings from "./pages/Settings";

const navSections = [
  {
    label: "Discover",
    items: [
      { path: "/", label: "Daily Brief" },
      { path: "/kindle", label: "Kindle Discovery" },
      { path: "/topics", label: "Topic Detail" },
    ],
  },
  {
    label: "Backtest",
    items: [{ path: "/backtests", label: "Backtests" }],
  },
  {
    label: "Operate",
    items: [{ path: "/operations", label: "Operations" }],
  },
  {
    label: "Admin",
    items: [
      { path: "/source-health", label: "Source Health" },
      { path: "/source-config", label: "Source Config" },
      { path: "/settings", label: "Settings" },
    ],
  },
];

export default function App() {
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">AI</div>
          <div>
            <div className="brand-title">Audience Intelligence</div>
            <div className="brand-subtitle">Cross-platform attention radar</div>
          </div>
        </div>

        <nav className="nav">
          {navSections.map((section) => (
            <div className="nav-section" key={section.label}>
              <div className="nav-section-title">{section.label}</div>
              {section.items.map((item) => (
                <NavLink
                  key={item.path}
                  to={item.path}
                  end={item.path === "/"}
                  className={({ isActive }) =>
                    `nav-link${isActive ? " is-active" : ""}`
                  }
                >
                  {item.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="status-pill">
            <span className="status-dot" />
            Backend connected
          </div>
          <p className="sidebar-note">
            This UI talks to the Python API. Start it with
            <span className="code-inline"> just api</span>.
          </p>
        </div>
      </aside>

      <main className="main">
        <Routes>
          <Route path="/" element={<DailyBrief />} />
          <Route path="/kindle" element={<KindleDiscovery />} />
          <Route path="/topics" element={<TopicDetail />} />
          <Route path="/topics/:topicId" element={<TopicDetail />} />
          <Route path="/backtests" element={<Backtests />} />
          <Route path="/operations" element={<Operations />} />
          <Route path="/source-health" element={<SourceHealth />} />
          <Route path="/source-config" element={<SourceConfig />} />
          <Route path="/settings" element={<Settings />} />
        </Routes>
      </main>
    </div>
  );
}
