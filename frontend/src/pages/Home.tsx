import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { getJson, postJson } from "../lib/api";

type TrackedTopic = {
  id: number;
  display_name: string;
  category: string | null;
  subcategory: string | null;
  composite_score: number | null;
  platform_count: number;
  active_sources: number;
  score_change_pct: number | null;
  momentum: string;
  best_bsr: number | null;
  bsr_label: string;
  last_updated: string | null;
};

type WhatsNewItem = {
  topic_id: number | null;
  display_name: string;
  headline: string;
  source: string;
  signal_level?: string;
};

type DashboardData = {
  topics: TrackedTopic[];
  whats_new: WhatsNewItem[];
  new_alert_count: number;
  summary_line: string;
};

function momentumColor(momentum: string): string {
  if (momentum.startsWith("Surging")) return "#c0392b";
  if (momentum.startsWith("Accelerating")) return "#e67e22";
  if (momentum.startsWith("Heating")) return "#f39c12";
  if (momentum.startsWith("Growing")) return "#27ae60";
  if (momentum === "Steady") return "#7f8c8d";
  if (momentum.startsWith("Cooling")) return "#3498db";
  if (momentum.startsWith("Declining")) return "#95a5a6";
  return "var(--ink-muted)";
}

function scoreBar(score: number | null): React.ReactNode {
  if (score === null) return <span className="muted">--</span>;
  const width = Math.min(100, Math.max(0, score));
  let color = "#95a5a6";
  if (score >= 70) color = "#c0392b";
  else if (score >= 50) color = "#e67e22";
  else if (score >= 25) color = "#f39c12";
  else if (score >= 10) color = "#27ae60";
  return (
    <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
      <div style={{ width: 60, height: 6, borderRadius: 3, background: "var(--border)" }}>
        <div style={{ width: `${width}%`, height: "100%", borderRadius: 3, background: color, transition: "width 0.3s" }} />
      </div>
      <span style={{ fontSize: "0.8rem", fontWeight: 600 }}>{score.toFixed(0)}</span>
    </div>
  );
}

