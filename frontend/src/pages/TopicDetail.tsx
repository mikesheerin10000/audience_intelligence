import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import { bookSearchUrls } from "../lib/bookLinks";
import { relativeDate } from "../lib/dates";
import { fmtNum, renderableAiBrief } from "../lib/format";
import {
  SOURCES,
  displaySourceConfig,
  configuredSourceIds as configuredSourceIdsFromConfig,
  hasRenderableMetricRows,
  resolveSourceColor,
  friendlyMetricLabel,
  getChartMeta,
} from "../lib/sources";
import { usePersistedJobId } from "../hooks/usePersistedJobId";
import { useIsDark } from "../hooks/useTheme";
import type { JobStatus, MetricPoint, TopicDetail } from "../lib/types";
import AlertCorroborationSection from "../components/AlertCorroborationSection";
import { AiBriefCard, hasVisibleCorroborationSources } from "../components/CorroborationSection";
import Breadcrumb from "../components/Breadcrumb";
import BookNoteCard, { type BookNoteSaveResponse } from "../components/BookNoteCard";
import ChartBoundary from "../components/ChartBoundary";
import JobConsole from "../components/JobConsole";
import LineChart from "../components/LineChart";


type MetricSeries = {
  metricName: string;
  labels: string[];
  values: Array<number | null>;
  metadata?: Record<string, unknown> | null;
};

const REDDIT_POST_METRICS = [
  "posts_per_day_avg", "dedicated_posts_per_day",
];
const REDDIT_COMMENT_METRICS = [
  "comments_per_post_avg", "dedicated_comments_per_post",
  "dedicated_comments_per_day", "broader_comments_per_day",
];

