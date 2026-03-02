import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import { relativeDate } from "../lib/dates";
import type { MetricPoint, TopicDetail } from "../lib/types";
import ChartBoundary from "../components/ChartBoundary";
import JobConsole, { type JobStatus } from "../components/JobConsole";
import LineChart from "../components/LineChart";

const SOURCES = [
  { id: "kindle", label: "Kindle", color: "#FF9900", prefs: ["bsr", "top10_churn_rate", "rising_author_count", "ku_percentage_top20"] },
  { id: "reddit", label: "Reddit", color: "#FF4500", prefs: ["posts_per_day_avg", "subscriber_count", "comments_per_post_avg"] },
  { id: "google_trends", label: "Google Trends", color: "#4285F4", prefs: ["interest_over_time"] },
  { id: "youtube", label: "YouTube", color: "#FF0000", prefs: ["view_count", "views", "video_count"] },
  { id: "wikipedia", label: "Wikipedia", color: "#636466", prefs: ["page_views", "author_page_views"] },
  { id: "ao3", label: "AO3", color: "#990000", prefs: ["new_works"] },
  { id: "goodreads", label: "Goodreads", color: "#553B08", prefs: ["new_reviews_sampled", "review_count"] },
  { id: "tumblr", label: "Tumblr", color: "#35465C", prefs: ["posts_per_day"] },
  { id: "amazon_reviews", label: "Amazon Reviews", color: "#FF9900", prefs: ["review_count"] },
  { id: "bluesky", label: "Bluesky", color: "#0085FF", prefs: ["posts_per_day", "engagement_avg"] },
  { id: "openlibrary", label: "Open Library", color: "#3E7E3E", prefs: ["want_to_read_count", "currently_reading_count", "ratings_count"] },
] as const;

type MetricSeries = {
  metricName: string;
  labels: string[];
  values: Array<number | null>;
};

const REDDIT_POST_METRICS = [
  "posts_per_day_avg", "dedicated_posts_per_day",
];
const REDDIT_COMMENT_METRICS = [
  "comments_per_post_avg", "dedicated_comments_per_post",
  "dedicated_comments_per_day", "broader_comments_per_day",
];
const REDDIT_CHART_COLORS = {
  posts: "#FF4500",
  comments: "#CC5500",
};

function friendlyMetricLabel(source: string, name: string): string {
  if (source === "reddit") return redditMetricLabel(name);
  if (name.startsWith("bsr ")) return "BSR rank";
  if (name.startsWith("review_count_")) return "review count";
  if (name.startsWith("rating_")) return "rating";
  return name.replace(/_/g, " ");
}

function redditMetricLabel(name: string): string {
  const labels: Record<string, string> = {
    posts_per_day_avg: "posts/day (broader)",
    dedicated_posts_per_day: "posts/day (dedicated)",
    comments_per_post_avg: "comments/post (broader)",
    dedicated_comments_per_post: "comments/post (dedicated)",
    dedicated_comments_per_day: "comments/day (dedicated)",
    broader_comments_per_day: "comments/day (broader)",
    subscriber_count: "subscribers",
  };
  return labels[name] ?? name.replace(/_/g, " ");
}

function RedditContext({ metadata }: { metadata: Record<string, unknown> }) {
  const subs = (metadata.communities ?? metadata.subreddits) as string[] | undefined;
  const isDedicated = !!metadata.dedicated;
  const isArctic = !!metadata.arctic_shift;

  let sourceLabel = "live API";
  if (isArctic) sourceLabel = "Arctic Shift";
  else if (isDedicated || metadata.backfilled) sourceLabel = "backfill";

  return (
    <p className="muted" style={{ fontSize: "0.75rem", margin: "0.25rem 0" }}>
      {subs && subs.length > 0 && <>r/{subs.join(", r/")}</>}
      {subs && subs.length > 0 && <> -- </>}
      {sourceLabel}
    </p>
  );
}