export default function Home() {
  const navigate = useNavigate();
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [archived, setArchived] = useState<{ id: number; display_name: string; category: string | null }[]>([]);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    getJson<DashboardData>("/api/dashboard/summary")
      .then((d) => { setData(d); setError(null); })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [refreshKey]);

  useEffect(() => {
    getJson<{ items: typeof archived }>("/api/watchlist/archived")
      .then((resp) => setArchived(resp.items))
      .catch(() => setArchived([]));
  }, [refreshKey]);

  const [rewatching, setRewatching] = useState<number | null>(null);

  const handleRewatch = useCallback(async (topicId: number) => {
    if (rewatching !== null) return;
    setRewatching(topicId);
    try {
      await postJson(`/api/topics/${topicId}/watchlist`, { active: true });
      setRefreshKey((k) => k + 1);
    } catch {
      setError("Failed to re-watch topic. Try again.");
    } finally {
      setRewatching(null);
    }
  }, [rewatching]);

  if (loading) {
    return (
      <div className="page">
        <header className="page-header">
          <div>
            <h1>Dashboard</h1>
            <p className="subtitle">Loading dashboard...</p>
          </div>
        </header>
        <div className="grid grid-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="metric-card" style={{ height: 80, background: "var(--border)", animation: "pulse 1.5s infinite" }} />
          ))}
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="page">
        <header className="page-header">
          <div>
            <h1>Dashboard</h1>
          </div>
        </header>
        <div className="callout error">
          <strong>Could not load dashboard.</strong>
          <span>{error}</span>
        </div>
      </div>
    );
  }

  const topics = data?.topics ?? [];
  const whatsNew = data?.whats_new ?? [];

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Dashboard</h1>
          <p className="subtitle">{data?.summary_line}</p>
        </div>
        <div className="button-row">
          <Link to="/kindle" className="button ghost" style={{ textDecoration: "none" }}>
            Discovery
          </Link>
          <Link to="/operations" className="button ghost" style={{ textDecoration: "none" }}>
            Operations
          </Link>
        </div>
      </header>

      {whatsNew.length > 0 && (
        <section>
          <h2 className="section-title">This Week's Signals</h2>
          <div className="alert-list" style={{ gap: "0.4rem" }}>
            {whatsNew.map((item, i) => (
              <div
                key={i}
                className={`alert-card ${signalClass(item.signal_level)}`}
                style={{ padding: "0.6rem 1rem" }}
              >
                <span style={{ fontSize: "0.9rem" }}>
                  {item.topic_id ? (
                    <Link to={`/topics/${item.topic_id}`} style={{ color: "inherit", textDecoration: "none", fontWeight: 600 }}>
                      {item.headline}
                    </Link>
                  ) : (
                    item.headline
                  )}
                </span>
              </div>
            ))}
          </div>
        </section>
      )}

      {topics.length === 0 ? (
        <div className="card" style={{ textAlign: "center", padding: "3rem" }}>
          <h3>No IPs tracked yet</h3>
          <p className="muted" style={{ marginBottom: "1rem" }}>
            Start by running a Kindle scan or TikTok scan to discover trending books and IPs, then track them.
          </p>
          <div className="button-row" style={{ justifyContent: "center" }}>
            <Link to="/kindle" className="button" style={{ textDecoration: "none" }}>Kindle Discovery</Link>
            <Link to="/tiktok" className="button ghost" style={{ textDecoration: "none" }}>TikTok Discovery</Link>
          </div>
        </div>
      ) : (
        <section>
          <h2 className="section-title">Tracked IPs</h2>
          <div className="card table-scroll" style={{ padding: 0 }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.9rem" }}>
              <thead>
                <tr style={{ borderBottom: "2px solid var(--border)", fontSize: "0.7rem", textTransform: "uppercase", letterSpacing: "0.1em", color: "var(--ink-muted)" }}>
                  <th style={{ textAlign: "left", padding: "0.8rem 1rem" }}>IP</th>
                  <th style={{ textAlign: "left", padding: "0.8rem 0.5rem" }}>Category</th>
                  <th style={{ textAlign: "center", padding: "0.8rem 0.5rem" }}>Score</th>
                  <th style={{ textAlign: "center", padding: "0.8rem 0.5rem" }}>Momentum</th>
                  <th style={{ textAlign: "center", padding: "0.8rem 0.5rem" }}>Kindle BSR</th>
                  <th style={{ textAlign: "center", padding: "0.8rem 0.5rem" }}>Sources</th>
                  <th style={{ textAlign: "right", padding: "0.8rem 1rem" }}>Updated</th>
                </tr>
              </thead>
              <tbody>
                {topics.map((t) => (
                  <tr
                    key={t.id}
                    style={{ borderBottom: "1px solid var(--border)", transition: "background 0.15s" }}
                    onMouseEnter={(e) => (e.currentTarget.style.background = "var(--accent-soft)")}
                    onMouseLeave={(e) => (e.currentTarget.style.background = "")}
                  >
                    <td style={{ padding: "0.7rem 1rem" }}>
                      <Link
                        to={`/topics/${t.id}`}
                        style={{ color: "var(--accent)", textDecoration: "none", fontWeight: 600 }}
                      >
                        {t.display_name}
                      </Link>
                    </td>
                    <td style={{ padding: "0.7rem 0.5rem" }}>
                      <span className="chip muted" style={{ fontSize: "0.7rem" }}>
                        {t.category || t.subcategory || "--"}
                      </span>
                    </td>
                    <td style={{ padding: "0.7rem 0.5rem", textAlign: "center" }}>
                      {scoreBar(t.composite_score)}
                    </td>
                    <td style={{ padding: "0.7rem 0.5rem", textAlign: "center" }}>
                      <span style={{
                        fontSize: "0.8rem",
                        fontWeight: 600,
                        color: momentumColor(t.momentum),
                      }}>
                        {t.momentum}
                      </span>
                    </td>
                    <td style={{ padding: "0.7rem 0.5rem", textAlign: "center", fontSize: "0.8rem" }}>
                      {t.best_bsr ? (
                        <span title={t.bsr_label}>#{Math.round(t.best_bsr).toLocaleString()}</span>
                      ) : (
                        <span className="muted">--</span>
                      )}
                    </td>
                    <td style={{ padding: "0.7rem 0.5rem", textAlign: "center" }}>
                      <span style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "0.3rem",
                        fontSize: "0.8rem",
                      }}>
                        {t.active_sources > 0 ? (
                          <>
                            <span style={{
                              display: "inline-block",
                              width: 6, height: 6,
                              borderRadius: "50%",
                              background: t.active_sources >= 5 ? "#27ae60" : t.active_sources >= 3 ? "#f39c12" : "#95a5a6",
                            }} />
                            {t.active_sources}
                          </>
                        ) : (
                          <span className="muted">0</span>
                        )}
                      </span>
                    </td>
                    <td style={{ padding: "0.7rem 1rem", textAlign: "right", fontSize: "0.8rem", color: "var(--ink-muted)" }}>
                      {t.last_updated || "--"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {archived.length > 0 && (
        <section style={{ marginTop: "1rem" }}>
          <h2 className="section-title">Archived IPs</h2>
          <div className="card">
            <p className="muted" style={{ marginBottom: "0.75rem" }}>
              Previously tracked IPs. Re-watch to resume monitoring.
            </p>
            <div className="list">
              {archived.map((topic) => (
                <div key={topic.id} className="list-item" style={{ cursor: "default" }}>
                  <div>
                    <div className="list-title">{topic.display_name}</div>
                    <div className="list-subtitle">{topic.category ?? "Uncategorized"}</div>
                  </div>
                  <div className="button-row">
                    <button
                      className="button ghost"
                      onClick={() => navigate(`/topics/${topic.id}`)}
                    >
                      View
                    </button>
                    <button
                      className="button"
                      onClick={() => handleRewatch(topic.id)}
                      disabled={rewatching !== null}
                    >
                      {rewatching === topic.id ? "Re-watching..." : "Re-watch"}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
      )}

      <section style={{ marginTop: "1rem" }}>
        <div className="grid grid-3">
          <Link to="/kindle" className="card-link">
            <div className="card accent">
              <h3 className="home-card-title">Kindle</h3>
              <p className="home-card-desc">Amazon bestseller movements and new releases</p>
            </div>
          </Link>
          <Link to="/tiktok" className="card-link">
            <div className="card accent">
              <h3 className="home-card-title">TikTok</h3>
              <p className="home-card-desc">Trending topics and viral content signals</p>
            </div>
          </Link>
          <Link to="/instagram" className="card-link">
            <div className="card accent">
              <h3 className="home-card-title">Instagram</h3>
              <p className="home-card-desc">Emerging creators and hashtag momentum</p>
            </div>
          </Link>
        </div>
      </section>
    </div>
  );
}

function signalClass(level?: string): string {
  if (level === "Breakout signal") return "";
  if (level === "Early but rising") return "breakout";
  return "new_platform";
}

