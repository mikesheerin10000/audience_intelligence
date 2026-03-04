import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { getJson } from "../lib/api";
import type {
  TimeMachineTopic,
  TimeMachineContext,
  TimeMachineBsr,
  TimeMachineSignals,
  MetricPoint,
} from "../lib/types";
import ChartBoundary from "../components/ChartBoundary";
import LineChart from "../components/LineChart";

const SIGNAL_SOURCES = [
  { id: "tiktok", label: "TikTok", color: "#010101", prefs: ["posts_per_day", "avg_views", "unique_creators"] },
  { id: "reddit", label: "Reddit", color: "#FF4500", prefs: ["posts_per_day_avg", "dedicated_posts_per_day", "subscriber_count", "comments_per_post_avg"] },
  { id: "google_trends", label: "Google Trends", color: "#4285F4", prefs: ["interest_over_time"] },
  { id: "wikipedia", label: "Wikipedia", color: "#636466", prefs: ["page_views", "author_page_views"] },
  { id: "ao3", label: "AO3", color: "#990000", prefs: ["new_works"] },
  { id: "goodreads", label: "Goodreads", color: "#553B08", prefs: ["new_reviews_sampled", "review_count"] },
  { id: "tumblr", label: "Tumblr", color: "#35465C", prefs: ["posts_per_day"] },
  { id: "youtube", label: "YouTube", color: "#FF0000", prefs: ["view_count", "views", "video_count"] },
  { id: "bluesky", label: "Bluesky", color: "#0085FF", prefs: ["posts_per_day", "engagement_avg"] },
  { id: "openlibrary", label: "Open Library", color: "#3E7E3E", prefs: ["want_to_read_count", "currently_reading_count", "ratings_count"] },
] as const;

type MetricSeries = {
  metricName: string;
  labels: string[];
  values: Array<number | null>;
};