function topicFriendlyLabel(source: string, name: string): string {
  if (source === "reddit") return redditMetricLabel(name);
  return friendlyMetricLabel(source, name);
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

const BROADER_POST_METRICS = ["posts_per_day_avg"];
const BROADER_COMMENT_METRICS = ["comments_per_post_avg", "broader_comments_per_day"];
const DEDICATED_POST_METRICS = ["dedicated_posts_per_day"];
const DEDICATED_COMMENT_METRICS = ["dedicated_comments_per_post", "dedicated_comments_per_day"];

function getSubsForMetrics(
  latestRows: MetricPoint[],
  metricNames: string[],
): string[] {
  for (const name of metricNames) {
    const row = latestRows.find((r) => r.metric_name === name);
    if (!row?.metadata) continue;
    const meta = row.metadata as Record<string, unknown>;
    const subs = (meta.subreddits ?? meta.communities) as string[] | undefined;
    if (subs && subs.length > 0) return subs;
  }
  return [];
}

const METRIC_SHORT_LABELS: Record<string, string> = {
  posts_per_day_avg: "posts/day",
  dedicated_posts_per_day: "posts/day",
  comments_per_post_avg: "comments/post",
  dedicated_comments_per_post: "comments/post",
  dedicated_comments_per_day: "comments/day",
  broader_comments_per_day: "comments/day",
  subscriber_count: "subscribers",
};

function RedditPanel({
  title,
  byMetric,
  postMetrics,
  commentMetrics,
  latestRows,
}: {
  title: string;
  byMetric: Record<string, MetricSeries>;
  postMetrics: string[];
  commentMetrics: string[];
  latestRows: MetricPoint[];
}) {
  const posts = postMetrics
    .filter((m) => byMetric[m] && byMetric[m].labels.length >= 2)
    .map((m) => byMetric[m]);
  const comments = commentMetrics
    .filter((m) => byMetric[m] && byMetric[m].labels.length >= 2)
    .map((m) => byMetric[m]);

  if (posts.length === 0 && comments.length === 0) return null;

  const allSeries = [...posts, ...comments];
  const longestLabels = allSeries.reduce(
    (best, s) => (s.labels.length > best.length ? s.labels : best),
    [] as string[],
  );

  const topPosts: RedditPost[] = (() => {
    for (const m of postMetrics) {
      const row = latestRows.find((r) => r.metric_name === m);
      const meta = row?.metadata as Record<string, unknown> | undefined;
      if (meta?.top_posts && Array.isArray(meta.top_posts)) {
        return (meta.top_posts as unknown[])
          .filter((p): p is Record<string, unknown> => p != null && typeof p === "object")
          .filter((p) => typeof p.permalink === "string" && p.permalink.startsWith("/r/"))
          .map((p) => ({
            title: String(p.title || ""),
            permalink: String(p.permalink),
            subreddit: String(p.subreddit || ""),
            score: Number(p.score) || 0,
            num_comments: Number(p.num_comments) || 0,
          }));
      }
    }
    return [];
  })();

  return (
    <div className="card inner">
      <strong>{title}</strong>
      <ChartBoundary>
        <LineChart
          labels={longestLabels}
          series={[
            ...posts.map((s) => ({
              label: METRIC_SHORT_LABELS[s.metricName] ?? s.metricName.replace(/_/g, " "),
              data: s.values,
              borderColor: "#FF4500",
            })),
            ...comments.map((s, i) => ({
              label: METRIC_SHORT_LABELS[s.metricName] ?? s.metricName.replace(/_/g, " "),
              data: s.values,
              borderColor: i === 0 ? "#1E90FF" : "#2ECC71",
              borderDash: i === 0 ? [5, 3] : [2, 2],
            })),
          ]}
          height={220}
          yLabel={posts.length > 0 ? "Posts / Comments" : "Comments"}
        />
      </ChartBoundary>
      {topPosts.length > 0 && (
        <div style={{ marginTop: "0.4rem" }}>
          <strong style={{ fontSize: "0.85rem" }}>Recent top posts</strong>
          {topPosts.map((p, i) => (
            <div key={p.permalink || i} style={{ padding: "0.3rem 0", borderBottom: "1px solid var(--border, #eee)", fontSize: "0.85rem" }}>
              <a
                href={`https://www.reddit.com${p.permalink}`}
                target="_blank"
                rel="noopener noreferrer"
                style={{ fontWeight: 600 }}
              >
                {p.title || "(untitled)"}
              </a>
              <span className="muted" style={{ marginLeft: "0.5rem" }}>r/{p.subreddit}</span>
              <span className="muted" style={{ marginLeft: "0.5rem" }}>{p.score} pts</span>
              <span className="muted" style={{ marginLeft: "0.5rem" }}>{p.num_comments} comments</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function kindleBsrLabel(series: MetricSeries): string {
  const meta = series.metadata as Record<string, unknown> | null | undefined;
  if (meta?.category_name) return String(meta.category_name);
  if (series.metricName === "bsr" || /^bsr_[A-Za-z0-9]+$/.test(series.metricName)) return "Kindle Store";
  return series.metricName.replace(/^bsr_/, "BSR ");
}

function extractKindleSeriesAsin(series: MetricSeries): string | null {
  const meta = series.metadata as Record<string, unknown> | null | undefined;
  if (typeof meta?.asin === "string" && meta.asin.trim()) return meta.asin.trim();
  if (/^bsr_[A-Za-z0-9]+$/.test(series.metricName)) return series.metricName.replace(/^bsr_/, "");
  return null;
}

function topicErrorDisplay(error: string | null): { title: string; detail: string } | null {
  if (!error) return null;
  if (error === "Archived topic has no usable detail history") {
    return {
      title: "Archived topic detail unavailable.",
      detail: "This archived topic no longer has retained detail history.",
    };
  }
  return {
    title: "Backend unavailable.",
    detail: error,
  };
}

function isKindleCategoryBsr(series: MetricSeries): boolean {
  const meta = series.metadata as Record<string, unknown> | null | undefined;
  return series.metricName.includes("_cat_") || typeof meta?.category_name === "string";
}

function isKindleOverallBsr(series: MetricSeries): boolean {
  // Overall Kindle BSR metrics are the plain store rank or single-ASIN series.
  // Category series also start with "bsr", so exclude them explicitly rather than
  // relying on the regex rejecting "_cat_" suffixes.
  return !isKindleCategoryBsr(series)
    && (series.metricName === "bsr" || /^bsr_[A-Za-z0-9]+$/.test(series.metricName));
}

function kindleEditionLabel(series: MetricSeries): string {
  const meta = series.metadata as Record<string, unknown> | null | undefined;
  const asin = extractKindleSeriesAsin(series);
  if (typeof meta?.book_title === "string" && meta.book_title.trim() && asin) {
    return `${meta.book_title.trim()} (${asin})`;
  }
  if (asin) return asin;
  return kindleBsrLabel(series);
}

function kindleCategorySortKey(series: MetricSeries): [number, string, string] {
  const dataPoints = series.values.reduce<number>((count, value) => (
    value == null ? count : count + 1
  ), 0);
  const latestSnapshot = [...series.labels].reverse().find((label) => label) ?? "";
  return [dataPoints, latestSnapshot, series.metricName];
}

function mergeKindleCategorySeries(seriesList: MetricSeries[]): MetricSeries[] {
  const grouped = new Map<string, MetricSeries[]>();

  for (const series of seriesList) {
    const label = kindleBsrLabel(series).trim();
    if (!label || label === "Kindle Store") continue;
    const existing = grouped.get(label);
    if (existing) existing.push(series);
    else grouped.set(label, [series]);
  }

  return Array.from(grouped.entries())
    .sort(([labelA], [labelB]) => labelA.localeCompare(labelB))
    .map(([, groupedSeries]) => {
      const ordered = [...groupedSeries].sort((a, b) => {
        const [aPoints, aLatest, aName] = kindleCategorySortKey(a);
        const [bPoints, bLatest, bName] = kindleCategorySortKey(b);
        if (aPoints !== bPoints) return bPoints - aPoints;
        if (aLatest !== bLatest) return bLatest.localeCompare(aLatest);
        return bName.localeCompare(aName);
      });
      const primary = ordered[0];
      const mergedBySnapshot = new Map<string, number | null>();

      for (const series of ordered) {
        series.labels.forEach((snapshot, index) => {
          if (!snapshot) return;
          const nextValue = series.values[index] ?? null;
          if (!mergedBySnapshot.has(snapshot)) {
            mergedBySnapshot.set(snapshot, nextValue);
            return;
          }
          if (mergedBySnapshot.get(snapshot) == null && nextValue != null) {
            mergedBySnapshot.set(snapshot, nextValue);
          }
        });
      }

      const labels = Array.from(mergedBySnapshot.keys()).sort((a, b) => a.localeCompare(b));
      return {
        ...primary,
        labels,
        values: labels.map((label) => mergedBySnapshot.get(label) ?? null),
      };
    });
}

function groupKindleBsrSeries(
  seriesList: MetricSeries[],
  primaryAsin: string | null | undefined,
): {
  primaryOverall: MetricSeries | null;
  otherOverall: MetricSeries[];
  categorySeries: MetricSeries[];
} {
  const overall = seriesList
    .filter((series) => isKindleOverallBsr(series))
    .sort((a, b) => a.metricName.localeCompare(b.metricName));
  const categorySeries = mergeKindleCategorySeries(
    seriesList.filter((series) => isKindleCategoryBsr(series)),
  );

  if (!overall.length) {
    return { primaryOverall: null, otherOverall: [], categorySeries };
  }

  const primaryIndex = primaryAsin
    ? overall.findIndex((series) => extractKindleSeriesAsin(series) === primaryAsin)
    : -1;
  const selectedIndex = primaryIndex >= 0 ? primaryIndex : 0;

  return {
    primaryOverall: overall[selectedIndex] ?? null,
    otherOverall: overall.filter((_, index) => index !== selectedIndex),
    categorySeries,
  };
}

function KindleBsrCard({
  title,
  series,
  subtitle,
}: {
  title: string;
  series: MetricSeries;
  subtitle?: string;
}) {
  return (
    <div className="card inner">
      <strong>{title}</strong>
      <p className="muted" style={{ fontSize: "0.7rem", margin: "0.15rem 0 0.3rem" }}>
        {subtitle ?? "Lower rank = more sales. Scale is logarithmic."}
      </p>
      <ChartBoundary>
        <LineChart
          labels={series.labels}
          series={[{
            label: "BSR",
            data: series.values,
            borderColor: "#FF9900",
          }]}
          height={220}
          yReverse
          yLog
          yLabel="Amazon Rank"
        />
      </ChartBoundary>
    </div>
  );
}

function KindleCharts({
  metricsBySource,
  primaryAsin,
}: {
  metricsBySource: Record<string, Record<string, MetricSeries>>;
  primaryAsin: string | null | undefined;
}) {
  const byMetric = metricsBySource["kindle"];
  const [showOtherEditions, setShowOtherEditions] = useState(false);
  const otherEditionsPanelId = useId();
  const kindleSeriesSignature = byMetric
    ? Object.keys(byMetric)
      .filter((name) => name.startsWith("bsr"))
      .sort()
      .join("|")
    : "";

  useEffect(() => {
    setShowOtherEditions(false);
  }, [primaryAsin, kindleSeriesSignature]);

  if (!byMetric) {
    return (
      <div className="card inner">
        <strong>Kindle</strong>
        <p className="muted">No trend data yet.</p>
      </div>
    );
  }

  const bsrSeries = Object.entries(byMetric)
    .filter(([name, s]) => name.startsWith("bsr") && s.labels.length >= 2)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([, s]) => s);

  const otherSeries = Object.entries(byMetric)
    .filter(([name, s]) => !name.startsWith("bsr") && !name.startsWith("review_count_") && s.labels.length >= 2);

  const { primaryOverall, otherOverall, categorySeries } = groupKindleBsrSeries(bsrSeries, primaryAsin);

  if (!primaryOverall && categorySeries.length === 0 && otherSeries.length === 0) {
    return (
      <div className="card inner">
        <strong>Kindle</strong>
        <p className="muted">No trend data yet.</p>
      </div>
    );
  }

  return (
    <section aria-label="Kindle signal charts" style={{ display: "grid", gap: "0.75rem" }}>
      {primaryOverall && (
        <KindleBsrCard title="Overall Kindle Store rank" series={primaryOverall} />
      )}
      {otherOverall.length > 0 && (
        <div className="card inner">
          <button
            className="button ghost"
            onClick={() => setShowOtherEditions((current) => !current)}
            aria-expanded={showOtherEditions}
            aria-controls={otherEditionsPanelId}
            style={{ fontSize: "0.8rem", marginBottom: showOtherEditions ? "0.75rem" : 0 }}
          >
            {showOtherEditions ? `Hide other editions (${otherOverall.length})` : `Other editions (${otherOverall.length})`}
          </button>
          {showOtherEditions && (
            <div id={otherEditionsPanelId} style={{ display: "grid", gap: "0.75rem" }}>
              {otherOverall.map((series) => (
                <KindleBsrCard
                  key={series.metricName}
                  title={kindleEditionLabel(series)}
                  series={series}
                  subtitle="Alternate Kindle edition rank. Lower rank = more sales. Scale is logarithmic."
                />
              ))}
            </div>
          )}
        </div>
      )}
      {categorySeries.length > 0 && (
        <div className="card inner">
          <strong>Category ranks</strong>
          <p className="muted" style={{ fontSize: "0.7rem", margin: "0.15rem 0 0.75rem" }}>
            Category-level Kindle BSR can diverge from the overall store rank.
          </p>
          <div style={{ display: "grid", gap: "0.75rem" }}>
            {categorySeries.map((series) => (
              <KindleBsrCard
                key={series.metricName}
                title={`Kindle BSR -- ${kindleBsrLabel(series)}`}
                series={series}
              />
            ))}
          </div>
        </div>
      )}
      {otherSeries.map(([, s]) => {
        const meta = getChartMeta("kindle", s.metricName);
        return (
          <div key={s.metricName} className="card inner">
            <strong>Kindle -- {s.metricName.replace(/_/g, " ")}</strong>
            <ChartBoundary>
              <LineChart
                labels={s.labels}
                series={[{
                  label: s.metricName.replace(/_/g, " "),
                  data: s.values,
                  borderColor: "#FF9900",
                }]}
                height={220}
                yLabel={meta.yLabel}
              />
            </ChartBoundary>
          </div>
        );
      })}
    </section>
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

  const latestRows = latestBySource["reddit"] ?? [];

  const hasBroader = [...BROADER_POST_METRICS, ...BROADER_COMMENT_METRICS]
    .some((m) => byMetric[m] && byMetric[m].labels.length >= 2);
  const hasDedicated = [...DEDICATED_POST_METRICS, ...DEDICATED_COMMENT_METRICS]
    .some((m) => byMetric[m] && byMetric[m].labels.length >= 2);

  const broaderSubs = getSubsForMetrics(latestRows, [...BROADER_POST_METRICS, ...BROADER_COMMENT_METRICS]);
  const dedicatedSubs = getSubsForMetrics(latestRows, [...DEDICATED_POST_METRICS, ...DEDICATED_COMMENT_METRICS]);

  const broaderTitle = broaderSubs.length > 0
    ? `Reddit: Broader mentions -- ${broaderSubs.map((s) => `r/${s}`).join(", ")}`
    : "Reddit: Broader mentions";
  const dedicatedTitle = dedicatedSubs.length > 0
    ? `Reddit: Dedicated -- ${dedicatedSubs.map((s) => `r/${s}`).join(", ")}`
    : "Reddit: Dedicated sub";

  if (!hasBroader && !hasDedicated) {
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
        <ChartBoundary>
          <LineChart
            labels={fallback.labels}
            series={[{
              label: METRIC_SHORT_LABELS[fallback.metricName] ?? fallback.metricName,
              data: fallback.values,
              borderColor: "#FF4500",
            }]}
            height={240}
            yLabel={getChartMeta("reddit", fallback.metricName).yLabel}
          />
        </ChartBoundary>
      </div>
    );
  }

  if (hasBroader && hasDedicated) {
    return (
      <>
        <RedditPanel
          title={dedicatedTitle}
          byMetric={byMetric}
          postMetrics={DEDICATED_POST_METRICS}
          commentMetrics={DEDICATED_COMMENT_METRICS}
          latestRows={latestRows}
        />
        <RedditPanel
          title={broaderTitle}
          byMetric={byMetric}
          postMetrics={BROADER_POST_METRICS}
          commentMetrics={BROADER_COMMENT_METRICS}
          latestRows={latestRows}
        />
      </>
    );
  }

  return hasDedicated ? (
    <RedditPanel
      title={dedicatedTitle}
      byMetric={byMetric}
      postMetrics={DEDICATED_POST_METRICS}
      commentMetrics={DEDICATED_COMMENT_METRICS}
      latestRows={latestRows}
    />
  ) : (
    <RedditPanel
      title={broaderTitle}
      byMetric={byMetric}
      postMetrics={BROADER_POST_METRICS}
      commentMetrics={BROADER_COMMENT_METRICS}
      latestRows={latestRows}
    />
  );
}

type RedditPost = { title: string; permalink: string; subreddit: string; score: number; num_comments: number };

type TikTokPost = { id: string; author: string; desc: string; views: number; likes: number };
type KeywordDay = {
  snapshot_date: string;
  post_count: number;
  total_views: number;
  top_posts: TikTokPost[];
};

function TikTokCharts({
  topicId,
  metricsBySource,
}: {
  topicId: string;
  metricsBySource: Record<string, Record<string, MetricSeries>>;
}) {
  const isDark = useIsDark();
  const [keywordData, setKeywordData] = useState<KeywordDay[]>([]);
  const [selectedDay, setSelectedDay] = useState<string | null>(null);

  const byMetric = metricsBySource["tiktok"];
  const series = byMetric
    ? byMetric["posts_per_day"] ?? Object.values(byMetric)[0] ?? null
    : null;

  useEffect(() => {
    setKeywordData([]);
    setSelectedDay(null);
    getJson<{ items: KeywordDay[] }>(`/api/tiktok/keyword-timeline?topic_id=${topicId}`)
      .then((resp) => setKeywordData(resp.items))
      .catch(() => setKeywordData([]));
  }, [topicId]);

  useEffect(() => {
    if (selectedDay && !keywordData.some((d) => d.snapshot_date === selectedDay)) {
      setSelectedDay(null);
    }
  }, [keywordData, selectedDay]);

  if (!series || series.labels.length < 2) {
    return (
      <div className="card inner">
        <strong>TikTok</strong>
        <p className="muted">No trend data yet.</p>
      </div>
    );
  }

  const selectedPosts = keywordData.find((d) => d.snapshot_date === selectedDay)?.top_posts ?? [];
  const validPosts = selectedPosts.filter((p) => p.id && p.author);

  const chartMeta = getChartMeta("tiktok", series.metricName);

  return (
    <div className="card inner">
      <strong>TikTok</strong>
      <ChartBoundary>
        <LineChart
          labels={series.labels}
          series={[{
            label: series.metricName.replace(/_/g, " "),
            data: series.values,
            borderColor: resolveSourceColor(SOURCES.find((s) => s.id === "tiktok")!, isDark),
          }]}
          height={240}
          yLabel={chartMeta.yLabel}
        />
      </ChartBoundary>
      {keywordData.length > 0 && (
        <div style={{ display: "flex", gap: "0.2rem", marginTop: "0.4rem", flexWrap: "wrap" }}>
          {keywordData.map((d) => (
            <button
              key={d.snapshot_date}
              className={`button ghost${selectedDay === d.snapshot_date ? " active" : ""}`}
              style={{
                fontSize: "0.65rem",
                padding: "0.1rem 0.3rem",
                opacity: d.post_count === 0 ? 0.3 : 1,
                fontWeight: selectedDay === d.snapshot_date ? 700 : 400,
                borderBottom: selectedDay === d.snapshot_date ? "2px solid var(--accent, #2563eb)" : "2px solid transparent",
              }}
              disabled={d.post_count === 0}
              onClick={() => setSelectedDay(selectedDay === d.snapshot_date ? null : d.snapshot_date)}
            >
              {d.snapshot_date.slice(5)} ({d.post_count})
            </button>
          ))}
        </div>
      )}
      {selectedDay && validPosts.length > 0 && (
        <div style={{ marginTop: "0.4rem" }}>
          <strong style={{ fontSize: "0.85rem" }}>Top posts on {selectedDay}</strong>
          {validPosts.map((p, i) => (
            <div key={p.id || i} style={{ padding: "0.3rem 0", borderBottom: "1px solid var(--border, #eee)", fontSize: "0.85rem" }}>
              <a
                href={`https://www.tiktok.com/@${p.author}/video/${p.id}`}
                target="_blank"
                rel="noopener noreferrer"
                style={{ fontWeight: 600 }}
              >
                @{p.author}
              </a>
              <span className="muted" style={{ marginLeft: "0.5rem" }}>{fmtNum(p.views)} views</span>
              <span className="muted" style={{ marginLeft: "0.5rem" }}>{fmtNum(p.likes)} likes</span>
              {p.desc && <p style={{ margin: "0.15rem 0 0", opacity: 0.8 }}>{p.desc}</p>}
            </div>
          ))}
        </div>
      )}
      {selectedDay && validPosts.length === 0 && (
        <p className="muted" style={{ fontSize: "0.85rem", marginTop: "0.4rem" }}>
          {(keywordData.find((d) => d.snapshot_date === selectedDay)?.post_count ?? 0) > 0
            ? `${keywordData.find((d) => d.snapshot_date === selectedDay)?.post_count} posts found, but none clearly about this topic`
            : `No post details for ${selectedDay}`}
        </p>
      )}
    </div>
  );
}

type Interpretation = {
  source: string;
  metric_name: string;
  current_value: number;
  avg_7d: number | null;
  avg_30d: number | null;
  interpretation: string;
  ratio_vs_30d: number | null;
};

type DashboardWebIntelRefreshResponse = {
  items: Array<{
    alert_id: number;
    status: string;
    web_intel_summary: string | null;
  }>;
};

type TopicAlert = {
  id: number;
  topic_id: number | null;
  corroboration: Record<string, unknown> | null;
};

export default function TopicDetailPage() {
  const { topicId } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const isDark = useIsDark();
  const [topic, setTopic] = useState<TopicDetail | null>(null);
  const [linkedAlert, setLinkedAlert] = useState<TopicAlert | null>(null);
  const [metrics, setMetrics] = useState<MetricPoint[]>([]);
  const [latestSignals, setLatestSignals] = useState<MetricPoint[]>([]);
  const [watchlist, setWatchlist] = useState(false);
  const [interpretations, setInterpretations] = useState<Record<string, Interpretation>>({});
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = usePersistedJobId(`topic-detail:${topicId ?? "unknown"}`);
  const [settingUp, setSettingUp] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [metricDays, setMetricDays] = useState(90);
  const [webIntelLoading, setWebIntelLoading] = useState(false);
  const linkedAlertId = searchParams.get("alert_id");

  const topicLinks = useMemo(() => {
    if (!topic?.display_name) return null;
    return bookSearchUrls(topic.display_name, null, topic.primary_asin);
  }, [topic?.display_name, topic?.primary_asin]);

  const fetchData = useCallback(async () => {
    if (!topicId) return;
    try {
      const linkedAlertPromise = linkedAlertId
        ? getJson<TopicAlert>(`/api/alerts/${linkedAlertId}`).catch(() => null)
        : Promise.resolve(null);
      const [detail, metricsResp, latestResp, watchResp, linkedAlertResp] = await Promise.all([
        getJson<TopicDetail>(`/api/topics/${topicId}`),
        getJson<{ items: MetricPoint[] }>(`/api/topics/${topicId}/metrics?days=${metricDays}`),
        getJson<{ items: MetricPoint[] }>(`/api/topics/${topicId}/latest-signals`),
        getJson<{ is_active: boolean }>(`/api/topics/${topicId}/watchlist`),
        linkedAlertPromise,
      ]);
      setTopic(detail);
      setLinkedAlert(
        linkedAlertResp && linkedAlertResp.topic_id === Number(topicId)
          ? linkedAlertResp
          : null,
      );
      setMetrics(metricsResp.items);
      setLatestSignals(latestResp.items);
      setWatchlist(watchResp.is_active);
      getJson<{ interpretations: Record<string, Interpretation> }>(`/api/topics/${topicId}/interpretations`)
        .then((resp) => setInterpretations(resp.interpretations))
        .catch(() => setInterpretations({}));
    } catch (err) {
      setLinkedAlert(null);
      setError(err instanceof Error ? err.message : "Failed to load topic");
    }
  }, [linkedAlertId, topicId, metricDays]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  useEffect(() => {
    const jid = searchParams.get("job_id");
    if (jid) {
      setJobId(jid);
      const nextSearchParams = new URLSearchParams(searchParams);
      nextSearchParams.delete("job_id");
      setSearchParams(nextSearchParams, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  useEffect(() => {
    if (topicId) {
      postJson("/api/watchlist/mark-seen", { topic_ids: [Number(topicId)] }).catch(() => null);
    }
  }, [topicId]);

  useEffect(() => {
    if (!topic?.web_intel_alert_id || topic.web_intel_summary) {
      setWebIntelLoading(false);
      return;
    }

    let cancelled = false;
    setWebIntelLoading(true);
    postJson<DashboardWebIntelRefreshResponse>("/api/dashboard/findings/web-intel", {
      alert_ids: [topic.web_intel_alert_id],
    })
      .then((resp) => {
        if (cancelled) return;
        const item = resp.items.find((candidate) => candidate.alert_id === topic.web_intel_alert_id);
        if (!item?.web_intel_summary) return;
        setTopic((prev) => (
          prev && prev.web_intel_alert_id === item.alert_id
            ? { ...prev, web_intel_summary: item.web_intel_summary }
            : prev
        ));
      })
      .catch(() => {})
      .finally(() => {
        if (cancelled) return;
        setWebIntelLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [topic?.web_intel_alert_id, topic?.web_intel_summary]);

  const metricsBySource = useMemo(() => {
    const grouped: Record<string, Record<string, MetricSeries>> = {};
    metrics.forEach((row) => {
      if (!grouped[row.source]) grouped[row.source] = {};
      if (!grouped[row.source][row.metric_name]) {
        grouped[row.source][row.metric_name] = {
          metricName: row.metric_name,
          labels: [],
          values: [],
          metadata: row.metadata,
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

  const configuredSourceIds = useMemo(() => {
    return configuredSourceIdsFromConfig(
      (topic?.source_config as Record<string, unknown> | null | undefined) ?? null,
    );
  }, [topic?.source_config]);
  const visibleSourceConfig = useMemo(() => (
    displaySourceConfig(
      (topic?.source_config as Record<string, unknown> | null | undefined) ?? null,
    )
  ), [topic?.source_config]);

  const lastRefreshDate = topic?.updated_at ?? null;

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

  const sourceHasData = useCallback((source: string) => {
    const actualSource = source === "amazon_reviews" ? "kindle" : source;
    const latestRows = latestBySource[actualSource] ?? [];
    const metricRows = Object.values(metricsBySource[actualSource] ?? {}).map((series) => ({
      metric_name: series.metricName,
      metric_value: series.values[series.values.length - 1] ?? null,
    }));

    return (
      hasRenderableMetricRows(source, metricRows) ||
      hasRenderableMetricRows(source, latestRows)
    );
  }, [latestBySource, metricsBySource]);

  const visibleSources = useMemo(() => (
    SOURCES.filter((source) => (
      configuredSourceIds.has(source.id) || sourceHasData(source.id)
    ))
  ), [configuredSourceIds, sourceHasData]);
  const aiBriefCorroboration =
    topic?.current_ai_corroboration
    ?? topic?.ai_corroboration
    ?? linkedAlert?.corroboration
    ?? null;
  const aiBrief = renderableAiBrief({
    aiDigest:
      topic?.current_ai_digest
      ?? topic?.ai_digest
      ?? linkedAlert?.corroboration?.ai_digest,
    corroboration: aiBriefCorroboration,
    hiddenSources: ["reddit"],
  });
  const hasCurrentCorroboration =
    hasVisibleCorroborationSources(topic?.current_corroboration, []);
  const hasLinkedAlertCorroboration =
    hasVisibleCorroborationSources(linkedAlert?.corroboration, ["reddit"]);
  const errorDisplay = topicErrorDisplay(error);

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
    setJobId(null);
    fetchData();
  }, [fetchData, setJobId]);

  const handleBookNoteSaved = useCallback((resp: BookNoteSaveResponse) => {
    setTopic((prev) => (
      prev
        ? {
          ...prev,
          book_note: resp.note,
          book_note_updated_at: resp.note_updated_at,
        }
        : prev
    ));
  }, []);

  if (!topicId) {
    return (
      <section className="page">
        <div className="empty">Select a topic from the Scan page.</div>
      </section>
    );
  }

  return (
    <section className="page">
      <Breadcrumb crumbs={[
        { label: "Inbox", to: "/" },
        { label: topic?.display_name ?? "Topic" },
      ]} />
      <header className="page-header">
        <div>
          <p className="page-header-eyebrow">Topic Detail</p>
          <div style={{ display: "flex", alignItems: "baseline", gap: "0.5rem" }}>
            <h1 style={{ margin: 0 }}>{topic?.display_name ?? "Loading..."}</h1>
            {topicLinks && (
              <span style={{ display: "inline-flex", gap: "0.3rem" }}>
                <a href={topicLinks.google} target="_blank" rel="noopener noreferrer"
                  aria-label={`Google search for ${topic!.display_name}`}
                  style={{ fontSize: "0.75rem", color: "var(--muted, #666)" }}>Google</a>
                <a href={topicLinks.amazon} target="_blank" rel="noopener noreferrer"
                  aria-label={topicLinks.amazonLabel}
                  style={{ fontSize: "0.75rem", color: "var(--muted, #666)" }}>Amazon</a>
                <a href={topicLinks.goodreads} target="_blank" rel="noopener noreferrer"
                  aria-label={`Goodreads search for ${topic!.display_name}`}
                  style={{ fontSize: "0.75rem", color: "var(--muted, #666)" }}>GR</a>
              </span>
            )}
          </div>
          <p className="subtitle">Corroborate Kindle with other signals.</p>
        </div>
        <div className="button-row">
          {configuredSourceIds.size > 0 && (
            <span className="chip">{configuredSourceIds.size} sources configured</span>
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
              : configuredSourceIds.size > 0
                ? "Re-run source setup"
                : "Set up sources"}
          </button>
          <button className="button ghost" onClick={handleWatchToggle}>
            {watchlist ? "Unwatch" : "Watch"}
          </button>
        </div>
      </header>

      {errorDisplay && (
        <div className="callout error">
          <strong>{errorDisplay.title}</strong>
          <span>{errorDisplay.detail}</span>
        </div>
      )}

      <JobConsole jobId={jobId} onDone={handleJobDone} />
      {!jobId && (
        <p className="muted" style={{ marginBottom: "1rem" }}>
          Showing configured sources and any sources that already have collected data for this topic.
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
          {Object.keys(visibleSourceConfig).length > 0 && (
            <details style={{ marginTop: "0.75rem" }}>
              <summary className="muted" style={{ cursor: "pointer" }}>
                Source identifiers ({configuredSourceIds.size} configured)
              </summary>
              <pre style={{ marginTop: "0.5rem", fontSize: "0.8rem", whiteSpace: "pre-wrap", wordBreak: "break-all" }}>
                {JSON.stringify(visibleSourceConfig, null, 2)}
              </pre>
            </details>
          )}
        </div>
      )}

      <AiBriefCard summary={aiBrief.text} sourceCount={aiBrief.sourceCount} />

      {hasCurrentCorroboration && (
        <div className="card" style={{ marginBottom: "1rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: "0.75rem", alignItems: "baseline", marginBottom: "0.5rem" }}>
            <strong>Current corroboration</strong>
            {topic?.current_corroboration_updated_at && (
              <span className="muted" style={{ fontSize: "0.8rem" }}>
                Refreshed {relativeDate(topic.current_corroboration_updated_at)}
              </span>
            )}
          </div>
          <AlertCorroborationSection corroboration={topic?.current_corroboration} />
        </div>
      )}

      {(topic?.web_intel_summary || webIntelLoading) && (
        <div className="card" style={{ marginBottom: "1rem" }}>
          <strong>Web Intelligence</strong>
          {topic?.web_intel_summary && (
            <p className="muted" style={{ margin: "0.4rem 0 0", lineHeight: 1.5 }}>
              {topic.web_intel_summary}
            </p>
          )}
          {!topic?.web_intel_summary && webIntelLoading && (
            <p className="muted" style={{ margin: "0.4rem 0 0" }}>
              Web Intelligence loading...
            </p>
          )}
        </div>
      )}

      {topic?.primary_asin && (
        <BookNoteCard
          asin={topic.primary_asin}
          note={topic.book_note}
          onSaved={handleBookNoteSaved}
          style={{ padding: "1rem", marginBottom: "1rem" }}
        />
      )}

      {linkedAlert && hasLinkedAlertCorroboration && (
        <div className="card" style={{ marginBottom: "1rem" }}>
          <strong>Promotion snapshot</strong>
          <p className="muted" style={{ margin: "0.4rem 0 0.75rem" }}>
            Original corroboration captured when this finding was reviewed.
          </p>
          <AlertCorroborationSection
            corroboration={linkedAlert.corroboration}
            hiddenSources={["reddit"]}
          />
        </div>
      )}

      <div className="grid grid-4">
        {visibleSources.map((source) => {
          const latest = pickLatest(source.id, source.prefs);
          const meta = latest?.metadata as Record<string, unknown> | null | undefined;
          const subs = (meta?.communities ?? meta?.subreddits) as string[] | undefined;
          const metricLabel = latest?.metric_name
            ? topicFriendlyLabel(source.id, latest.metric_name)
            : null;
          const interp = interpretations[source.id];
          const interpColor = interp?.ratio_vs_30d
            ? interp.ratio_vs_30d >= 2.0 ? "var(--momentum-surging)"
            : interp.ratio_vs_30d >= 1.5 ? "var(--momentum-accelerating)"
            : interp.ratio_vs_30d >= 1.1 ? "var(--momentum-growing)"
            : interp.ratio_vs_30d >= 0.9 ? "var(--momentum-steady)"
            : "var(--momentum-cooling)"
            : "var(--ink-muted)";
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
              {interp?.interpretation && (
                <p style={{ fontSize: "0.75rem", fontWeight: 600, color: interpColor, marginTop: "0.2rem" }}>
                  {interp.interpretation}
                </p>
              )}
              <p className="muted" style={{ fontSize: "0.7rem" }}>{latest?.snapshot_date ?? "No recent data"}</p>
              {source.id === "reddit" && subs && subs.length > 0 && (
                <p className="muted" style={{ fontSize: "0.7rem", marginTop: "0.15rem" }}>
                  r/{subs.join(", r/")}
                </p>
              )}
            </div>
          );
        })}
      </div>

      <div className="section">
        <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", marginBottom: "0.5rem" }}>
          <h3 style={{ margin: 0 }}>Signals over time</h3>
          <select
            value={metricDays}
            onChange={(e) => setMetricDays(Number(e.target.value))}
            aria-label="Signal time range"
            style={{ fontSize: "0.8rem", padding: "0.2rem 0.4rem" }}
          >
            <option value={30}>30 days</option>
            <option value={90}>90 days</option>
            <option value={180}>180 days</option>
            <option value={365}>1 year</option>
            <option value={730}>2 years</option>
          </select>
        </div>
        <div className="grid grid-2">
          {visibleSources.map((source) => {
            if (source.id === "kindle") {
              return <KindleCharts key="kindle" metricsBySource={metricsBySource} primaryAsin={topic?.primary_asin} />;
            }
            if (source.id === "tiktok") {
              return <TikTokCharts key="tiktok" topicId={topicId} metricsBySource={metricsBySource} />;
            }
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

            const chartMeta = getChartMeta(source.id, series.metricName);
            return (
              <div key={source.id} className="card inner">
                <strong>{source.label}</strong>
                {chartMeta.subtitle && (
                  <p className="muted" style={{ fontSize: "0.7rem", margin: "0.15rem 0 0.3rem" }}>{chartMeta.subtitle}</p>
                )}
                <ChartBoundary>
                  <LineChart
                    labels={series.labels}
                    series={[
                      {
                        label: topicFriendlyLabel(source.id, series.metricName),
                        data: series.values,
                        borderColor: resolveSourceColor(source, isDark),
                      },
                    ]}
                    height={240}
                    yReverse={series.metricName.startsWith("bsr")}
                    yLog={series.metricName.startsWith("bsr")}
                    yLabel={chartMeta.yLabel}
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
