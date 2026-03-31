import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import DataTable from "../components/DataTable";
import PageHeader from "../components/PageHeader";
import ScoreBar from "../components/ScoreBar";
import { getJson, postJson } from "../lib/api";
import {
  ARCHIVED_FETCH_DELAY_MS,
  ADVANCED_TRACKED_FILTERS_ID,
  ArchivedTopic,
  ArchivedTopicSortKey,
  DashboardData,
  DEFAULT_TOPIC_SORT,
  TrackedTopic,
  TopicSortKey,
  WhatsNewItem,
  archivedCountLabel,
  archivedSearchText,
  categoryLabel,
  compareArchivedTopics,
  compareTopics,
  normalizeDashboardData,
  portfolioTooltip,
  signalClass,
  topicCountLabel,
  topicSearchText,
  wasUpdatedRecently,
} from "./dashboardModel";

const TOPIC_COLUMNS = [
  {
    key: "name",
    header: "IP",
    render: (topic: TrackedTopic) => (
      <span style={{ color: "var(--accent)", fontWeight: 600 }}>
        {topic.display_name}
      </span>
    ),
  },
  {
    key: "category",
    header: "Category",
    render: (topic: TrackedTopic) => (
      <span className="chip muted" style={{ fontSize: "0.7rem" }}>
        {topic.category || topic.subcategory || "--"}
      </span>
    ),
  },
  {
    key: "score",
    header: "Composite Score",
    align: "center" as const,
    render: (topic: TrackedTopic) => <ScoreBar score={topic.composite_score} />,
  },
  {
    key: "momentum",
    header: "Momentum",
    align: "center" as const,
    render: (topic: TrackedTopic) => (
      <span className="momentum-label">{topic.momentum}</span>
    ),
  },
  {
    key: "bsr",
    header: "Kindle BSR",
    align: "center" as const,
    render: (topic: TrackedTopic) =>
      topic.best_bsr ? (
        <span title={topic.bsr_label} style={{ fontSize: "0.8rem" }}>
          #{Math.round(topic.best_bsr).toLocaleString()}
        </span>
      ) : (
        <span className="muted">--</span>
      ),
  },
  {
    key: "sources",
    header: "Sources",
    align: "center" as const,
    render: (topic: TrackedTopic) =>
      topic.active_sources > 0 ? (
        <span style={{ fontSize: "0.8rem" }}>{topic.active_sources}</span>
      ) : (
        <span className="muted" style={{ fontSize: "0.8rem" }}>0</span>
      ),
  },
  {
    key: "updated",
    header: "Updated",
    align: "right" as const,
    render: (topic: TrackedTopic) => (
      <span className="muted" style={{ fontSize: "0.8rem" }}>
        {topic.last_updated || "--"}
      </span>
    ),
  },
];