function RedditCharts({
  metricsBySource,
  latestBySource,
}: {
  metricsBySource: Record<string, Record<string, MetricSeries>>;
  latestBySource: Record<string, MetricPoint[]>;
}) {
  const byMetric = metricsBySource["reddit"];
  if (!byMetric) {
    return (
      <div className="card inner">
        <strong>Reddit</strong>
        <p className="muted">No trend data yet.</p>
      </div>
    );
  }

  const postSeries = REDDIT_POST_METRICS
    .filter((m) => byMetric[m] && byMetric[m].labels.length >= 2)
    .map((m) => byMetric[m]);
  const commentSeries = REDDIT_COMMENT_METRICS
    .filter((m) => byMetric[m] && byMetric[m].labels.length >= 2)
    .map((m) => byMetric[m]);

  const latestRows = latestBySource["reddit"] ?? [];
  const latestMeta = latestRows.length > 0
    ? (latestRows[0].metadata as Record<string, unknown> | null)
    : null;

  if (postSeries.length === 0 && commentSeries.length === 0) {
    const fallback = Object.values(byMetric).find((s) => s.labels.length >= 2);
    if (!fallback) {
      return (
        <div className="card inner">
          <strong>Reddit</strong>
          <p className="muted">No trend data yet.</p>
        </div>
      );
    }
    return (
      <div className="card inner">
        <strong>Reddit</strong>
        {latestMeta && <RedditContext metadata={latestMeta} />}
        <ChartBoundary>
          <LineChart
            labels={fallback.labels}
            series={[{
              label: redditMetricLabel(fallback.metricName),
              data: fallback.values,
              borderColor: REDDIT_CHART_COLORS.posts,
            }]}
            height={240}
          />
        </ChartBoundary>
      </div>
    );
  }

  const allSeries = [...postSeries, ...commentSeries];
  const longestLabels = allSeries.reduce(
    (best, s) => (s.labels.length > best.length ? s.labels : best),
    [] as string[],
  );

  return (
    <div className="card inner">
      <strong>Reddit -- Posts vs Comments</strong>
      {latestMeta && <RedditContext metadata={latestMeta} />}
      <ChartBoundary>
        <LineChart
          labels={longestLabels}
          series={[
            ...postSeries.map((s) => ({
              label: redditMetricLabel(s.metricName),
              data: s.values,
              borderColor: REDDIT_CHART_COLORS.posts,
            })),
            ...commentSeries.map((s) => ({
              label: redditMetricLabel(s.metricName),
              data: s.values,
              borderColor: REDDIT_CHART_COLORS.comments,
            })),
          ]}
          height={240}
        />
      </ChartBoundary>
    </div>
  );
}

