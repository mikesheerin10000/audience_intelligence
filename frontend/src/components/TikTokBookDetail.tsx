import { Fragment, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import { bookSearchUrls } from "../lib/bookLinks";
import type {
  TikTokBookDetailResponse,
  TikTokBookDetailPost,
  TikTokBookPostSnapshot,
  KindleBookMatch,
  MetricPoint,
} from "../lib/types";
import ChartBoundary from "./ChartBoundary";
import LineChart from "./LineChart";

type Props = {
  bookTitle: string;
  groupIds: number[];
  groupOptions?: Array<{ id: number; name: string }>;
  onClose: () => void;
  onTracked?: () => void;
};

const CORROBORATION_SOURCE_ORDER = [
  "google_trends",
  "serpapi_news",
  "serpapi_organic",
  "wikipedia",
  "kindle",
  "instagram",
  "web_intel",
] as const;
const CORROBORATION_POLL_INTERVAL_MS = 1000;
const CORROBORATION_MAX_PENDING_POLLS = 60;

const CORROBORATION_SOURCE_LABELS: Record<string, string> = {
  google_trends: "Google Trends",
  serpapi_news: "Google News",
  serpapi_organic: "Google Search",
  wikipedia: "Wikipedia",
  reddit: "Reddit",
  kindle: "Kindle",
  instagram: "Instagram",
  web_intel: "Web Intel",
};

function corroborationStatusLabel(status: string | null | undefined): string {
  switch (status) {
    case "matched":
      return "Matched";
    case "pending":
      return "Pending";
    case "unavailable":
      return "Unavailable";
    case "error":
      return "Error";
    case "filtered_ambiguous":
      return "Filtered";
    case "filtered_low_confidence":
      return "Low confidence";
    default:
      return "Empty";
  }
}

function corroborationStatusStyle(
  status: string | null | undefined,
): { background: string; color: string } {
  if (status === "matched") {
    return {
      background: "var(--success-bg, #dcfce7)",
      color: "var(--success, #15803d)",
    };
  }
  if (status === "pending") {
    return {
      background: "var(--bg-subtle, rgba(15, 23, 42, 0.08))",
      color: "var(--ink, #0f172a)",
    };
  }
  if (status === "filtered_ambiguous" || status === "filtered_low_confidence") {
    return {
      background: "var(--warning-bg, #fef3c7)",
      color: "var(--warning, #b45309)",
    };
  }
  if (status === "error") {
    return {
      background: "var(--danger-bg, #fee2e2)",
      color: "var(--danger, #b91c1c)",
    };
  }
  return {
    background: "var(--bg-subtle, rgba(15, 23, 42, 0.04))",
    color: "var(--ink-muted, #475569)",
  };
}

function corroborationSummary(
  source: string,
  payload: Record<string, unknown> | null | undefined,
): string | null {
  if (!payload) return null;

  if (source === "google_trends" && typeof payload.recent_avg === "number") {
    return `${Math.round(payload.recent_avg)}/100 interest`;
  }

  if (source === "wikipedia" && typeof payload.avg_daily_views === "number") {
    return `${Math.round(payload.avg_daily_views)} views/day`;
  }

  if (
    source === "serpapi_news" &&
    typeof payload.matched_results === "number" &&
    typeof payload.unique_sources === "number"
  ) {
    return `${payload.matched_results} matched articles across ${payload.unique_sources} outlets`;
  }

  if (
    source === "serpapi_organic" &&
    typeof payload.matched_results === "number" &&
    typeof payload.unique_domains === "number"
  ) {
    return `${payload.matched_results} matched pages across ${payload.unique_domains} domains`;
  }

  if (
    source === "reddit" &&
    typeof payload.recent_posts === "number" &&
    typeof payload.unique_subreddits === "number"
  ) {
    return `${payload.recent_posts} posts across ${payload.unique_subreddits} subreddits`;
  }

  if (source === "kindle" && typeof payload.bsr_current === "number") {
    return `BSR #${Math.round(payload.bsr_current).toLocaleString()}`;
  }

  if (source === "instagram") {
    const summary = (payload.summary as Record<string, unknown> | undefined) ?? {};
    if (
      typeof summary.sample_post_count === "number" &&
      typeof summary.total_likes === "number"
    ) {
      return `${summary.sample_post_count} posts, ${summary.total_likes.toLocaleString()} likes`;
    }
  }

  if (source === "web_intel" && typeof payload.signal_strength === "string") {
    return `Signal ${payload.signal_strength}`;
  }

  return null;
}

export default function TikTokBookDetail({
  bookTitle,
  groupIds,
  groupOptions,
  onClose,
  onTracked,
}: Props) {
  const navigate = useNavigate();
  const [data, setData] = useState<TikTokBookDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [asinInput, setAsinInput] = useState("");
  const [tracking, setTracking] = useState(false);
  const [trackError, setTrackError] = useState<string | null>(null);
  const [detailReload, setDetailReload] = useState(0);
  const [corroborationPollCount, setCorroborationPollCount] = useState(0);
  const [backgroundRefreshError, setBackgroundRefreshError] = useState<string | null>(null);
  const [activeGroupId, setActiveGroupId] = useState<number | null>(
    groupIds.length === 1 ? groupIds[0] : null,
  );
  const [expandedPostId, setExpandedPostId] = useState<string | null>(null);
  const groupIdsKey = groupIds.join(",");

  useEffect(() => {
    setActiveGroupId(groupIds.length === 1 ? groupIds[0] : null);
  }, [groupIdsKey]);

  useEffect(() => {
    setExpandedPostId(null);
  }, [activeGroupId, bookTitle, groupIdsKey]);

  useEffect(() => {
    setDetailReload(0);
    setCorroborationPollCount(0);
    setBackgroundRefreshError(null);
  }, [activeGroupId, bookTitle, groupIdsKey]);

  useEffect(() => {
    const isBackgroundPoll = detailReload > 0;
    if (!isBackgroundPoll) {
      setLoading(true);
      setLoadError(null);
    }
    const params = new URLSearchParams({ book_title: bookTitle });
    const requestGroupIds = activeGroupId != null ? [activeGroupId] : groupIds;
    requestGroupIds.forEach((id) => params.append("group_id", String(id)));
    getJson<TikTokBookDetailResponse>(`/api/tiktok/books/detail?${params}`, {
      cache: "no-store",
    })
      .then((resp) => {
        setData(resp);
        setBackgroundRefreshError(null);
      })
      .catch((err) => {
        if (!isBackgroundPoll) {
          setData(null);
          setLoadError(err instanceof Error ? err.message : "Could not load book details.");
          return;
        }
        setBackgroundRefreshError(
          "Latest background refresh failed. Showing the last successful corroboration snapshot.",
        );
      })
      .finally(() => {
        if (!isBackgroundPoll) {
          setLoading(false);
        }
      });
  }, [activeGroupId, bookTitle, detailReload, groupIdsKey]);

  const corroborationPollingTimedOut =
    data?.corroboration_state === "pending" &&
    corroborationPollCount >= CORROBORATION_MAX_PENDING_POLLS;

  useEffect(() => {
    if (data?.corroboration_state !== "pending" || corroborationPollingTimedOut) {
      return undefined;
    }

    const timeoutId = window.setTimeout(() => {
      setCorroborationPollCount((current) => current + 1);
      setDetailReload((current) => current + 1);
    }, CORROBORATION_POLL_INTERVAL_MS);

    return () => {
      window.clearTimeout(timeoutId);
    };
  }, [corroborationPollingTimedOut, data]);

  const handleTrack = async (autoSetup: boolean) => {
    setTracking(true);
    setTrackError(null);
    const trackingGroupIds = activeGroupId != null ? [activeGroupId] : groupIds;
    try {
      const resp = await postJson<{ topic_id: number; job_id?: string | null }>(
        "/api/tiktok/books/track",
        {
          book_title: bookTitle,
          book_author: mention?.book_author || undefined,
          group_ids: trackingGroupIds,
          asin: asinInput || undefined,
          auto_setup: autoSetup,
        }
      );
      onTracked?.();
      navigate(`/topics/${resp.topic_id}`);
    } catch (err) {
      setTrackError(err instanceof Error ? err.message : "Failed to track book");
      setTracking(false);
    }
  };

  const handleMatchSelect = (match: KindleBookMatch) => {
    setAsinInput(match.asin);
  };

  const mention = data?.mention;
  const mentionUrls = mention ? bookSearchUrls(bookTitle, mention.book_author) : null;
  const posts = data?.posts ?? [];
  const kindleSignals = data?.kindle_signals ?? [];
  const kindleMatches = data?.kindle_matches ?? [];
  const topicId = mention?.topic_id ?? null;
  const showGroupFilters = groupIds.length > 1 && (groupOptions?.length ?? 0) > 0;
  const groupNameById = new Map((groupOptions ?? []).map((group) => [group.id, group.name]));
  const corroboration = data?.corroboration ?? null;
  const corroborationSourceStatuses = data?.corroboration_source_statuses ?? {};
  const corroborationSources = CORROBORATION_SOURCE_ORDER.filter(
    (source) => source in corroborationSourceStatuses || Boolean(corroboration?.[source]),
  );

  const bsrData = kindleSignals.filter(
    (s: MetricPoint) => s.metric_name === "bsr" || s.metric_name === "best_sellers_rank"
  );
  const hasBsr = bsrData.length > 1;

  return (
    <div
      style={{
        position: "fixed",
        top: 0,
        right: 0,
        width: "min(540px, 90vw)",
        height: "100vh",
        background: "var(--bg, white)",
        borderLeft: "1px solid var(--border, #ddd)",
        boxShadow: "-4px 0 24px rgba(0,0,0,0.12)",
        zIndex: 1000,
        overflowY: "auto",
        padding: "1.5rem",
      }}
    >
      <div className="row-between" style={{ marginBottom: "1rem" }}>
        <div>
          <h2 style={{ margin: 0 }}>{bookTitle}</h2>
          {showGroupFilters && (
            <p className="muted" style={{ marginTop: "0.25rem" }}>
              Aggregate activity across {groupIds.length} contributing groups.
            </p>
          )}
        </div>
        <button
          className="button ghost"
          onClick={onClose}
          style={{ fontSize: "1.2rem", padding: "0.25rem 0.5rem" }}
        >
          X
        </button>
      </div>

      {loading && <p className="muted">Loading...</p>}

      {!loading && !data && <p className="muted">{loadError || "Could not load book details."}</p>}

      {!loading && data && (
        <>
          {showGroupFilters && (
            <div className="card" style={{ marginBottom: "1rem" }}>
              <div className="pill-row">
                <button
                  className={`button ghost${activeGroupId == null ? " is-active" : ""}`}
                  style={{ fontSize: "0.8rem", padding: "0.3rem 0.7rem" }}
                  onClick={() => setActiveGroupId(null)}
                >
                  All Groups
                </button>
                {groupOptions?.map((group) => (
                  <button
                    key={group.id}
                    className={`button ghost${activeGroupId === group.id ? " is-active" : ""}`}
                    style={{ fontSize: "0.8rem", padding: "0.3rem 0.7rem" }}
                    onClick={() => setActiveGroupId(group.id)}
                  >
                    {group.name}
                  </button>
                ))}
              </div>
            </div>
          )}

          {mention && mentionUrls && (
            <div style={{ marginBottom: "1rem" }}>
              <p className="muted" style={{ margin: "0 0 0.25rem" }}>
                {mention.book_author ? `by ${mention.book_author}` : ""}
              </p>
              <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.25rem" }}>
                <a href={mentionUrls.google} target="_blank" rel="noopener noreferrer"
                  aria-label={`Google search for ${bookTitle}`}
                  style={{ fontSize: "0.8rem" }}>Google</a>
                <a href={mentionUrls.amazon} target="_blank" rel="noopener noreferrer"
                  aria-label={mentionUrls.amazonLabel}
                  style={{ fontSize: "0.8rem" }}>Amazon</a>
                <a href={mentionUrls.goodreads} target="_blank" rel="noopener noreferrer"
                  aria-label={`Goodreads search for ${bookTitle}`}
                  style={{ fontSize: "0.8rem" }}>Goodreads</a>
              </div>
            </div>
          )}

          {/* TikTok section */}
          <div className="card" style={{ marginBottom: "1rem" }}>
            <h3>TikTok Activity</h3>
            {mention && (
              <div className="grid grid-3" style={{ marginBottom: "0.75rem" }}>
                <div>
                  <span className="muted" style={{ fontSize: "0.8rem" }}>Posts</span>
                  <p style={{ margin: 0, fontWeight: 700 }}>{mention.post_count.toLocaleString()}</p>
                </div>
                <div>
                  <span className="muted" style={{ fontSize: "0.8rem" }}>Total Views</span>
                  <p style={{ margin: 0, fontWeight: 700 }}>{mention.total_views.toLocaleString()}</p>
                </div>
                <div>
                  <span className="muted" style={{ fontSize: "0.8rem" }}>Last Seen</span>
                  <p style={{ margin: 0, fontWeight: 700 }}>{mention.last_seen}</p>
                </div>
              </div>
            )}

            {posts.length > 0 && (
              <>
                <h4 style={{ margin: "0.5rem 0 0.25rem" }}>Top Posts</h4>
                <p className="muted" style={{ fontSize: "0.8rem", margin: "0 0 0.5rem" }}>
                  Matching TikTok rows are grouped by video. Expand a row to see the current observations from each contributing group.
                </p>
                <div className="table-scroll" style={{ maxHeight: "300px", overflowY: "auto" }}>
                  <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.85rem" }}>
                    <thead>
                      <tr style={{ borderBottom: "1px solid var(--border, #ddd)", textAlign: "left" }}>
                        <th style={{ padding: "0.3rem 0.4rem" }}>Author</th>
                        <th style={{ padding: "0.3rem 0.4rem", textAlign: "right" }}>Views</th>
                        <th style={{ padding: "0.3rem 0.4rem", textAlign: "right" }}>Likes</th>
                        <th style={{ padding: "0.3rem 0.4rem" }}>Latest Observed</th>
                        <th style={{ padding: "0.3rem 0.4rem" }}>Observations</th>
                      </tr>
                    </thead>
                    <tbody>
                      {posts.map((p: TikTokBookDetailPost) => {
                        const observations = p.observations ?? [];
                        const observationCount = p.observation_count ?? observations.length;
                        const isExpanded = expandedPostId === p.tiktok_id;
                        const latestObservedDate =
                          p.newest_observation_date || p.snapshot_date || p.post_date;

                        return (
                          <Fragment key={p.tiktok_id}>
                            <tr style={{ borderBottom: "1px solid var(--border, #eee)" }}>
                              <td style={{ padding: "0.3rem 0.4rem" }}>
                                <a
                                  href={`https://www.tiktok.com/@${p.author_id}/video/${p.tiktok_id}`}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  style={{ fontWeight: 600 }}
                                >
                                  @{p.author_id || p.author_name}
                                </a>
                              </td>
                              <td style={{ padding: "0.3rem 0.4rem", textAlign: "right" }}>
                                {p.play_count?.toLocaleString()}
                              </td>
                              <td style={{ padding: "0.3rem 0.4rem", textAlign: "right" }}>
                                {p.digg_count?.toLocaleString()}
                              </td>
                              <td style={{ padding: "0.3rem 0.4rem" }}>{latestObservedDate}</td>
                              <td style={{ padding: "0.3rem 0.4rem" }}>
                                <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", justifyContent: "space-between" }}>
                                  <span className="muted" style={{ fontSize: "0.8rem" }}>
                                    {observationCount} {observationCount === 1 ? "observation" : "observations"}
                                  </span>
                                  {observationCount > 1 && (
                                    <button
                                      className="button ghost"
                                      type="button"
                                      aria-expanded={isExpanded}
                                      aria-label={isExpanded ? "Hide group observations" : "Show group observations"}
                                      style={{ fontSize: "0.72rem", padding: "0.15rem 0.45rem" }}
                                      onClick={() =>
                                        setExpandedPostId((current) =>
                                          current === p.tiktok_id ? null : p.tiktok_id,
                                        )
                                      }
                                    >
                                      {isExpanded ? "Hide" : "Show"}
                                    </button>
                                  )}
                                </div>
                              </td>
                            </tr>
                            {isExpanded && (
                              <tr style={{ borderBottom: "1px solid var(--border, #eee)" }}>
                                <td colSpan={5} style={{ padding: "0.5rem 0.4rem 0.75rem" }}>
                                  <div
                                    style={{
                                      background: "var(--bg-subtle, rgba(15, 23, 42, 0.04))",
                                      borderRadius: "0.5rem",
                                      padding: "0.5rem",
                                    }}
                                  >
                                    <div className="muted" style={{ fontSize: "0.78rem", marginBottom: "0.35rem" }}>
                                      Group observations
                                    </div>
                                    <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.8rem" }}>
                                      <thead>
                                        <tr style={{ borderBottom: "1px solid var(--border, #ddd)", textAlign: "left" }}>
                                          <th style={{ padding: "0.25rem 0.35rem" }}>Seen</th>
                                          <th style={{ padding: "0.25rem 0.35rem" }}>Group</th>
                                          <th style={{ padding: "0.25rem 0.35rem", textAlign: "right" }}>Views</th>
                                          <th style={{ padding: "0.25rem 0.35rem", textAlign: "right" }}>Likes</th>
                                        </tr>
                                      </thead>
                                      <tbody>
                                        {observations.map((snapshot: TikTokBookPostSnapshot) => {
                                          const groupLabel =
                                            (snapshot.group_id != null && groupNameById.get(snapshot.group_id)) ||
                                            snapshot.hashtag ||
                                            "Observed";

                                          return (
                                            <tr key={`${snapshot.tiktok_id}-${snapshot.group_id ?? "x"}-${snapshot.snapshot_date ?? snapshot.post_date}`}>
                                              <td style={{ padding: "0.25rem 0.35rem" }}>
                                                {snapshot.snapshot_date || snapshot.post_date}
                                              </td>
                                              <td style={{ padding: "0.25rem 0.35rem" }}>{groupLabel}</td>
                                              <td style={{ padding: "0.25rem 0.35rem", textAlign: "right" }}>
                                                {snapshot.play_count?.toLocaleString()}
                                              </td>
                                              <td style={{ padding: "0.25rem 0.35rem", textAlign: "right" }}>
                                                {snapshot.digg_count?.toLocaleString()}
                                              </td>
                                            </tr>
                                          );
                                        })}
                                      </tbody>
                                    </table>
                                  </div>
                                </td>
                              </tr>
                            )}
                          </Fragment>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>

          {(data.corroboration_state || corroborationSources.length > 0 || corroboration) && (
            <div className="card" style={{ marginBottom: "1rem" }}>
              <h3>Corroboration</h3>
              <p className="muted" style={{ marginTop: "0.2rem", fontSize: "0.82rem" }}>
                {corroborationPollingTimedOut
                  ? "Corroboration refresh is taking longer than expected. Automatic polling stopped; close and reopen to retry."
                  : data.corroboration_state === "pending"
                  ? "Checking supporting sources in the background. This drawer refreshes automatically."
                  : data.corroboration_state === "error"
                    ? "Corroboration refresh failed. Existing matched sources are still shown below."
                    : "Cross-platform checks for supporting momentum around this book."}
              </p>
              {data.corroboration_updated_at && (
                <p className="muted" style={{ marginTop: "0.2rem", fontSize: "0.75rem" }}>
                  Last checked {data.corroboration_updated_at}
                </p>
              )}
              {backgroundRefreshError && (
                <p
                  className="muted"
                  style={{
                    marginTop: "0.2rem",
                    fontSize: "0.75rem",
                    color: "var(--warning, #b45309)",
                  }}
                >
                  {backgroundRefreshError}
                </p>
              )}
              <div style={{ display: "grid", gap: "0.55rem", marginTop: "0.75rem" }}>
                {corroborationSources.map((source) => {
                  const status = corroborationSourceStatuses[source]?.status ?? "empty";
                  const summary = corroborationSummary(
                    source,
                    (corroboration?.[source] as Record<string, unknown> | undefined) ?? null,
                  );
                  const statusStyle = corroborationStatusStyle(status);

                  return (
                    <div
                      key={source}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        gap: "0.75rem",
                        alignItems: "flex-start",
                        padding: "0.55rem 0.65rem",
                        border: "1px solid var(--border, #ddd)",
                        borderRadius: "0.5rem",
                      }}
                    >
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontWeight: 600 }}>
                          {CORROBORATION_SOURCE_LABELS[source] ?? source}
                        </div>
                        {summary && (
                          <div className="muted" style={{ fontSize: "0.8rem", marginTop: "0.15rem" }}>
                            {summary}
                          </div>
                        )}
                      </div>
                      <span
                        className="chip"
                        style={{
                          fontSize: "0.68rem",
                          flexShrink: 0,
                          ...statusStyle,
                        }}
                      >
                        {corroborationStatusLabel(status)}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Adaptation Buzz */}
          {data.adaptation_buzz_score != null && (
            <div className="card" style={{ marginBottom: "1rem" }}>
              <h3>Adaptation Buzz</h3>
              <div style={{ marginBottom: "0.5rem" }}>
                <span className="muted" style={{ fontSize: "0.8rem" }}>Buzz Score</span>
                <p style={{ margin: 0, fontWeight: 700, fontSize: "1.2rem" }}>
                  {data.adaptation_buzz_score}%
                </p>
                <p className="muted" style={{ fontSize: "0.8rem", margin: "0.2rem 0 0" }}>
                  % of comments mentioning adaptation keywords (movie, TV, Netflix, series, cast, etc.)
                </p>
              </div>
              {data.adaptation_sample_comments.length > 0 && (
                <>
                  <h4 style={{ margin: "0.75rem 0 0.25rem", fontSize: "0.85rem" }}>Sample Comments</h4>
                  <div style={{ maxHeight: "200px", overflowY: "auto" }}>
                    {data.adaptation_sample_comments.map((c, i) => (
                      <p key={i} style={{ fontSize: "0.8rem", margin: "0.25rem 0", padding: "0.3rem 0.5rem", background: "var(--bg-accent, #f0f4ff)", borderRadius: "0.25rem" }}>
                        {c}
                      </p>
                    ))}
                  </div>
                </>
              )}
            </div>
          )}

          {/* Kindle BSR section */}
          {topicId && hasBsr && (
            <div className="card" style={{ marginBottom: "1rem" }}>
              <h3>Kindle BSR</h3>
              <ChartBoundary>
                <LineChart
                  labels={bsrData.map((s: MetricPoint) => s.snapshot_date)}
                  series={[
                    {
                      label: "BSR",
                      data: bsrData.map((s: MetricPoint) => s.metric_value),
                      borderColor: "#e67e22",
                    },
                  ]}
                  height={200}
                  yReverse
                  yLog
                />
              </ChartBoundary>
            </div>
          )}

          {/* Track button (no topic yet) */}
          {!topicId && (
            <div className="card" style={{ marginBottom: "1rem" }}>
              <h3>Track this Book</h3>
              <p className="muted" style={{ marginBottom: "0.5rem" }}>
                Create a topic to start collecting cross-platform signals.
              </p>
              <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", marginBottom: "0.5rem" }}>
                <input
                  placeholder="ASIN (optional)"
                  value={asinInput}
                  onChange={(e) => setAsinInput(e.target.value)}
                  style={{ width: "10rem" }}
                />
                <button
                  className="button"
                  onClick={() => handleTrack(false)}
                  disabled={tracking}
                >
                  Track
                </button>
                <button
                  className="button ghost"
                  onClick={() => handleTrack(true)}
                  disabled={tracking}
                >
                  Track + Auto-Setup
                </button>
              </div>
              {trackError && (
                <p style={{ color: "var(--danger, #dc2626)", fontSize: "0.8rem", margin: "0.25rem 0 0" }}>{trackError}</p>
              )}

              {kindleMatches.length > 0 && (
                <>
                  <h4 style={{ margin: "0.75rem 0 0.25rem", fontSize: "0.85rem" }}>
                    Kindle book matches
                  </h4>
                  <div className="table-scroll">
                  <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.85rem" }}>
                    <thead>
                      <tr style={{ borderBottom: "1px solid var(--border, #ddd)", textAlign: "left" }}>
                        <th style={{ padding: "0.3rem 0.4rem" }}>Title</th>
                        <th style={{ padding: "0.3rem 0.4rem" }}>ASIN</th>
                        <th style={{ padding: "0.3rem 0.4rem", textAlign: "right" }}>Match</th>
                        <th style={{ padding: "0.3rem 0.4rem" }}></th>
                      </tr>
                    </thead>
                    <tbody>
                      {kindleMatches.map((m: KindleBookMatch) => (
                        <tr key={m.id} style={{ borderBottom: "1px solid var(--border, #eee)" }}>
                          <td style={{ padding: "0.3rem 0.4rem" }}>
                            {m.title}
                            {m.author && (
                              <span className="muted" style={{ marginLeft: "0.3rem" }}>
                                by {m.author}
                              </span>
                            )}
                          </td>
                          <td style={{ padding: "0.3rem 0.4rem" }}>
                            <code style={{ fontSize: "0.8rem" }}>{m.asin}</code>
                          </td>
                          <td style={{ padding: "0.3rem 0.4rem", textAlign: "right" }}>
                            {m.score}%
                          </td>
                          <td style={{ padding: "0.3rem 0.4rem" }}>
                            <button
                              className="button ghost"
                              style={{ fontSize: "0.75rem", padding: "0.1rem 0.3rem" }}
                              onClick={() => handleMatchSelect(m)}
                            >
                              Use
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  </div>
                </>
              )}
            </div>
          )}

          {/* Link to topic */}
          {topicId && (
            <div className="card" style={{ marginBottom: "1rem" }}>
              <button
                className="button"
                onClick={() => navigate(`/topics/${topicId}`)}
              >
                Open Full Topic Detail
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