export default function WatchlistPortfolio() {
  const navigate = useNavigate();
  const [data, setData] = useState<DashboardData | null>(null);
  const [archived, setArchived] = useState<ArchivedTopic[]>([]);
  const [loading, setLoading] = useState(true);
  const [summaryReady, setSummaryReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [archivedError, setArchivedError] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedCategory, setSelectedCategory] = useState("all");
  const [topicSortKey, setTopicSortKey] = useState<TopicSortKey>(DEFAULT_TOPIC_SORT);
  const [advancedFiltersOpen, setAdvancedFiltersOpen] = useState(false);
  const [hasBsrOnly, setHasBsrOnly] = useState(false);
  const [recentOnly, setRecentOnly] = useState(false);
  const [minSources, setMinSources] = useState("0");
  const [archivedSearchQuery, setArchivedSearchQuery] = useState("");
  const [archivedCategory, setArchivedCategory] = useState("all");
  const [archivedSortKey, setArchivedSortKey] = useState<ArchivedTopicSortKey>("default");
  const [rewatching, setRewatching] = useState<number | null>(null);
  const rewatchingRef = useRef<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    setSummaryReady(false);
    getJson<DashboardData>("/api/dashboard/summary")
      .then((payload) => {
        if (cancelled) return;
        setData(normalizeDashboardData(payload));
        setError(null);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err.message);
      })
      .finally(() => {
        if (cancelled) return;
        setSummaryReady(true);
        setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [refreshKey]);

  useEffect(() => {
    if (!summaryReady || error != null || data == null) return;
    let cancelled = false;
    setArchivedError(false);
    const timerId = window.setTimeout(() => {
      getJson<{ items: ArchivedTopic[] }>("/api/watchlist/archived")
        .then((response) => {
          if (!cancelled) setArchived(response.items);
        })
        .catch(() => {
          if (!cancelled) {
            setArchived([]);
            setArchivedError(true);
          }
        });
    }, ARCHIVED_FETCH_DELAY_MS);

    return () => {
      cancelled = true;
      window.clearTimeout(timerId);
    };
  }, [data, error, refreshKey, summaryReady]);

  const handleRewatch = useCallback(async (topicId: number) => {
    if (rewatchingRef.current !== null) return;
    rewatchingRef.current = topicId;
    setRewatching(topicId);
    try {
      await postJson(`/api/topics/${topicId}/watchlist`, { active: true });
      setRefreshKey((current) => current + 1);
    } catch {
      setError("Failed to re-watch topic. Try again.");
    } finally {
      rewatchingRef.current = null;
      setRewatching(null);
    }
  }, []);

  const topics = data?.topics ?? [];
  const portfolioSignals = data?.portfolio_signals ?? [];
  const normalizedSearchQuery = searchQuery.trim().toLowerCase();
  const categoryOptions = Array.from(new Set(topics.map(categoryLabel))).sort((left, right) =>
    left.localeCompare(right),
  );
  const hasAdvancedFilters = hasBsrOnly || recentOnly || minSources !== "0";
  const topicFiltersChanged =
    normalizedSearchQuery.length > 0 ||
    selectedCategory !== "all" ||
    hasAdvancedFilters;
  const topicControlsChanged = topicFiltersChanged || topicSortKey !== DEFAULT_TOPIC_SORT;
  const visibleTopics = topics
    .filter((topic) => {
      if (normalizedSearchQuery && !topicSearchText(topic).includes(normalizedSearchQuery)) return false;
      if (selectedCategory !== "all" && categoryLabel(topic) !== selectedCategory) return false;
      if (hasBsrOnly && topic.best_bsr == null) return false;
      if (recentOnly && !wasUpdatedRecently(topic.last_updated)) return false;
      if (Number(minSources) > 0 && topic.active_sources < Number(minSources)) return false;
      return true;
    })
    .sort((left, right) => compareTopics(left, right, topicSortKey));

  const normalizedArchivedSearchQuery = archivedSearchQuery.trim().toLowerCase();
  const archivedCategoryOptions = Array.from(
    new Set(archived.map((topic) => topic.category || "Uncategorized")),
  ).sort((left, right) => left.localeCompare(right));
  const archivedFiltersChanged =
    normalizedArchivedSearchQuery.length > 0 ||
    archivedCategory !== "all";
  const archivedControlsChanged = archivedFiltersChanged || archivedSortKey !== "default";
  const visibleArchived = archived
    .filter((topic) => {
      if (normalizedArchivedSearchQuery && !archivedSearchText(topic).includes(normalizedArchivedSearchQuery)) {
        return false;
      }
      if (archivedCategory !== "all" && (topic.category || "Uncategorized") !== archivedCategory) {
        return false;
      }
      return true;
    })
    .sort((left, right) => compareArchivedTopics(left, right, archivedSortKey));

  function clearTopicControls() {
    setSearchQuery("");
    setSelectedCategory("all");
    setTopicSortKey(DEFAULT_TOPIC_SORT);
    setAdvancedFiltersOpen(false);
    setHasBsrOnly(false);
    setRecentOnly(false);
    setMinSources("0");
  }

  function clearArchivedControls() {
    setArchivedSearchQuery("");
    setArchivedCategory("all");
    setArchivedSortKey("default");
  }

  if (loading) {
    return (
      <div className="page">
        <PageHeader title="Watchlist / Portfolio" subtitle="Loading watchlist..." />
      </div>
    );
  }

  if (error) {
    return (
      <div className="page">
        <PageHeader title="Watchlist / Portfolio" />
        <div className="callout error">
          <strong>Could not load watchlist.</strong>
          <span>{error}</span>
        </div>
      </div>
    );
  }

  return (
    <div className="page">
      <PageHeader
        title="Watchlist / Portfolio"
        subtitle="Monitor active and archived IP across your tracked slate."
      />

      {portfolioSignals.length > 0 && (
        <section>
          <h2 className="section-title">Portfolio Signals</h2>
          <p className="muted" style={{ margin: "0 0 0.5rem", fontSize: "0.85rem" }}>
            Movement on IP you already track, ordered to surface the sharpest recent changes first.
          </p>
          <div className="alert-list" style={{ gap: "0.4rem" }}>
            {portfolioSignals.map((item: WhatsNewItem, index) => (
              <div
                key={`${item.display_name}-${item.source}-${index}`}
                className={`alert-card ${signalClass(item.signal_level)}`}
                style={{ padding: "0.6rem 1rem" }}
              >
                <span
                  style={{
                    fontSize: "0.9rem",
                    display: "flex",
                    alignItems: "center",
                    gap: "0.5rem",
                    flexWrap: "wrap",
                    minWidth: 0,
                  }}
                >
                  <span className="chip muted" style={{ fontSize: "0.65rem", flexShrink: 0 }}>
                    {item.source.replace(/_/g, " ").toUpperCase()}
                  </span>
                  {item.topic_id ? (
                    <Link
                      to={`/topics/${item.topic_id}`}
                      style={{ color: "inherit", textDecoration: "none", fontWeight: 600 }}
                    >
                      {item.display_name}
                    </Link>
                  ) : (
                    <span style={{ fontWeight: 600 }}>{item.display_name}</span>
                  )}
                  {item.prior_val != null && item.current_val != null && (
                    <span className="muted" style={{ fontSize: "0.8rem" }}>
                      {item.prior_val} → {item.current_val} ({item.ratio}x)
                    </span>
                  )}
                  {item.signal_level && (
                    <span className="muted" style={{ fontSize: "0.75rem", fontStyle: "italic" }}>
                      {item.signal_level} ({portfolioTooltip(item.signal_level)})
                    </span>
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
            Start by reviewing new alerts in Inbox, Kindle, or TikTok and promote the ones worth tracking.
          </p>
          <div className="button-row" style={{ justifyContent: "center" }}>
            <Link to="/" className="button">Open Inbox</Link>
            <Link to="/kindle" className="button ghost">Kindle alerts</Link>
          </div>
        </div>
      ) : (
        <section>
          <h2 className="section-title">Tracked IPs</h2>
          <p className="muted" style={{ margin: "0 0 0.75rem" }}>
            Composite Score is the weighted 0-100 signal score across active sources, adjusted for how many platforms are active.
          </p>
          <div className="tracked-topics-toolbar">
            <div className="filters tracked-topics-controls">
              <label className="tracked-topics-field tracked-topics-search">
                Search
                <input
                  aria-label="Search tracked IPs"
                  type="search"
                  value={searchQuery}
                  placeholder="Search IP, category, or subcategory"
                  onChange={(event) => setSearchQuery(event.target.value)}
                />
              </label>
              <label className="tracked-topics-field">
                Category
                <select
                  aria-label="Category"
                  value={selectedCategory}
                  onChange={(event) => setSelectedCategory(event.target.value)}
                >
                  <option value="all">All categories</option>
                  {categoryOptions.map((category) => (
                    <option key={category} value={category}>
                      {category}
                    </option>
                  ))}
                </select>
              </label>
              <label className="tracked-topics-field">
                Sort by
                <select
                  aria-label="Sort by"
                  value={topicSortKey}
                  onChange={(event) => setTopicSortKey(event.target.value as TopicSortKey)}
                >
                  <option value="score">Highest score</option>
                  <option value="momentum">Momentum</option>
                  <option value="updated">Recently updated</option>
                  <option value="sources">Most sources</option>
                  <option value="alphabetical">A-Z</option>
                </select>
              </label>
            </div>
            <div className="tracked-topics-meta">
              <span className="muted tracked-topics-count">
                {topicCountLabel(visibleTopics.length, topics.length, topicFiltersChanged)}
              </span>
              <button
                type="button"
                className="button ghost"
                aria-expanded={advancedFiltersOpen}
                aria-controls={ADVANCED_TRACKED_FILTERS_ID}
                onClick={() => setAdvancedFiltersOpen((open) => !open)}
              >
                {advancedFiltersOpen ? "Hide advanced filters" : "Advanced filters"}
              </button>
              {topicControlsChanged && (
                <button type="button" className="button ghost" onClick={clearTopicControls}>
                  Clear filters
                </button>
              )}
            </div>
          </div>

          {advancedFiltersOpen && (
            <div
              id={ADVANCED_TRACKED_FILTERS_ID}
              className="card inner tracked-topics-advanced filters"
              role="region"
              aria-label="Advanced tracked IP filters"
            >
              <label className="toggle">
                <input
                  aria-label="Only with Kindle BSR"
                  type="checkbox"
                  checked={hasBsrOnly}
                  onChange={(event) => setHasBsrOnly(event.target.checked)}
                />
                Only with Kindle BSR
              </label>
              <label className="toggle">
                <input
                  aria-label="Updated in last 7 days"
                  type="checkbox"
                  checked={recentOnly}
                  onChange={(event) => setRecentOnly(event.target.checked)}
                />
                Updated in last 7 days
              </label>
              <label className="tracked-topics-field">
                Minimum sources
                <select
                  aria-label="Minimum active sources"
                  value={minSources}
                  onChange={(event) => setMinSources(event.target.value)}
                >
                  <option value="0">Any</option>
                  <option value="2">2+</option>
                  <option value="3">3+</option>
                  <option value="5">5+</option>
                </select>
              </label>
            </div>
          )}

          <div className="card" style={{ padding: 0 }}>
            {visibleTopics.length > 0 ? (
              <DataTable
                columns={TOPIC_COLUMNS}
                rows={visibleTopics}
                rowKey={(topic) => topic.id}
                onRowClick={(topic) => navigate(`/topics/${topic.id}`)}
              />
            ) : (
              <div className="tracked-topics-empty">
                <div>
                  <strong>No tracked IPs match these filters.</strong>
                  <p className="muted" style={{ margin: "0.35rem 0 0" }}>
                    Try a broader search or clear the current controls.
                  </p>
                </div>
                <div className="button-row">
                  <button type="button" className="button ghost" onClick={clearTopicControls}>
                    Clear filters
                  </button>
                </div>
              </div>
            )}
          </div>
        </section>
      )}

      {archivedError && (
        <p className="muted" style={{ marginTop: "0.5rem", fontSize: "0.85rem" }}>
          Could not load archived IPs.
        </p>
      )}

      {archived.length > 0 && (
        <section style={{ marginTop: "1rem" }}>
          <h2 className="section-title">Archived IPs</h2>
          <div className="card">
            <p className="muted" style={{ marginBottom: "0.75rem" }}>
              Previously tracked IPs. Re-watch to resume monitoring.
            </p>
            <div className="tracked-topics-toolbar">
              <div className="filters tracked-topics-controls">
                <label className="tracked-topics-field tracked-topics-search">
                  Search
                  <input
                    aria-label="Search archived IPs"
                    type="search"
                    value={archivedSearchQuery}
                    placeholder="Search archived IPs"
                    onChange={(event) => setArchivedSearchQuery(event.target.value)}
                  />
                </label>
                <label className="tracked-topics-field">
                  Category
                  <select
                    aria-label="Archived category"
                    value={archivedCategory}
                    onChange={(event) => setArchivedCategory(event.target.value)}
                  >
                    <option value="all">All categories</option>
                    {archivedCategoryOptions.map((category) => (
                      <option key={category} value={category}>
                        {category}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="tracked-topics-field">
                  Sort by
                  <select
                    aria-label="Archived sort by"
                    value={archivedSortKey}
                    onChange={(event) => setArchivedSortKey(event.target.value as ArchivedTopicSortKey)}
                  >
                    <option value="default">Default order</option>
                    <option value="az">A-Z</option>
                    <option value="za">Z-A</option>
                  </select>
                </label>
              </div>
              <div className="tracked-topics-meta">
                <span className="muted tracked-topics-count">
                  {archivedCountLabel(visibleArchived.length, archived.length, archivedFiltersChanged)}
                </span>
                {archivedControlsChanged && (
                  <button type="button" className="button ghost" onClick={clearArchivedControls}>
                    Clear archived filters
                  </button>
                )}
              </div>
            </div>
            {visibleArchived.length > 0 ? (
              <div className="list">
                {visibleArchived.map((topic) => (
                  <div key={topic.id} className="list-item" style={{ cursor: "default" }}>
                    <div>
                      <div className="list-title">{topic.display_name}</div>
                      <div className="list-subtitle">{topic.category ?? "Uncategorized"}</div>
                    </div>
                    <div className="button-row">
                      <button className="button ghost" onClick={() => navigate(`/topics/${topic.id}`)}>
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
            ) : (
              <div className="tracked-topics-empty">
                <div>
                  <strong>No archived IPs match these filters.</strong>
                  <p className="muted" style={{ margin: "0.35rem 0 0" }}>
                    Try a broader search or clear the current controls.
                  </p>
                </div>
                <div className="button-row">
                  <button type="button" className="button ghost" onClick={clearArchivedControls}>
                    Clear archived filters
                  </button>
                </div>
              </div>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
