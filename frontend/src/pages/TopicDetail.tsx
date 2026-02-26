import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import type { MetricPoint, ScorePoint, Topic, TopicDetail } from "../lib/types";
import LineChart from "../components/LineChart";
import JobConsole from "../components/JobConsole";

const ALL_SOURCES = [
  "google_trends",
  "reddit",
  "wikipedia",
  "ao3",
  "goodreads",
  "tumblr",
  "youtube",
  "keepa",
];

export default function TopicDetailPage() {
  const { topicId } = useParams();
  const navigate = useNavigate();
  const [topics, setTopics] = useState<Topic[]>([]);
  const [selected, setSelected] = useState<TopicDetail | null>(null);
  const [metrics, setMetrics] = useState<MetricPoint[]>([]);
  const [scores, setScores] = useState<ScorePoint[]>([]);
  const [latestSignals, setLatestSignals] = useState<MetricPoint[]>([]);
  const [redditCommunities, setRedditCommunities] = useState<any[]>([]);
  const [redditHistory, setRedditHistory] = useState<any[]>([]);
  const [kindleCategories, setKindleCategories] = useState<any[]>([]);
  const [fandomProfile, setFandomProfile] = useState<any>(null);
  const [adaptations, setAdaptations] = useState<any[]>([]);
  const [watchlist, setWatchlist] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [rangeDays, setRangeDays] = useState(90);
  const [dataRange, setDataRange] = useState<{ min_date: string; max_date: string } | null>(null);

  useEffect(() => {
    getJson<{ items: Topic[] }>("/api/topics")
      .then((resp) => setTopics(resp.items))
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load topics"));
  }, []);

  useEffect(() => {
    if (!topicId) {
      setSelected(null);
      return;
    }
    const load = async () => {
      try {
        const [detail, metricsResp, scoresResp, latestResp, watchResp, rangeResp] = await Promise.all([
          getJson<TopicDetail>(`/api/topics/${topicId}`),
          getJson<{ items: MetricPoint[] }>(`/api/topics/${topicId}/metrics?days=${rangeDays}`),
          getJson<{ items: ScorePoint[] }>(`/api/topics/${topicId}/scores?days=${rangeDays}`),
          getJson<{ items: MetricPoint[] }>(`/api/topics/${topicId}/latest-signals`),
          getJson<{ is_active: boolean }>(`/api/topics/${topicId}/watchlist`),
          getJson<{ min_date: string; max_date: string }>(`/api/topics/${topicId}/data-range`),
        ]);
        setSelected(detail);
        setMetrics(metricsResp.items);
        setScores(scoresResp.items);
        setLatestSignals(latestResp.items);
        setWatchlist(watchResp.is_active);
        setDataRange(rangeResp);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load topic");
      }
    };
    load();
  }, [topicId, rangeDays, jobId]);

  useEffect(() => {
    if (!topicId) return;
    getJson<{ items: any[] }>(`/api/topics/${topicId}/reddit/communities`).then((resp) => setRedditCommunities(resp.items));
    getJson<{ items: any[] }>(`/api/topics/${topicId}/reddit/history?days=${rangeDays}`).then((resp) => setRedditHistory(resp.items));
    getJson<{ items: any[] }>(`/api/topics/${topicId}/kindle/categories`).then((resp) => setKindleCategories(resp.items));
    getJson(`/api/topics/${topicId}/fandom-profile`).then((resp) => setFandomProfile(resp));
    getJson<{ items: any[] }>(`/api/topics/${topicId}/adaptations`).then((resp) => setAdaptations(resp.items));
  }, [topicId, rangeDays, jobId]);

  useEffect(() => {
    if (topicId) {
      postJson("/api/watchlist/mark-seen", { topic_ids: [Number(topicId)] }).catch(() => null);
    }
  }, [topicId]);

  const filtered = useMemo(() => {
    return topics;
  }, [topics]);

  const signalMap = useMemo(() => {
    const map = new Map<string, MetricPoint>();
    latestSignals.forEach((s) => map.set(`${s.source}-${s.metric_name}`, s));
    return map;
  }, [latestSignals]);

  const sourcesWithData = useMemo(() => {
    const set = new Set<string>();
    latestSignals.forEach((s) => {
      if (s.metric_value && Number(s.metric_value) > 0) set.add(s.source);
    });
    return set;
  }, [latestSignals]);

  const latestScore = scores.length ? scores[scores.length - 1] : null;
  const redditSignals = useMemo(() => metrics.filter((m) => m.source === "reddit"), [metrics]);
  const gtSignals = useMemo(() => metrics.filter((m) => m.source === "google_trends"), [metrics]);
  const kindleSignals = useMemo(() => metrics.filter((m) => m.source === "kindle"), [metrics]);

  const redditSeries = useMemo(() => {
    const map: Record<string, { labels: string[]; values: number[] }> = {};
    redditSignals.forEach((row) => {
      if (!map[row.metric_name]) map[row.metric_name] = { labels: [], values: [] };
      map[row.metric_name].labels.push(row.snapshot_date);
      map[row.metric_name].values.push(row.metric_value === null ? 0 : Number(row.metric_value));
    });
    return map;
  }, [redditSignals]);

  const gtSeries = useMemo(() => {
    const map: Record<string, { labels: string[]; values: number[] }> = {};
    gtSignals.forEach((row) => {
      if (!map[row.metric_name]) map[row.metric_name] = { labels: [], values: [] };
      map[row.metric_name].labels.push(row.snapshot_date);
      map[row.metric_name].values.push(row.metric_value === null ? 0 : Number(row.metric_value));
    });
    return map;
  }, [gtSignals]);

  const kindleSeries = useMemo(() => {
    const map: Record<string, { labels: string[]; values: number[] }> = {};
    kindleSignals.forEach((row) => {
      if (!map[row.metric_name]) map[row.metric_name] = { labels: [], values: [] };
      map[row.metric_name].labels.push(row.snapshot_date);
      map[row.metric_name].values.push(row.metric_value === null ? 0 : Number(row.metric_value));
    });
    return map;
  }, [kindleSignals]);

  const redditCommunitySeries = useMemo(() => {
    const grouped: Record<string, { labels: string[]; values: number[] }> = {};
    redditHistory.forEach((row) => {
      const key = row.subreddit;
      if (!grouped[key]) grouped[key] = { labels: [], values: [] };
      grouped[key].labels.push(row.snapshot_date);
      grouped[key].values.push(row.subscribers ?? 0);
    });
    return grouped;
  }, [redditHistory]);

  const handleWatchToggle = async () => {
    if (!topicId) return;
    await postJson(`/api/topics/${topicId}/watchlist`, { active: !watchlist });
    setWatchlist((v) => !v);
  };

  const handleSetup = async () => {
    if (!topicId) return;
    const resp = await postJson<{ job_id: string }>(`/api/topics/${topicId}/setup`);
    setJobId(resp.job_id);
  };

  const handleResolve = async () => {
    if (!topicId) return;
    const resp = await postJson<{ job_id: string }>(`/api/topics/${topicId}/resolve`);
    setJobId(resp.job_id);
  };

  const handleInvestigate = async () => {
    if (!topicId) return;
    const resp = await postJson<{ job_id: string }>(`/api/topics/${topicId}/investigate`);
    setJobId(resp.job_id);
  };

  const allTimeDays = useMemo(() => {
    if (!dataRange) return 365;
    const min = new Date(dataRange.min_date);
    const max = new Date(dataRange.max_date);
    const diff = Math.max(7, Math.ceil((max.getTime() - min.getTime()) / (1000 * 60 * 60 * 24)));
    return Math.min(diff, 3650);
  }, [dataRange]);

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Topic Detail</p>
          <h1>Follow a topic across every signal</h1>
          <p className="subtitle">Pull Wikipedia, Reddit, YouTube, Tumblr, Goodreads, and Kindle into one narrative.</p>
        </div>
      </header>

      {error && (
        <div className="callout error">
          <strong>Backend unavailable.</strong>
          <span>{error}</span>
        </div>
      )}

      <div className="grid grid-3">
        <div className="card">
          <div className="list">
            {filtered.map((topic) => (
              <button
                key={topic.id}
                className={`list-item${String(topic.id) === topicId ? " is-active" : ""}`}
                onClick={() => navigate(`/topics/${topic.id}`)}
              >
                <div>
                  <div className="list-title">{topic.display_name}</div>
                  <div className="list-subtitle">{topic.category ?? "Uncategorized"}</div>
                </div>
                <span className={topic.has_signals ? "chip" : "chip muted"}>
                  {topic.has_signals ? "Signals" : "Quiet"}
                </span>
              </button>
            ))}
            {!filtered.length && <div className="empty">No topics found.</div>}
          </div>
        </div>

        <div className="card span-2">
          {selected ? (
            <div className="detail">
              <div className="detail-header">
                <div>
                  <h3>{selected.display_name}</h3>
                  <p className="muted">{selected.description ?? "No description yet."}</p>
                  <div className="pill-row">
                    {selected.category && <span className="chip">{selected.category}</span>}
                    {selected.subcategory && <span className="chip">{selected.subcategory}</span>}
                    <span className="chip">{selected.status}</span>
                    <span className="chip muted">ID: {selected.id}</span>
                  </div>
                </div>
                <button className="button ghost" onClick={handleWatchToggle}>
                  {watchlist ? "Unwatch" : "Watch"}
                </button>
              </div>

              <div className="button-row">
                <button className="button" onClick={handleSetup}>
                  Set Up & Investigate
                </button>
                <button className="button ghost" onClick={handleResolve}>
                  Resolve Sources
                </button>
                <button className="button ghost" onClick={handleInvestigate}>
                  Investigate All Sources
                </button>
              </div>

              {jobId && <JobConsole jobId={jobId} />}

              {selected.source_config && (
                <details>
                  <summary>Source Config ({Object.keys(selected.source_config ?? {}).length} sources)</summary>
                  <pre>{JSON.stringify(selected.source_config, null, 2)}</pre>
                </details>
              )}

              <div className="grid grid-4">
                <div className="metric-card">
                  <span>Composite Score</span>
                  <strong>{latestScore?.composite_score?.toFixed(1) ?? "-"}</strong>
                </div>
                <div className="metric-card">
                  <span>Reddit Subscribers</span>
                  <strong>
                    {signalMap.get("reddit-subscriber_count")?.metric_value
                      ? Number(signalMap.get("reddit-subscriber_count")?.metric_value).toLocaleString()
                      : "-"}
                  </strong>
                </div>
                <div className="metric-card">
                  <span>Google Interest</span>
                  <strong>
                    {signalMap.get("google_trends-interest_over_time")?.metric_value
                      ? `${Math.round(Number(signalMap.get("google_trends-interest_over_time")?.metric_value))}/100`
                      : "-"}
                  </strong>
                </div>
                <div className="metric-card">
                  <span>Sources with Data</span>
                  <strong>{sourcesWithData.size}</strong>
                </div>
              </div>

              <div className="source-grid">
                {ALL_SOURCES.map((src) => {
                  const configured = selected.source_config && Object.prototype.hasOwnProperty.call(selected.source_config, src);
                  const hasData = sourcesWithData.has(src);
                  return (
                    <div key={src} className={`source-pill ${hasData ? "has-data" : configured ? "configured" : ""}`}>
                      <strong>{src.replace("_", " ")}</strong>
                      <span>{hasData ? "Data" : configured ? "Configured" : "Not set up"}</span>
                    </div>
                  );
                })}
              </div>

              {redditCommunities.length > 0 && (
                <div className="section">
                  <h4>Reddit Communities</h4>
                  <div className="grid grid-3">
                    {redditCommunities.map((c) => (
                      <div key={c.subreddit} className="card inner">
                        <strong>r/{c.subreddit}</strong>
                        <p className="muted">Subscribers: {c.subscribers?.toLocaleString?.() ?? "-"}</p>
                        <p className="muted">Posts (24h): {c.posts_24h ?? "-"}</p>
                        <p className="muted">Comments (24h): {c.comments_24h ?? "-"}</p>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {redditSeries.subscriber_count && redditSeries.subscriber_count.labels.length > 1 && (
                <div className="section">
                  <h4>Reddit Trends</h4>
                  <LineChart
                    labels={redditSeries.subscriber_count.labels}
                    series={[
                      {
                        label: "Subscribers",
                        data: redditSeries.subscriber_count.values,
                        borderColor: "#FF4500",
                      },
                    ]}
                    height={260}
                  />
                </div>
              )}

              {redditSeries.posts_per_day_avg && redditSeries.posts_per_day_avg.labels.length > 1 && (
                <div className="section">
                  <LineChart
                    labels={redditSeries.posts_per_day_avg.labels}
                    series={[
                      {
                        label: "Posts per day",
                        data: redditSeries.posts_per_day_avg.values,
                        borderColor: "#FF4500",
                      },
                    ]}
                    height={240}
                  />
                </div>
              )}

              {redditSeries.comments_per_post_avg && redditSeries.comments_per_post_avg.labels.length > 1 && (
                <div className="section">
                  <LineChart
                    labels={redditSeries.comments_per_post_avg.labels}
                    series={[
                      {
                        label: "Comments per post",
                        data: redditSeries.comments_per_post_avg.values,
                        borderColor: "#FF4500",
                      },
                    ]}
                    height={240}
                  />
                </div>
              )}

              {Object.keys(redditCommunitySeries).length > 0 && (
                <div className="section">
                  <h4>Per-Community Subscriber Growth</h4>
                  <LineChart
                    labels={Object.values(redditCommunitySeries)[0]?.labels ?? []}
                    series={Object.entries(redditCommunitySeries).map(([name, serie], idx) => ({
                      label: name,
                      data: serie.values,
                      borderColor: ["#3498db", "#e74c3c", "#2ecc71", "#f39c12", "#9b59b6"][idx % 5],
                    }))}
                    height={280}
                  />
                </div>
              )}

              {gtSeries.interest_over_time && gtSeries.interest_over_time.labels.length > 1 && (
                <div className="section">
                  <h4>Google Trends</h4>
                  <LineChart
                    labels={gtSeries.interest_over_time.labels}
                    series={[
                      {
                        label: "Search Interest",
                        data: gtSeries.interest_over_time.values,
                        borderColor: "#4285F4",
                      },
                    ]}
                    height={260}
                  />
                </div>
              )}

              {kindleSignals.length > 0 && (
                <div className="section">
                  <h4>Kindle</h4>
                  <div className="grid grid-3">
                    <div className="card inner">
                      <span>Top-10 Churn Rate</span>
                      <strong>
                        {signalMap.get("kindle-top10_churn_rate")?.metric_value
                          ? `${Math.round(Number(signalMap.get("kindle-top10_churn_rate")?.metric_value) * 100)}%`
                          : "-"}
                      </strong>
                    </div>
                    <div className="card inner">
                      <span>KU in Top 20</span>
                      <strong>
                        {signalMap.get("kindle-ku_percentage_top20")?.metric_value
                          ? `${Math.round(Number(signalMap.get("kindle-ku_percentage_top20")?.metric_value))}%`
                          : "-"}
                      </strong>
                    </div>
                    <div className="card inner">
                      <span>Rising Authors</span>
                      <strong>
                        {signalMap.get("kindle-rising_author_count")?.metric_value
                          ? Math.round(Number(signalMap.get("kindle-rising_author_count")?.metric_value))
                          : "-"}
                      </strong>
                    </div>
                  </div>
                </div>
              )}

              <div className="range">
                <label>
                  Time range
                  <select value={rangeDays} onChange={(e) => setRangeDays(Number(e.target.value))}>
                    <option value={90}>90 days</option>
                    <option value={180}>6 months</option>
                    <option value={365}>1 year</option>
                    <option value={allTimeDays}>All time</option>
                  </select>
                </label>
                {dataRange && (
                  <span className="muted">
                    Data available from {dataRange.min_date} to {dataRange.max_date}
                  </span>
                )}
              </div>

              {scores.length > 1 && (
                <div className="section">
                  <h4>Score Trends</h4>
                  <LineChart
                    labels={scores.map((s) => s.score_date)}
                    series={[
                      {
                        label: "Composite Score",
                        data: scores.map((s) => (s.composite_score === null ? null : Number(s.composite_score))),
                        borderColor: "#1e4e5c",
                      },
                    ]}
                    height={280}
                  />
                </div>
              )}

              {scores.length > 1 && (
                <div className="section">
                  <h4>Platform Velocity</h4>
                  <LineChart
                    labels={scores.map((s) => s.score_date)}
                    series={[
                      {
                        label: "Google Trends",
                        data: scores.map((s) => (s.google_trends_velocity ?? null)),
                        borderColor: "#4285F4",
                      },
                      {
                        label: "Reddit",
                        data: scores.map((s) => (s.reddit_velocity ?? null)),
                        borderColor: "#FF4500",
                      },
                      {
                        label: "Kindle",
                        data: scores.map((s) => (s.kindle_velocity ?? null)),
                        borderColor: "#FF9900",
                      },
                    ]}
                    height={280}
                  />
                </div>
              )}

              {fandomProfile?.profile_json && (
                <div className="section">
                  <h4>Fandom Profile</h4>
                  <div className="card inner">
                    {fandomProfile.profile_json.summary && <p>{fandomProfile.profile_json.summary}</p>}
                    {fandomProfile.profile_json.why_growing && (
                      <p>
                        <strong>Why Growing:</strong> {fandomProfile.profile_json.why_growing}
                      </p>
                    )}
                    {fandomProfile.profile_json.pitch_hook && (
                      <p>
                        <strong>Pitch Hook:</strong> {fandomProfile.profile_json.pitch_hook}
                      </p>
                    )}
                  </div>
                </div>
              )}

              {adaptations.length > 0 && (
                <div className="section">
                  <h4>Adaptation Tracker</h4>
                  <ul>
                    {adaptations.map((a, idx) => (
                      <li key={`${a.title}-${idx}`}>
                        <strong>{a.signal_type}</strong>: {a.title} ({a.network_or_platform}) — {a.source_name}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {kindleCategories.length > 0 && (
                <div className="section">
                  <h4>Kindle Categories</h4>
                  <p className="muted">
                    {kindleCategories.map((c) => c.category_name).join(", ")}
                  </p>
                </div>
              )}
            </div>
          ) : (
            <div className="empty">Select a topic to view details.</div>
          )}
        </div>
      </div>
    </section>
  );
}