export default function TopicDetailPage() {
  const { topicId } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const [topic, setTopic] = useState<TopicDetail | null>(null);
  const [metrics, setMetrics] = useState<MetricPoint[]>([]);
  const [latestSignals, setLatestSignals] = useState<MetricPoint[]>([]);
  const [watchlist, setWatchlist] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [settingUp, setSettingUp] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const fetchData = useCallback(async () => {
    if (!topicId) return;
    try {
      const [detail, metricsResp, latestResp, watchResp] = await Promise.all([
        getJson<TopicDetail>(`/api/topics/${topicId}`),
        getJson<{ items: MetricPoint[] }>(`/api/topics/${topicId}/metrics?days=90`),
        getJson<{ items: MetricPoint[] }>(`/api/topics/${topicId}/latest-signals`),
        getJson<{ is_active: boolean }>(`/api/topics/${topicId}/watchlist`),
      ]);
      setTopic(detail);
      setMetrics(metricsResp.items);
      setLatestSignals(latestResp.items);
      setWatchlist(watchResp.is_active);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load topic");
    }
  }, [topicId]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  useEffect(() => {
    const jid = searchParams.get("job_id");
    if (jid) {
      setJobId(jid);
      setSearchParams({}, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  useEffect(() => {
    if (topicId) {
      postJson("/api/watchlist/mark-seen", { topic_ids: [Number(topicId)] }).catch(() => null);
    }
  }, [topicId]);

  const metricsBySource = useMemo(() => {
    const grouped: Record<string, Record<string, MetricSeries>> = {};
    metrics.forEach((row) => {
      if (!grouped[row.source]) grouped[row.source] = {};
      if (!grouped[row.source][row.metric_name]) {
        grouped[row.source][row.metric_name] = {
          metricName: row.metric_name,
          labels: [],
          values: [],
        };
      }
      grouped[row.source][row.metric_name].labels.push(row.snapshot_date);
      grouped[row.source][row.metric_name].values.push(
        row.metric_value === null ? null : Number(row.metric_value)
      );
    });
    return grouped;
  }, [metrics]);

  const latestBySource = useMemo(() => {
    const grouped: Record<string, MetricPoint[]> = {};
    latestSignals.forEach((row) => {
      if (!grouped[row.source]) grouped[row.source] = [];
      grouped[row.source].push(row);
    });
    return grouped;
  }, [latestSignals]);

  const lastRefreshDate = useMemo(() => {
    if (!latestSignals.length) return null;
    return latestSignals.reduce((max, row) =>
      row.snapshot_date > max ? row.snapshot_date : max, latestSignals[0].snapshot_date);
  }, [latestSignals]);

  const pickSeries = (source: string, prefs: readonly string[]) => {
    const actualSource = source === "amazon_reviews" ? "kindle" : source;
    const byMetric = metricsBySource[actualSource];
    if (!byMetric) return null;
    if (source === "amazon_reviews") {
      const reviewKey = Object.keys(byMetric).find((k) => k.startsWith("review_count_"));
      return reviewKey ? byMetric[reviewKey] : null;
    }
    for (const pref of prefs) {
      if (byMetric[pref]) return byMetric[pref];
    }
    const first = Object.values(byMetric)[0];
    return first ?? null;
  };

  const pickLatest = (source: string, prefs: readonly string[]) => {
    const actualSource = source === "amazon_reviews" ? "kindle" : source;
    const rows = latestBySource[actualSource] ?? [];
    if (!rows.length) return null;
    if (source === "amazon_reviews") {
      const match = rows.find((r) => r.metric_name.startsWith("review_count_"));
      return match ?? null;
    }
    for (const pref of prefs) {
      const match = rows.find((r) => r.metric_name === pref);
      if (match) return match;
    }
    return rows[0] ?? null;
  };

  const handleWatchToggle = async () => {
    if (!topicId) return;
    await postJson(`/api/topics/${topicId}/watchlist`, { active: !watchlist });
    setWatchlist((v) => !v);
  };

  const handleSetup = async () => {
    if (!topicId) return;
    try {
      setSettingUp(true);
      const resp = await postJson<{ job_id: string }>(`/api/topics/${topicId}/setup`);
      setJobId(resp.job_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start setup");
    } finally {
      setSettingUp(false);
    }
  };

  const handleRefresh = async () => {
    if (!topicId) return;
    try {
      setRefreshing(true);
      const resp = await postJson<{ job_id: string }>(`/api/topics/${topicId}/investigate`);
      setJobId(resp.job_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start refresh");
    } finally {
      setRefreshing(false);
    }
  };

  const handleJobDone = useCallback((_status: JobStatus) => {
    fetchData();
  }, [fetchData]);

  if (!topicId) {
    return (
      <section className="page">
        <div className="empty">Select a topic from the Scan page.</div>
      </section>
    );
  }

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <button className="button ghost" onClick={() => navigate(-1)}>
            Back
          </button>
          <p className="eyebrow">Topic Detail</p>
          <h1>{topic?.display_name ?? "Loading..."}</h1>
          <p className="subtitle">Corroborate Kindle with other signals.</p>
        </div>
        <div className="button-row">
          {topic?.source_config && Object.keys(topic.source_config).length > 0 && (
            <span className="chip">{Object.keys(topic.source_config).length} sources configured</span>
          )}
          {lastRefreshDate && (
            <span className="chip muted">Updated: {relativeDate(lastRefreshDate)}</span>
          )}
          <button className="button" onClick={handleRefresh} disabled={refreshing || !!jobId}>
            {refreshing ? "Starting..." : "Refresh data"}
          </button>
          <button className="button ghost" onClick={handleSetup} disabled={settingUp || !!jobId}>
            {settingUp
              ? "Starting..."
              : topic?.source_config && Object.keys(topic.source_config).length > 0
                ? "Re-run source setup"
                : "Set up sources"}
          </button>
          <button className="button ghost" onClick={handleWatchToggle}>
            {watchlist ? "Unwatch" : "Watch"}
          </button>
        </div>
      </header>

      {error && (
        <div className="callout error">
          <strong>Backend unavailable.</strong>
          <span>{error}</span>
        </div>
      )}

      <JobConsole jobId={jobId} onDone={handleJobDone} />
      {!jobId && (
        <p className="muted" style={{ marginBottom: "1rem" }}>
          Uses AI to find this book on Wikipedia, AO3, Goodreads, Tumblr, YouTube, then backfills historical data from all sources.
        </p>
      )}

      {topic && (
        <div className="card">
          <div className="pill-row">
            {topic.category && <span className="chip">{topic.category}</span>}
            {topic.subcategory && <span className="chip">{topic.subcategory}</span>}
            <span className="chip">{topic.status}</span>
            <span className="chip muted">ID: {topic.id}</span>
          </div>
          {topic.description && <p className="muted">{topic.description}</p>}
          {topic.source_config && Object.keys(topic.source_config).length > 0 && (
            <details style={{ marginTop: "0.75rem" }}>
              <summary className="muted" style={{ cursor: "pointer" }}>
                Source identifiers ({Object.keys(topic.source_config).length} configured)
              </summary>
              <pre style={{ marginTop: "0.5rem", fontSize: "0.8rem", whiteSpace: "pre-wrap", wordBreak: "break-all" }}>
                {JSON.stringify(topic.source_config, null, 2)}
              </pre>
            </details>
          )}
        </div>
      )}

      <div className="grid grid-4">
        {SOURCES.map((source) => {
          const latest = pickLatest(source.id, source.prefs);
          const meta = latest?.metadata as Record<string, unknown> | null | undefined;
          const subs = (meta?.communities ?? meta?.subreddits) as string[] | undefined;
          const metricLabel = latest?.metric_name
            ? friendlyMetricLabel(source.id, latest.metric_name)
            : null;
          return (
            <div key={source.id} className="metric-card">
              <span>{source.label}</span>
              <strong>
                {latest?.metric_value !== null && latest?.metric_value !== undefined
                  ? Number(latest.metric_value).toLocaleString()
                  : "-"}
              </strong>
              {metricLabel && (
                <p className="muted" style={{ fontSize: "0.75rem" }}>{metricLabel}</p>
              )}
              <p className="muted">{latest?.snapshot_date ?? "No recent data"}</p>
              {source.id === "reddit" && subs && subs.length > 0 && (
                <p className="muted" style={{ fontSize: "0.75rem", marginTop: "0.25rem" }}>
                  r/{subs.join(", r/")}
                </p>
              )}
            </div>
          );
        })}
      </div>

      <div className="section">
        <h3>Signals over time</h3>
        <div className="grid grid-2">
          {SOURCES.map((source) => {
            if (source.id === "reddit") {
              return <RedditCharts key="reddit" metricsBySource={metricsBySource} latestBySource={latestBySource} />;
            }

            const series = pickSeries(source.id, source.prefs);
            if (!series || series.labels.length < 2) {
              return (
                <div key={source.id} className="card inner">
                  <strong>{source.label}</strong>
                  <p className="muted">No trend data yet.</p>
                </div>
              );
            }

            return (
              <div key={source.id} className="card inner">
                <strong>{source.label}</strong>
                <ChartBoundary>
                  <LineChart
                    labels={series.labels}
                    series={[
                      {
                        label: series.metricName.replace(/_/g, " "),
                        data: series.values,
                        borderColor: source.color,
                      },
                    ]}
                    height={240}
                    yReverse={series.metricName.startsWith("bsr")}
                  />
                </ChartBoundary>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
