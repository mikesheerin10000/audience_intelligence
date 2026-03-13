import { lazy, Suspense, useState, useCallback, useEffect } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";

import Home from "./pages/Home";
import KindleSignals from "./pages/KindleSignals";
import ThemeToggle from "./components/ThemeToggle";
import BackendStatus from "./components/BackendStatus";
import ErrorBoundary from "./components/ErrorBoundary";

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
const AboutTheData = lazy(() => import("./pages/AboutTheData"));
const BookDetail = lazy(() => import("./pages/BookDetail"));
const KindleDiscovery = lazy(() => import("./pages/KindleDiscovery"));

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
  {
    label: "Reference",
    items: [{ path: "/about-the-data", label: "About the Data" }],
  },
];

const MOBILE_MQ = `(max-width: 1100px)`;

function useMobileMatch() {
  const [isMobile, setIsMobile] = useState(() =>
    typeof window !== "undefined" && window.matchMedia
      ? window.matchMedia(MOBILE_MQ).matches
      : false,
  );

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia(MOBILE_MQ);
    setIsMobile(mq.matches);
    const handler = (e: MediaQueryListEvent) => setIsMobile(e.matches);
    if (mq.addEventListener) {
      mq.addEventListener("change", handler);
      return () => mq.removeEventListener("change", handler);
    }
    // Safari < 14 fallback
    mq.addListener(handler);
    return () => mq.removeListener(handler);
  }, []);

  return isMobile;
}

function RouteLoadingFallback() {
  return (
    <div className="route-loading" role="status" aria-live="polite">
      <span className="loading-spinner" aria-hidden="true" />
      <span>Loading page...</span>
    </div>
  );
}

export default function App() {
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  const isMobile = useMobileMatch();
  const closeMenu = useCallback(() => setMenuOpen(false), []);

  // Close drawer on route change
  useEffect(() => {
    setMenuOpen(false);
  }, [location.pathname]);

  // Close drawer when leaving mobile viewport
  useEffect(() => {
    if (!isMobile) setMenuOpen(false);
  }, [isMobile]);

  // Escape key closes drawer
  useEffect(() => {
    if (!menuOpen) return;
    const handler = (e: KeyboardEvent) => { if (e.key === "Escape") setMenuOpen(false); };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [menuOpen]);

  // Lock body scroll while drawer is open
  useEffect(() => {
    if (menuOpen) {
      document.body.style.overflow = "hidden";
    } else {
      document.body.style.overflow = "";
    }
    return () => { document.body.style.overflow = ""; };
  }, [menuOpen]);

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-to-content">
        Skip to content
      </a>
      <button
        className="hamburger"
        onClick={() => setMenuOpen((v) => !v)}
        aria-label="Toggle navigation"
        aria-expanded={menuOpen}
        aria-controls="sidebar-nav"
      >
        <span className={`hamburger-bar${menuOpen ? " open" : ""}`} />
        <span className={`hamburger-bar${menuOpen ? " open" : ""}`} />
        <span className={`hamburger-bar${menuOpen ? " open" : ""}`} />
      </button>

      {menuOpen && <div className="sidebar-overlay" onClick={closeMenu} />}

      <aside
        id="sidebar-nav"
        className={`sidebar${menuOpen ? " is-open" : ""}`}
        aria-hidden={isMobile && !menuOpen ? true : undefined}
      >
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
                  onClick={closeMenu}
                >
                  {item.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        <div className="sidebar-footer">
          <ThemeToggle />
          <BackendStatus />
        </div>
      </aside>

      <main id="main-content" className="main" {...(menuOpen ? { inert: "", "aria-hidden": true } : {})}>
        <ErrorBoundary key={location.pathname}>
          <Suspense fallback={<RouteLoadingFallback />}>
            <Routes>
              <Route path="/" element={<Home />} />
              <Route path="/kindle" element={<KindleSignals />} />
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
              <Route path="/kindle/categories" element={<KindleDiscovery />} />
              <Route path="/book/:asin" element={<BookDetail />} />
              <Route path="/about-the-data" element={<AboutTheData />} />
            </Routes>
          </Suspense>
        </ErrorBoundary>
      </main>
    </div>
  );
}
