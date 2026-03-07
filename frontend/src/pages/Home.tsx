import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getJson } from "../lib/api";

type WatchlistTopic = {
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
};

type DashboardData = {
  topics: WatchlistTopic[];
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
      <div style={{ width: 60, height: 6, borderRadius: 3, background: "rgba(0,0,0,0.06)" }}>
        <div style={{ width: `${width}%`, height: "100%", borderRadius: 3, background: color, transition: "width 0.3s" }} />
      </div>
      <span style={{ fontSize: "0.8rem", fontWeight: 600 }}>{score.toFixed(0)}</span>
    </div>
  );
}

export default function Home() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getJson<DashboardData>("/api/dashboard/summary")
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <div className="page">
        <header className="page-header">
          <div>
            <h1>Dashboard</h1>
            <p className="subtitle">Loading your watchlist...</p>
          </div>
        </header>
        <div className="grid grid-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="metric-card" style={{ height: 80, background: "rgba(0,0,0,0.03)", animation: "pulse 1.5s infinite" }} />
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
          <h2 className="section-title">What's New This Week</h2>
          <div className="alert-list" style={{ gap: "0.4rem" }}>
            {whatsNew.map((item, i) => (
              <div
                key={i}
                className="alert-card new_platform"
                style={{ padding: "0.6rem 1rem", borderLeftColor: sourceColor(item.source) }}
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
          <h3>No IPs on your watchlist yet</h3>
          <p className="muted" style={{ marginBottom: "1rem" }}>
            Start by running a Kindle scan or TikTok scan to discover trending books and IPs.
          </p>
          <div className="button-row" style={{ justifyContent: "center" }}>
            <Link to="/kindle" className="button" style={{ textDecoration: "none" }}>Kindle Discovery</Link>
            <Link to="/tiktok" className="button ghost" style={{ textDecoration: "none" }}>TikTok Discovery</Link>
          </div>
        </div>
      ) : (
        <section>
          <h2 className="section-title">Watchlist</h2>
          <div className="card" style={{ padding: 0, overflow: "hidden" }}>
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
                    onMouseEnter={(e) => (e.currentTarget.style.background = "rgba(43,154,139,0.04)")}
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

function sourceColor(source: string): string {
  const colors: Record<string, string> = {
    kindle: "#FF9900",
    tiktok: "#010101",
    instagram: "#e1306c",
    google_trends: "#4285F4",
    reddit: "#FF4500",
    youtube: "#FF0000",
    wikipedia: "#636466",
  };
  return colors[source] || "#2b9a8b";
}
