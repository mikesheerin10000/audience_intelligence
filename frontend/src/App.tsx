import { lazy, Suspense, useState, useCallback, useEffect } from "react";
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";

import Home from "./pages/Home";
import ThemeToggle from "./components/ThemeToggle";
import BackendStatus from "./components/BackendStatus";
import ErrorBoundary from "./components/ErrorBoundary";
import { SkeletonCard, SkeletonText } from "./components/Skeleton";
import ChangePassword from "./pages/ChangePassword";
import Login from "./pages/Login";
import { AuthUser, changePassword, getCachedCurrentUser, getCurrentUser, login, logout } from "./lib/auth";
import { ApiError, getJson } from "./lib/api";
import {
  loadAboutTheData,
  loadKindleSignals,
  loadTikTokDiscovery,
  preloadRoute,
} from "./lib/routePreload";

const TopicDetail = lazy(() => import("./pages/TopicDetail"));
const WatchlistPortfolio = lazy(() => import("./pages/WatchlistPortfolio"));
const Backtests = lazy(() => import("./pages/Backtests"));
const SourceHealth = lazy(() => import("./pages/SourceHealth"));
const SourceConfig = lazy(() => import("./pages/SourceConfig"));
const Operations = lazy(() => import("./pages/Operations"));
const Settings = lazy(() => import("./pages/Settings"));
const TimeMachine = lazy(() => import("./pages/TimeMachine"));
const KindleSignals = lazy(loadKindleSignals);
const TikTokDiscovery = lazy(loadTikTokDiscovery);
const InstagramDiscovery = lazy(() => import("./pages/InstagramDiscovery"));

const DigestSettings = lazy(() => import("./pages/DigestSettings"));
const AboutTheData = lazy(loadAboutTheData);
const BookDetail = lazy(() => import("./pages/BookDetail"));
const KindleDiscovery = lazy(() => import("./pages/KindleDiscovery"));