export default function TimeMachine() {
  const [searchParams, setSearchParams] = useSearchParams();

  const [topics, setTopics] = useState<TimeMachineTopic[]>([]);
  const [selectedTopicId, setSelectedTopicId] = useState<number | null>(null);
  const [context, setContext] = useState<TimeMachineContext | null>(null);
  const [selectedDate, setSelectedDate] = useState("");
  const [lookbackDays, setLookbackDays] = useState(180);

  const [bsr, setBsr] = useState<TimeMachineBsr | null>(null);
  const [bsrLoading, setBsrLoading] = useState(false);

  const [signals, setSignals] = useState<TimeMachineSignals | null>(null);
  const [signalsLoading, setSignalsLoading] = useState(false);

  const [error, setError] = useState<string | null>(null);

  // Load backtested topics
  useEffect(() => {
    let cancelled = false;
    getJson<{ items: TimeMachineTopic[] }>("/api/time-machine/topics")
      .then((r) => {
        if (cancelled) return;
        setTopics(r.items);
        const urlTopic = searchParams.get("topic");
        if (urlTopic) setSelectedTopicId(Number(urlTopic));
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : "Failed to load topics");
      });
    return () => { cancelled = true; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Fetch context when topic changes
  useEffect(() => {
    if (!selectedTopicId) return;
    setContext(null);
    setBsr(null);
    setSignals(null);
    setSelectedDate("");
    setError(null);

    getJson<TimeMachineContext>(`/api/time-machine/${selectedTopicId}/context`)
      .then((ctx) => {
        setContext(ctx);
        const urlDate = searchParams.get("date");
        if (urlDate) setSelectedDate(urlDate);
      })
      .catch((e) => setError(e.message));
  }, [selectedTopicId]); // eslint-disable-line react-hooks/exhaustive-deps

  // Fetch BSR when date or lookback changes
  useEffect(() => {
    if (!selectedTopicId || !selectedDate) return;
    setBsr(null);
    setSignals(null);
    setBsrLoading(true);
    setError(null);

    setSearchParams({ topic: String(selectedTopicId), date: selectedDate }, { replace: true });

    getJson<TimeMachineBsr>(`/api/time-machine/${selectedTopicId}/bsr?as_of=${selectedDate}&days=${lookbackDays}`)
      .then(setBsr)
      .catch((e) => setError(e.message))
      .finally(() => setBsrLoading(false));
  }, [selectedTopicId, selectedDate, lookbackDays]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleInvestigate = async () => {
    if (!selectedTopicId || !selectedDate) return;
    setSignalsLoading(true);
    try {
      const resp = await getJson<TimeMachineSignals>(
        `/api/time-machine/${selectedTopicId}/signals?as_of=${selectedDate}&days=${lookbackDays}`
      );
      setSignals(resp);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load signals");
    } finally {
      setSignalsLoading(false);
    }
  };

  // Group BSR by_category into chart series
  const categoryCharts = useMemo(() => {
    if (!bsr) return {};
    const grouped: Record<string, { labels: string[]; values: number[] }> = {};
    for (const row of bsr.by_category) {
      if (!grouped[row.cat_name]) grouped[row.cat_name] = { labels: [], values: [] };
      grouped[row.cat_name].labels.push(row.snapshot_date);
      grouped[row.cat_name].values.push(row.bsr);
    }
    return grouped;
  }, [bsr]);

  // Group signal metrics
  const metricsBySource = useMemo(() => {
    if (!signals) return {};
    const grouped: Record<string, Record<string, MetricSeries>> = {};
    signals.metrics.forEach((row: MetricPoint) => {
      if (!grouped[row.source]) grouped[row.source] = {};
      if (!grouped[row.source][row.metric_name]) {
        grouped[row.source][row.metric_name] = { metricName: row.metric_name, labels: [], values: [] };
      }
      grouped[row.source][row.metric_name].labels.push(row.snapshot_date);
      grouped[row.source][row.metric_name].values.push(
        row.metric_value === null ? null : Number(row.metric_value)
      );
    });
    return grouped;
  }, [signals]);

  // Extract subreddit names from Reddit signal metadata
  const redditSubreddits = useMemo(() => {
    if (!signals) return { dedicated: [] as string[], broader: [] as string[] };
    const dedicated = new Set<string>();
    const broader = new Set<string>();
    signals.metrics.forEach((row: MetricPoint) => {
      if (row.source !== "reddit" || !row.metadata) return;
      const meta = row.metadata as Record<string, unknown>;
      // Dedicated sub metrics use "communities" key
      const communities = meta.communities;
      if (Array.isArray(communities)) {
        communities.forEach((s) => { if (typeof s === "string" && s) dedicated.add(s); });
      }
      // Broader mention metrics use "subreddits" key
      const subs = meta.subreddits;
      if (Array.isArray(subs)) {
        subs.forEach((s) => { if (typeof s === "string" && s) broader.add(s); });
      }
    });
    return {
      dedicated: [...dedicated].sort(),
      broader: [...broader].filter((s) => !dedicated.has(s)).sort(),
    };
  }, [signals]);

  const pickSeries = (source: string, prefs: readonly string[]) => {
    const byMetric = metricsBySource[source];
    if (!byMetric) return null;
    for (const pref of prefs) {
      if (byMetric[pref]) return byMetric[pref];
    }
    return Object.values(byMetric)[0] ?? null;
  };

  const selectedTopic = topics.find((t) => t.topic_id === selectedTopicId);

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Time Machine</p>
          <h1>Historical Discovery Replay</h1>
          <p className="subtitle">
            Relive how a backtested topic would have appeared in the system -- see the Kindle BSR spike first, then investigate corroborating signals.
          </p>
        </div>
      </header>

      {error && (
        <div className="callout error">
          <strong>Error.</strong> <span>{error}</span>
        </div>
      )}

      {/* Step 1: Topic + Date */}
      <div className="card">
        <h3>1. Pick a topic and travel to a date</h3>
        <div style={{ display: "flex", gap: "1rem", alignItems: "flex-end", flexWrap: "wrap" }}>
          <div>
            <label className="muted" style={{ display: "block", marginBottom: "0.25rem", fontSize: "0.85rem" }}>Topic</label>
            <select
              value={selectedTopicId ?? ""}
              onChange={(e) => setSelectedTopicId(e.target.value ? Number(e.target.value) : null)}
              style={{ padding: "0.5rem", minWidth: "300px" }}
            >
              <option value="">-- Select a backtested topic --</option>
              {topics.map((t) => (
                <option key={t.topic_id} value={t.topic_id}>
                  {t.name} -- {t.genre}
                </option>
              ))}
            </select>
          </div>

          {context && context.date_range.min && (
            <div>
              <label className="muted" style={{ display: "block", marginBottom: "0.25rem", fontSize: "0.85rem" }}>Date</label>
              <input
                type="date"
                value={selectedDate}
                onChange={(e) => setSelectedDate(e.target.value)}
                min={context.date_range.min ?? undefined}
                max={context.date_range.max ?? undefined}
                style={{ padding: "0.5rem" }}
              />
            </div>
          )}

          {context && context.date_range.min && (
            <div>
              <label className="muted" style={{ display: "block", marginBottom: "0.25rem", fontSize: "0.85rem" }}>Lookback</label>
              <select
                value={lookbackDays}
                onChange={(e) => setLookbackDays(Number(e.target.value))}
                style={{ padding: "0.5rem" }}
              >
                <option value={90}>90 days</option>
                <option value={180}>180 days</option>
                <option value={365}>1 year</option>
                <option value={730}>2 years</option>
                <option value={1825}>5 years</option>
              </select>
            </div>
          )}
        </div>

        {selectedTopic && (
          <div style={{ marginTop: "0.75rem" }}>
            <p className="muted">
              {selectedTopic.inflection} | Sources: {selectedTopic.sources.join(", ")}
            </p>
          </div>
        )}

        {context && context.notable_dates.length > 0 && (
          <div style={{ marginTop: "0.75rem" }}>
            <span className="muted" style={{ fontSize: "0.85rem" }}>Key dates: </span>
            <div className="pill-row" style={{ marginTop: "0.25rem" }}>
              {context.notable_dates.map((nd, i) => (
                <button
                  key={i}
                  className="chip"
                  onClick={() => setSelectedDate(nd.date)}
                  style={{
                    cursor: "pointer",
                    border: "none",
                    background: selectedDate === nd.date ? "#4285F4" : undefined,
                    color: selectedDate === nd.date ? "#fff" : undefined,
                  }}
                >
                  {nd.label}
                </button>
              ))}
            </div>
          </div>
        )}

        {context && context.kindle_categories.length > 0 && (
          <details style={{ marginTop: "0.75rem" }}>
            <summary className="muted" style={{ cursor: "pointer", fontSize: "0.85rem" }}>
              Kindle subcategories ({context.kindle_categories.length})
            </summary>
            <div className="pill-row" style={{ marginTop: "0.25rem" }}>
              {context.kindle_categories.map((c) => (
                <span key={c.cat_id} className="chip muted">{c.cat_name}</span>
              ))}
            </div>
          </details>
        )}
      </div>

      {/* Step 2: BSR Spike */}
      {bsrLoading && <p className="muted">Loading Kindle BSR data...</p>}

      {bsr && (
        <div className="card">
          <h3>2. Kindle BSR as of {selectedDate}</h3>
          {selectedTopic && (
            <p className="muted">
              Imagine you're browsing Kindle categories and notice "{selectedTopic.name}" climbing the charts.
            </p>
          )}

          {bsr.overall.length < 2 ? (
            <p className="muted">No Kindle BSR data available before this date.</p>
          ) : (
            <>
              <ChartBoundary>
                <LineChart
                  labels={bsr.overall.map((p) => p.snapshot_date)}
                  series={[{
                    label: "Overall BSR (best)",
                    data: bsr.overall.map((p) => p.best_bsr),
                    borderColor: "#FF9900",
                  }]}
                  height={280}
                  yReverse
                  yLog
                />
              </ChartBoundary>

              {bsr.spike && (
                <div style={{ display: "flex", gap: "1rem", marginTop: "0.75rem", flexWrap: "wrap" }}>
                  <div className="metric-card">
                    <span>Current BSR</span>
                    <strong>#{bsr.spike.bsr_current.toLocaleString()}</strong>
                  </div>
                  <div className="metric-card">
                    <span>30d Average</span>
                    <strong>#{Math.round(bsr.spike.bsr_30d_avg).toLocaleString()}</strong>
                  </div>
                  <div className="metric-card">
                    <span>Improvement</span>
                    <strong style={{ color: bsr.spike.bsr_improvement > 0.5 ? "#16a34a" : undefined }}>
                      {(bsr.spike.bsr_improvement * 100).toFixed(0)}%
                    </strong>
                  </div>
                </div>
              )}

              {/* Subcategory breakdown */}
              {Object.keys(categoryCharts).length > 0 && (
                <div style={{ marginTop: "1rem" }}>
                  <h4>BSR by Kindle Subcategory</h4>
                  <p className="muted" style={{ marginBottom: "0.5rem" }}>
                    Individual category rankings where this topic appears. A sharp spike means the book is climbing that category's bestseller list.
                  </p>
                  <div className="grid grid-2">
                    {Object.entries(categoryCharts).map(([catName, data]) => (
                      data.labels.length >= 2 && (
                        <div key={catName} className="card inner">
                          <strong>{catName}</strong>
                          <ChartBoundary>
                            <LineChart
                              labels={data.labels}
                              series={[{ label: "BSR", data: data.values, borderColor: "#FF9900" }]}
                              height={180}
                              yReverse
                              yLog
                            />
                          </ChartBoundary>
                        </div>
                      )
                    ))}
                  </div>
                </div>
              )}
            </>
          )}

          {bsr.review_counts && bsr.review_counts.length >= 2 && (
            <div style={{ marginTop: "1rem" }}>
              <h4>Amazon Review Count</h4>
              <ChartBoundary>
                <LineChart
                  labels={bsr.review_counts.map((p) => p.snapshot_date)}
                  series={[{
                    label: "Review count",
                    data: bsr.review_counts.map((p) => p.metric_value),
                    borderColor: "#FF9900",
                  }]}
                  height={200}
                />
              </ChartBoundary>
            </div>
          )}

          {!signals && bsr.overall.length >= 2 && (
            <button
              className="button"
              onClick={handleInvestigate}
              disabled={signalsLoading}
              style={{ marginTop: "1rem" }}
            >
              {signalsLoading ? "Loading..." : "Investigate corroborating signals"}
            </button>
          )}
        </div>
      )}

      {/* Step 3: Corroborating Signals */}
      {signalsLoading && <p className="muted">Loading corroborating signals...</p>}

      {signals && (
        <div className="card">
          <h3>3. Corroborating signals as of {selectedDate}</h3>
          <p className="muted">
            What other platforms show activity for this topic?
          </p>

          <div style={{ display: "flex", gap: "1rem", marginBottom: "1rem", flexWrap: "wrap" }}>
            <div className="metric-card">
              <span>Composite Score</span>
              <strong>{signals.composite.composite_score.toFixed(1)}</strong>
            </div>
            <div className="metric-card">
              <span>Platforms Active</span>
              <strong>{signals.composite.platform_count}</strong>
            </div>
            <div className="metric-card">
              <span>Breadth Score</span>
              <strong>{signals.composite.platform_breadth_score.toFixed(1)}</strong>
            </div>
          </div>

          <details style={{ marginBottom: "1rem" }}>
            <summary className="muted" style={{ cursor: "pointer", fontSize: "0.85rem" }}>
              How scoring works
            </summary>
            <div style={{ marginTop: "0.5rem", fontSize: "0.85rem", lineHeight: "1.6" }}>
              <p><strong>Velocity (0-100)</strong> -- Per-source metric acceleration. Compares the 7-day average against the 30-day and 90-day averages. A score of 80+ means a metric is growing significantly faster than its recent baseline. Breakout patterns (sudden jumps from near-zero) auto-score 95+.</p>
              <p style={{ marginTop: "0.5rem" }}><strong>Composite Score</strong> -- Weighted average of the highest velocity score from each active platform (Reddit, Google Trends, Wikipedia, etc.). Higher means more platforms are simultaneously accelerating.</p>
              <p style={{ marginTop: "0.5rem" }}><strong>Platforms Active</strong> -- Count of distinct data sources showing any activity for this topic in the lookback window.</p>
              <p style={{ marginTop: "0.5rem" }}><strong>Breadth Score</strong> -- Multiplier applied to the composite based on how many platforms are active. Activity across 4-5+ platforms is a stronger signal than a single platform spiking alone. A breadth score above 1.0 boosts the composite; below 1.0 dampens it.</p>
            </div>
          </details>

          {Object.keys(signals.velocities).length > 0 && (
            <div style={{ marginBottom: "1rem" }}>
              <h4>Velocity Scores</h4>
              <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap" }}>
                {Object.entries(signals.velocities).map(([source, data]) => (
                  <div key={source} className="metric-card">
                    <span>{source.replace(/_/g, " ")}</span>
                    <strong>{(data._max ?? 0).toFixed(0)} / 100</strong>
                    <p className="muted">{data._count ?? 0} metric(s)</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="grid grid-2">
            {SIGNAL_SOURCES.map((source) => {
              const series = pickSeries(source.id, source.prefs);
              if (!series || series.labels.length < 2) {
                return (
                  <div key={source.id} className="card inner">
                    <strong>{source.label}</strong>
                    <p className="muted">No data for this period.</p>
                  </div>
                );
              }
              return (
                <div key={source.id} className="card inner">
                  <strong>{source.label}</strong>
                  {source.id === "reddit" && (redditSubreddits.dedicated.length > 0 || redditSubreddits.broader.length > 0) && (
                    <div className="muted" style={{ fontSize: "0.8rem", margin: "0.15rem 0 0.25rem" }}>
                      {redditSubreddits.dedicated.length > 0 && (
                        <p>Dedicated: {redditSubreddits.dedicated.map((s) => `r/${s}`).join(", ")}</p>
                      )}
                      {redditSubreddits.broader.length > 0 && (
                        <p>Mentions in: {redditSubreddits.broader.map((s) => `r/${s}`).join(", ")}</p>
                      )}
                    </div>
                  )}
                  <ChartBoundary>
                    <LineChart
                      labels={series.labels}
                      series={[{
                        label: series.metricName.replace(/_/g, " "),
                        data: series.values,
                        borderColor: source.color,
                      }]}
                      height={240}
                    />
                  </ChartBoundary>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}
