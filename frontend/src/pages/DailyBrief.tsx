import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import type {
  DailyBriefAlert,
  DailyBriefMetrics,
  Topic,
} from "../lib/types";
import LineChart from "../components/LineChart";

const METRICS = [
  { source: "wikipedia", metric: "page_views", label: "Wiki views/day" },
  { source: "reddit", metric: "posts_per_day_avg", label: "Reddit posts/day" },
  { source: "google_trends", metric: "interest_over_time", label: "Google interest" },
  { source: "ao3", metric: "new_works", label: "AO3 works/mo" },
  { source: "goodreads", metric: "new_reviews_sampled", label: "GR reviews/mo" },
  { source: "tumblr", metric: "posts_per_day", label: "Tumblr posts/day" },
];

function formatMetric(val: number | null | undefined) {
  if (val === null || val === undefined) return "-";
  if (val >= 10000) return val.toLocaleString(undefined, { maximumFractionDigits: 0 });
  if (val >= 100) return val.toLocaleString(undefined, { maximumFractionDigits: 0 });
  if (val >= 1) return val.toFixed(1);
  return val.toFixed(2);
}

export default function DailyBrief() {
  const navigate = useNavigate();
  const [watchlistSupported, setWatchlistSupported] = useState(true);
  const [view, setView] = useState<"watchlist" | "all">("watchlist");
  const [kindleOnly, setKindleOnly] = useState(true);
  const [changeDays, setChangeDays] = useState(7);
  const [showSparklines, setShowSparklines] = useState(false);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [allTopics, setAllTopics] = useState<Topic[]>([]);
  const [watchlistIds, setWatchlistIds] = useState<number[]>([]);
  const [metrics, setMetrics] = useState<DailyBriefMetrics | null>(null);
  const [alerts, setAlerts] = useState<DailyBriefAlert[]>([]);
  const [alertedTopics, setAlertedTopics] = useState<number[]>([]);
  const [inbox, setInbox] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    getJson<{ supported: boolean }>("/api/watchlist/status")
      .then((resp) => {
        setWatchlistSupported(resp.supported);
        if (!resp.supported) {
          setView("all");
        }
      })
      .catch(() => setWatchlistSupported(true));
  }, []);

  const loadTopics = useCallback(async () => {
    try {
      setError(null);
      const watchlistResp = await getJson<{ items: Topic[] }>(
        `/api/watchlist/topics?kindle_only=${kindleOnly}`
      );
      const activeResp = await getJson<{ items: Topic[] }>(
          `/api/topics/active-list?kindle_only=${kindleOnly}`
        );
      const watchlistAllResp = await getJson<{ items: Topic[] }>(
        `/api/watchlist/topics?kindle_only=false`
      );
      const activeAllResp = await getJson<{ items: Topic[] }>(
        `/api/topics/active-list?kindle_only=false`
      );

      setAllTopics(activeAllResp.items);
      setWatchlistIds(watchlistAllResp.items.map((t) => t.id));
      setTopics(view === "watchlist" ? watchlistResp.items : activeResp.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load topics");
    }
  }, [kindleOnly, view]);

  useEffect(() => {
    loadTopics();
  }, [loadTopics, refreshKey]);

  useEffect(() => {
    if (!topics.length) {
      setMetrics(null);
      return;
    }
    const ids = topics.map((t) => t.id).join(",");
    getJson<DailyBriefMetrics>(`/api/daily-brief/metrics?topic_ids=${ids}&days=${changeDays}`)
      .then((resp) => {
        setMetrics(resp);
        setAlerts(resp.alerts);
        setAlertedTopics(resp.alerted_topics);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load metrics"));
  }, [topics, changeDays]);

  useEffect(() => {
    getJson("/api/daily-brief/inbox")
      .then((resp) => setInbox(resp))
      .catch(() => null);
  }, [refreshKey]);

  const handleBootstrap = async () => {
    await postJson("/api/watchlist/bootstrap");
    setRefreshKey((k) => k + 1);
  };

  const markSeen = async (ids: number[]) => {
    await postJson("/api/watchlist/mark-seen", { topic_ids: ids });
    setRefreshKey((k) => k + 1);
  };

  const removeFromWatchlist = async (ids: number[]) => {
    await postJson("/api/watchlist/remove", { topic_ids: ids });
    setRefreshKey((k) => k + 1);
  };

  const addToWatchlist = async (ids: number[]) => {
    await postJson("/api/watchlist/add", { topic_ids: ids });
    setRefreshKey((k) => k + 1);
  };

  const clearWatchlist = async () => {
    await postJson("/api/watchlist/clear", {});
    setRefreshKey((k) => k + 1);
  };

  const latestMetricMap = useMemo(() => {
    const map = new Map<string, any>();
    metrics?.latest_metrics.forEach((row) => {
      map.set(`${row.topic_id}-${row.source}-${row.metric_name}`, row);
    });
    return map;
  }, [metrics]);

  const priorMetricMap = useMemo(() => {
    const map = new Map<string, any>();
    metrics?.prior_metrics.forEach((row) => {
      map.set(`${row.topic_id}-${row.source}-${row.metric_name}`, row);
    });
    return map;
  }, [metrics]);

  const latestSnapshotDates = metrics?.latest_snapshot_dates ?? {};
  const latestScores = metrics?.latest_scores ?? {};
  const kindleNow = metrics?.kindle_bsr_now ?? {};
  const kindlePrior = metrics?.kindle_bsr_prior ?? {};

  const topicsSorted = useMemo(() => {
    const clone = [...topics];
    clone.sort((a, b) => {
      const aLatest = latestSnapshotDates[a.id];
      const bLatest = latestSnapshotDates[b.id];
      const aSeen = (a as any).last_seen_snapshot_date;
      const bSeen = (b as any).last_seen_snapshot_date;
      const aNew = aLatest && (!aSeen || aLatest > aSeen) ? 1 : 0;
      const bNew = bLatest && (!bSeen || bLatest > bSeen) ? 1 : 0;
      const aScore = latestScores[a.id]?.score_change ?? 0;
      const bScore = latestScores[b.id]?.score_change ?? 0;
      const aBsrNow = kindleNow[a.id];
      const aBsrPrev = kindlePrior[a.id];
      const bBsrNow = kindleNow[b.id];
      const bBsrPrev = kindlePrior[b.id];
      const aBsrImprove = aBsrNow && aBsrPrev ? aBsrPrev - aBsrNow : 0;
      const bBsrImprove = bBsrNow && bBsrPrev ? bBsrPrev - bBsrNow : 0;
      return bNew - aNew || bScore - aScore || bBsrImprove - aBsrImprove;
    });
    return clone;
  }, [topics, latestSnapshotDates, latestScores, kindleNow, kindlePrior]);

  const [tab, setTab] = useState<"inbox" | "watchlist" | "manage">("watchlist");

  const addOptions = allTopics.filter((t) => !watchlistIds.includes(t.id));
  const removeOptions = allTopics.filter((t) => watchlistIds.includes(t.id));

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Daily Brief</p>
          <h1>Watchlist + inbox + what changed</h1>
          <p className="subtitle">Monitor new signals and take action fast.</p>
        </div>
      </header>

      {!watchlistSupported && (
        <div className="callout warning">
          <strong>Watchlist not enabled.</strong>
          <span>Run the migration that adds the topic_watchlist table.</span>
        </div>
      )}

      {error && (
        <div className="callout error">
          <strong>Backend unavailable.</strong>
          <span>{error}</span>
        </div>
      )}

      <div className="card">
        <div className="filters">
          <label>
            View
            <select value={view} onChange={(e) => setView(e.target.value as any)}>
              <option value="watchlist">My Watchlist</option>
              <option value="all">All Active</option>
            </select>
          </label>
          <label>
            Compare
            <select value={changeDays} onChange={(e) => setChangeDays(Number(e.target.value))}>
              <option value={7}>7d</option>
              <option value={14}>14d</option>
            </select>
          </label>
          <label className="toggle">
            <input
              type="checkbox"
              checked={kindleOnly}
              onChange={(e) => setKindleOnly(e.target.checked)}
            />
            Kindle-only
          </label>
          <label className="toggle">
            <input
              type="checkbox"
              checked={showSparklines}
              onChange={(e) => setShowSparklines(e.target.checked)}
            />
            Show sparklines
          </label>
        </div>
      </div>

      <div className="tabs">
        {(
          [
            { id: "inbox", label: "Inbox" },
            { id: "watchlist", label: "Watchlist" },
            { id: "manage", label: "Manage" },
          ] as const
        ).map((item) => (
          <button
            key={item.id}
            className={`tab${tab === item.id ? " is-active" : ""}`}
            onClick={() => setTab(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>

      {tab === "watchlist" && (
        <div className="card">
          {alerts.length > 0 && (
            <div className="alerts">
              <h3>Alerts ({alerts.length})</h3>
              {alerts.map((alert) => (
                <div key={`${alert.type}-${alert.topic_id}`} className={`alert-card ${alert.type}`}>
                  <strong>{alert.headline}</strong>
                  <span>{alert.detail}</span>
                </div>
              ))}
            </div>
          )}

          <div className="row-between">
            <h3>Top movers</h3>
            <div className="button-row">
              {view === "watchlist" && watchlistSupported && (
                <button className="button ghost" onClick={() => markSeen(topics.map((t) => t.id))}>
                  Mark all seen
                </button>
              )}
              {view === "watchlist" && watchlistSupported && (
                <button className="button ghost" onClick={() => removeFromWatchlist(topics.map((t) => t.id))}>
                  Remove all
                </button>
              )}
            </div>
          </div>

          {!topics.length && view === "watchlist" && watchlistSupported && (
            <div className="empty">
              <p>No watchlist topics yet.</p>
              <button className="button" onClick={handleBootstrap}>
                Add all active Kindle topics
              </button>
            </div>
          )}

          {topicsSorted.slice(0, 20).map((topic) => {
            const latestScore = latestScores[topic.id];
            const latestDate = latestSnapshotDates[topic.id];
            const lastSeen = (topic as any).last_seen_snapshot_date;
            const newSinceSeen = latestDate && (!lastSeen || latestDate > lastSeen);
            const kindleNowVal = kindleNow[topic.id];
            const kindlePriorVal = kindlePrior[topic.id];

            const bullets = METRICS.map((m) => {
              const curr = latestMetricMap.get(`${topic.id}-${m.source}-${m.metric}`);
              const prev = priorMetricMap.get(`${topic.id}-${m.source}-${m.metric}`);
              const currVal = curr?.metric_value ?? null;
              const prevVal = prev?.metric_value ?? null;
              if (currVal === null || currVal === undefined) return null;
              if (prevVal === null || prevVal === undefined || prevVal === 0) {
                return `${m.label}: ${formatMetric(currVal)} (new)`;
              }
              const ratio = Number(currVal) / Number(prevVal);
              if (ratio >= 1.2) {
                return `${m.label}: ${formatMetric(currVal)} (was ${formatMetric(prevVal)}, ${ratio.toFixed(1)}x)`;
              }
              return null;
            }).filter(Boolean) as string[];

            return (
              <div key={topic.id} className="topic-card">
                <div className="row-between">
                  <div>
                    <h4>
                      {topic.display_name}
                      {newSinceSeen && <span className="chip new">new</span>}
                    </h4>
                    <p className="muted">Latest data: {latestDate ?? "—"}</p>
                  </div>
                  <div className="button-row">
                    <button className="button ghost" onClick={() => navigate(`/topics/${topic.id}`)}>
                      Open
                    </button>
                    <button
                      className="button ghost"
                      disabled={!newSinceSeen}
                      onClick={() => markSeen([topic.id])}
                    >
                      Mark seen
                    </button>
                  </div>
                </div>

                <div className="grid grid-4">
                  <div className="metric-card">
                    <span>Score</span>
                    <strong>{latestScore?.composite_score?.toFixed(2) ?? "-"}</strong>
                  </div>
                  <div className="metric-card">
                    <span>Rank</span>
                    <strong>{latestScore?.composite_rank ? `#${latestScore.composite_rank}` : "-"}</strong>
                  </div>
                  <div className="metric-card">
                    <span>{changeDays}d Δ</span>
                    <strong>
                      {latestScore?.score_change
                        ? `${latestScore.score_change >= 0 ? "+" : ""}${latestScore.score_change.toFixed(2)}`
                        : "-"}
                    </strong>
                  </div>
                  <div className="metric-card">
                    <span>Platforms</span>
                    <strong>{latestScore?.platform_count ?? "-"}</strong>
                  </div>
                </div>

                <div className="grid grid-2">
                  <div className="metric-card">
                    <span>Best Kindle BSR</span>
                    <strong>{kindleNowVal ? `#${Math.round(kindleNowVal).toLocaleString()}` : "-"}</strong>
                  </div>
                  <div className="metric-card">
                    <span>7d BSR Δ</span>
                    <strong>
                      {kindleNowVal && kindlePriorVal
                        ? `${Math.round(kindlePriorVal - kindleNowVal).toLocaleString()}`
                        : "-"}
                    </strong>
                  </div>
                </div>

                <div className="bullets">
                  <strong>What changed ({changeDays}d)</strong>
                  {bullets.length ? (
                    <ul>
                      {bullets.slice(0, 4).map((b) => (
                        <li key={b}>{b}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="muted">No major spikes detected.</p>
                  )}
                </div>

                {showSparklines && alertedTopics.includes(topic.id) && (
                  <details>
                    <summary>Sparklines</summary>
                    <div className="grid grid-3">
                      {METRICS.map((metric) => (
                        <Sparkline
                          key={`${topic.id}-${metric.source}-${metric.metric}`}
                          topicId={topic.id}
                          source={metric.source}
                          metric={metric.metric}
                          label={metric.label}
                        />
                      ))}
                    </div>
                  </details>
                )}
              </div>
            );
          })}
        </div>
      )}

      {tab === "inbox" && (
        <div className="card">
          <h3>Inbox</h3>
          <p className="muted">Things that need a decision (triage).</p>

          {inbox?.kindle?.length ? (
            <div className="table">
              {inbox.kindle.map((alert: any) => (
                <div key={alert.id} className="table-row">
                  <span>
                    <strong>{alert.title}</strong>
                    {alert.author ? ` — ${alert.author}` : ""}
                    <div className="muted">
                      {alert.status} · {alert.category_name} · detected {alert.detected_date}
                    </div>
                  </span>
                  <span>
                    {alert.bsr_current ? `#${Math.round(alert.bsr_current).toLocaleString()}` : "—"}
                  </span>
                  <span>
                    {alert.topic_id ? (
                      <button className="button ghost" onClick={() => navigate(`/topics/${alert.topic_id}`)}>
                        Open
                      </button>
                    ) : (
                      <button className="button ghost" onClick={() => navigate(`/kindle?status=${alert.status}`)}>
                        Triage
                      </button>
                    )}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <div className="empty">No Kindle alerts in new / investigating.</div>
          )}

          {(inbox?.google_trends?.length || inbox?.youtube?.length) && (
            <div className="mt-2">
              <h4>Other discoveries (untracked)</h4>
              {inbox.google_trends?.length ? (
                <div>
                  <strong>Google Trends</strong>
                  <ul>
                    {inbox.google_trends.map((item: any, idx: number) => (
                      <li key={`gt-${idx}`}>
                        {item.topic_title} ({item.query_category}) — {item.discovery_date}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {inbox.youtube?.length ? (
                <div>
                  <strong>YouTube</strong>
                  <ul>
                    {inbox.youtube.map((item: any, idx: number) => (
                      <li key={`yt-${idx}`}>
                        {item.topic_title} ({item.query_category}) — {item.discovery_date}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          )}
        </div>
      )}

      {tab === "manage" && (
        <div className="card">
          <h3>Manage watchlist</h3>
          {!watchlistSupported && <p className="muted">Watchlist table not found.</p>}

          <div className="grid grid-2">
            <div>
              <WatchlistSelector options={addOptions} onSubmit={addToWatchlist} label="Add to watchlist" />
            </div>
            <div>
              <WatchlistSelector options={removeOptions} onSubmit={removeFromWatchlist} label="Remove from watchlist" />
            </div>
          </div>

          <div className="danger-zone">
            <strong>Danger zone</strong>
            <p className="muted">Type CLEAR to remove all topics from your watchlist.</p>
            <DangerClear onConfirm={clearWatchlist} />
          </div>
        </div>
      )}
    </section>
  );
}

function WatchlistSelector({ options, onSubmit, label }: { options: Topic[]; onSubmit: (ids: number[]) => void; label: string }) {
  const [selected, setSelected] = useState<number[]>([]);
  return (
    <div className="selector">
      <select
        multiple
        value={selected.map(String)}
        onChange={(e) => {
          const values = Array.from(e.target.selectedOptions).map((opt) => Number(opt.value));
          setSelected(values);
        }}
      >
        {options.map((t) => (
          <option key={t.id} value={t.id}>
            {t.display_name}
          </option>
        ))}
      </select>
      <button className="button" disabled={!selected.length} onClick={() => onSubmit(selected)}>
        {label}
      </button>
    </div>
  );
}

function DangerClear({ onConfirm }: { onConfirm: () => void }) {
  const [confirm, setConfirm] = useState("");
  return (
    <div className="danger">
      <input
        value={confirm}
        onChange={(e) => setConfirm(e.target.value)}
        placeholder="Type CLEAR"
      />
      <button className="button ghost" disabled={confirm.trim().toUpperCase() !== "CLEAR"} onClick={onConfirm}>
        Remove all
      </button>
    </div>
  );
}

function Sparkline({ topicId, source, metric, label }: { topicId: number; source: string; metric: string; label: string }) {
  const [data, setData] = useState<Array<{ snapshot_date: string; metric_value: number | null }>>([]);

  useEffect(() => {
    let active = true;
    postJson<{ items: Array<{ snapshot_date: string; metric_value: number | null }> }>("/api/metrics/sparkline", {
      topic_id: topicId,
      source,
      metric_name: metric,
      days: 90,
    }).then((resp) => {
      if (active) setData(resp.items);
    });
    return () => {
      active = false;
    };
  }, [topicId, source, metric]);

  if (!data.length) {
    return (
      <div className="card inner">
        <strong>{label}</strong>
        <p className="muted">No data</p>
      </div>
    );
  }

  const labels = data.map((d) => d.snapshot_date);
  const series = [
    {
      label,
      data: data.map((d) => (d.metric_value === null ? null : Number(d.metric_value))),
      borderColor: "#2b9a8b",
    },
  ];

  return (
    <div className="card inner">
      <strong>{label}</strong>
      <LineChart labels={labels} series={series} height={160} />
    </div>
  );
}