const baseNavSections = [
  {
    label: "Main",
    items: [
      { path: "/", label: "Inbox" },
      { path: "/watchlist", label: "Watchlist / Portfolio" },
      { path: "/kindle", label: "Kindle" },
      { path: "/tiktok", label: "TikTok" },
    ],
  },
  {
    label: "Reference",
    items: [
      { path: "/about-the-data", label: "About the Data" },
    ],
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

function LoadingScreen() {
  return (
    <div className="app-shell" aria-busy="true">
      <a href="#main-content" className="skip-to-content">
        Skip to content
      </a>

      <aside className="sidebar" aria-hidden="true">
        <div className="brand">
          <div className="brand-icon">AI</div>
          <div>
            <div className="brand-title">Audience Intelligence</div>
            <div className="brand-subtitle">Cross-platform attention radar</div>
          </div>
        </div>

        <nav className="nav">
          <div className="nav-section">
            <div className="nav-section-title">Main</div>
            <div style={{ display: "grid", gap: "0.5rem" }}>
              <div className="skeleton skeleton-text" style={{ height: "2.25rem", width: "100%", borderRadius: "10px" }} />
              <div className="skeleton skeleton-text" style={{ height: "2.25rem", width: "100%", borderRadius: "10px" }} />
              <div className="skeleton skeleton-text" style={{ height: "2.25rem", width: "100%", borderRadius: "10px" }} />
            </div>
          </div>
        </nav>
      </aside>

      <main id="main-content" className="main">
        <div className="page" role="status" aria-live="polite" aria-label="Loading workspace">
          <div style={{ display: "grid", gap: "0.6rem", maxWidth: "22rem" }}>
            <div className="eyebrow">Loading</div>
            <SkeletonText width="12rem" />
            <SkeletonText width="20rem" />
          </div>
          <div className="grid grid-4">
            <SkeletonCard count={4} />
          </div>
        </div>
      </main>
    </div>
  );
}

export default function App() {
  const [cachedAuthUser] = useState<AuthUser | null>(() => getCachedCurrentUser());
  const [menuOpen, setMenuOpen] = useState(false);
  const [authLoading, setAuthLoading] = useState(cachedAuthUser == null);
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [authUser, setAuthUser] = useState<AuthUser | null>(cachedAuthUser);
  const [showBackendStatus, setShowBackendStatus] = useState(false);
  const [showKindleBadge, setShowKindleBadge] = useState(false);
  const [highAlertCount, setHighAlertCount] = useState(0);
  const location = useLocation();
  const navigate = useNavigate();
  const isMobile = useMobileMatch();
  const closeMenu = useCallback(() => setMenuOpen(false), []);
  const hasCachedUser = cachedAuthUser != null;
  const isAuthenticated = authUser != null;

  useEffect(() => {
    let ignore = false;

    if (!hasCachedUser) {
      setAuthLoading(true);
    }
    getCurrentUser()
      .then((user) => {
        if (ignore) return;
        setAuthError(null);
        setAuthUser(user);
      })
      .catch((err) => {
        if (ignore) return;
        if (hasCachedUser) {
          console.warn("Auth revalidation failed, using cached user", err);
          return;
        }
        setAuthError(err instanceof Error ? err.message : "Failed to load session");
        setAuthUser(null);
      })
      .finally(() => {
        if (!ignore) {
          setAuthLoading(false);
        }
      });

    return () => {
      ignore = true;
    };
  }, [hasCachedUser]);

  useEffect(() => {
    if (!isAuthenticated) {
      setShowBackendStatus(false);
      setShowKindleBadge(false);
      return;
    }
    const timerId = window.setTimeout(() => {
      setShowBackendStatus(true);
      setShowKindleBadge(true);
    }, 250);
    return () => window.clearTimeout(timerId);
  }, [isAuthenticated]);

  const [badgeRefreshKey, setBadgeRefreshKey] = useState(0);

  useEffect(() => {
    if (!isAuthenticated || !showKindleBadge) return;
    let cancelled = false;
    getJson<{ high?: { count: number } }>("/api/alerts/triage-summary?max_age_days=7&source=kindle&status=new")
      .then((data) => {
        if (!cancelled) setHighAlertCount(data.high?.count ?? 0);
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [isAuthenticated, showKindleBadge, location.pathname, badgeRefreshKey]);

  useEffect(() => {
    const handler = () => setBadgeRefreshKey((k) => k + 1);
    window.addEventListener("triage-changed", handler);
    return () => window.removeEventListener("triage-changed", handler);
  }, []);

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

  const submitLogin = useCallback(async (username: string, password: string) => {
    try {
      setAuthBusy(true);
      setAuthError(null);
      const user = await login(username, password);
      setAuthUser(user);
      navigate(user.must_change_password ? "/change-password" : "/", { replace: true });
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Failed to sign in");
    } finally {
      setAuthBusy(false);
    }
  }, [navigate]);

  const submitPasswordChange = useCallback(
    async (currentPassword: string, newPassword: string) => {
      try {
        setAuthBusy(true);
        setAuthError(null);
        const user = await changePassword(currentPassword, newPassword);
        setAuthUser(user);
        navigate("/", { replace: true });
      } catch (err) {
        setAuthError(err instanceof Error ? err.message : "Failed to update password");
      } finally {
        setAuthBusy(false);
      }
    },
    [navigate],
  );

  const submitLogout = useCallback(async () => {
    try {
      setAuthBusy(true);
      setAuthError(null);
      await logout();
      setAuthUser(null);
      setMenuOpen(false);
      navigate("/login", { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setAuthError(err.message);
      } else {
        setAuthError("Failed to log out");
      }
    } finally {
      setAuthBusy(false);
    }
  }, [navigate]);

  if (authLoading) {
    return <LoadingScreen />;
  }

  if (!authUser) {
    return (
      <Routes>
        <Route
          path="/login"
          element={<Login busy={authBusy} error={authError} onSubmit={submitLogin} />}
        />
        <Route path="*" element={<Navigate replace to="/login" />} />
      </Routes>
    );
  }

  if (authUser.must_change_password && location.pathname !== "/change-password") {
    return (
      <Routes>
        <Route
          path="/change-password"
          element={
            <ChangePassword
              busy={authBusy}
              error={authError}
              forced
              onSubmit={submitPasswordChange}
            />
          }
        />
        <Route path="*" element={<Navigate replace to="/change-password" />} />
      </Routes>
    );
  }

  const navSections = authUser.is_admin
    ? [
        ...baseNavSections,
        {
          label: "Admin",
          items: [
            { path: "/operations", label: "Operations" },
            { path: "/settings", label: "Settings" },
          ],
        },
      ]
    : baseNavSections;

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

      {menuOpen && <div className="sidebar-overlay" onClick={closeMenu} role="presentation" aria-hidden="true" />}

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
                  onMouseEnter={() => preloadRoute(item.path)}
                  onFocus={() => preloadRoute(item.path)}
                >
                  {item.label}
                  {item.path === "/kindle" && highAlertCount > 0 && (
                    <span className="nav-badge" aria-label={`${highAlertCount} high-confidence alerts`}>
                      {highAlertCount}
                    </span>
                  )}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        <div className="sidebar-footer">
          <ThemeToggle />
          {showBackendStatus ? <BackendStatus /> : null}
          <div className="account-panel">
            <div className="account-name">{authUser.username}</div>
            <div className="account-actions">
              <button
                className="button ghost"
                onClick={() => {
                  setAuthError(null);
                  navigate("/change-password");
                }}
                type="button"
              >
                Change password
              </button>
              <button className="button ghost" onClick={submitLogout} type="button">
                Log out
              </button>
            </div>
          </div>
        </div>
      </aside>

      <main id="main-content" className="main" {...(menuOpen ? { inert: "", "aria-hidden": true } : {})}>
        <ErrorBoundary key={location.pathname}>
          <Suspense fallback={<RouteLoadingFallback />}>
            <Routes>
              <Route path="/login" element={<Navigate to="/" replace />} />
              <Route
                path="/change-password"
                element={
                  <ChangePassword
                    busy={authBusy}
                    error={authError}
                    forced={authUser.must_change_password}
                    onSubmit={submitPasswordChange}
                  />
                }
              />
              <Route path="/" element={<Home />} />
              <Route path="/watchlist" element={<WatchlistPortfolio />} />
              <Route path="/kindle" element={<KindleSignals />} />
              <Route path="/topics" element={<Navigate to="/kindle" replace />} />
              <Route path="/topics/:topicId" element={<TopicDetail />} />
              <Route path="/tiktok" element={<TikTokDiscovery />} />
              <Route path="/instagram" element={<InstagramDiscovery />} />
              <Route path="/time-machine" element={<TimeMachine />} />
              <Route path="/backtests" element={<Backtests />} />
              <Route
                path="/operations"
                element={authUser.is_admin ? <Operations authUser={authUser} /> : <Navigate to="/" replace />}
              />
              <Route path="/source-health" element={<SourceHealth />} />
              <Route path="/source-config" element={<SourceConfig />} />
              <Route path="/settings" element={<Settings authUser={authUser} />} />
              <Route path="/digest" element={<DigestSettings />} />
              <Route path="/kindle/categories" element={<KindleDiscovery />} />
              <Route path="/book/:asin" element={<BookDetail />} />
              <Route path="/about-the-data" element={<AboutTheData />} />
              <Route path="*" element={
                <section className="page">
                  <h1>Page not found</h1>
                  <p className="muted">The page you are looking for does not exist.</p>
                  <Link to="/" className="button">Back to Inbox</Link>
                </section>
              } />
            </Routes>
          </Suspense>
        </ErrorBoundary>
      </main>
    </div>
  );
}
