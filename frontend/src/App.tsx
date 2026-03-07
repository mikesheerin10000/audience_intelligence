import { lazy, Suspense } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";

import Home from "./pages/Home";
import DailyBrief from "./pages/DailyBrief";
import ThemeToggle from "./components/ThemeToggle";

const TopicDetail = lazy(() => import("./pages/TopicDetail"));
const Backtests = lazy(() => import("./pages/Backtests"));
const SourceHealth = lazy(() => import("./pages/SourceHealth"));
const SourceConfig = lazy(() => import("./pages/SourceConfig"));
const Operations = lazy(() => import("./pages/Operations"));
const Settings = lazy(() => import("./pages/Settings"));
const TimeMachine = lazy(() => import("./pages/TimeMachine"));
const TikTokDiscovery = lazy(() => import("./pages/TikTokDiscovery"));
const InstagramDiscovery = lazy(() => import("./pages/InstagramDiscovery"));

const DigestSettings = lazy(() => import("./pages/DigestSettings"));

const navSections = [
  {
    label: "Main",
    items: [
      { path: "/", label: "Dashboard" },
      { path: "/kindle", label: "Kindle" },
      { path: "/tiktok", label: "TikTok" },
      { path: "/instagram", label: "Instagram" },
    ],
  },
  {
    label: "Archive",
    items: [
      { path: "/time-machine", label: "Time Machine" },
      { path: "/backtests", label: "Backtests" },
    ],
  },
  {
    label: "Admin",
    items: [
      { path: "/operations", label: "Operations" },
      { path: "/source-health", label: "Source Health" },
      { path: "/digest", label: "Digest" },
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
          <ThemeToggle />
          <div className="status-pill">
            <span className="status-dot" />
            Backend connected
          </div>
          <p className="sidebar-note">
            This is a demo version of the Audience Intelligence platform.
          </p>
        </div>
      </aside>

      <main className="main">
        <Suspense fallback={<div style={{ padding: "2rem" }}>Loading...</div>}>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/kindle" element={<DailyBrief />} />
            <Route path="/topics" element={<Navigate to="/kindle" replace />} />
            <Route path="/topics/:topicId" element={<TopicDetail />} />
            <Route path="/tiktok" element={<TikTokDiscovery />} />
            <Route path="/instagram" element={<InstagramDiscovery />} />
            <Route path="/time-machine" element={<TimeMachine />} />
            <Route path="/backtests" element={<Backtests />} />
            <Route path="/operations" element={<Operations />} />
            <Route path="/source-health" element={<SourceHealth />} />
            <Route path="/source-config" element={<SourceConfig />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/digest" element={<DigestSettings />} />
          </Routes>
        </Suspense>
      </main>
    </div>
  );
}
