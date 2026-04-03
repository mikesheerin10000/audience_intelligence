import { useEffect, useRef, useState, type MutableRefObject } from "react";
import { Link, useNavigate } from "react-router-dom";

import CheckboxField from "../components/CheckboxField";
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

const EMPTY_TOPICS: TrackedTopic[] = [];

const BASE_TOPIC_COLUMNS = [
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
  const [archivedLoading, setArchivedLoading] = useState(false);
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
  const [unwatchingTopicId, setUnwatchingTopicId] = useState<number | null>(null);
  const [trackedBulkUpdating, setTrackedBulkUpdating] = useState(false);
  const [archivedBulkUpdating, setArchivedBulkUpdating] = useState(false);
  const [selectedTrackedTopicIds, setSelectedTrackedTopicIds] = useState<Set<number>>(() => new Set());
  const [selectedArchivedTopicIds, setSelectedArchivedTopicIds] = useState<Set<number>>(() => new Set());
  const rewatchingRef = useRef<number | null>(null);
  const pendingTrackedTopicIdsRef = useRef<Set<number>>(new Set());
  const pendingArchivedTopicIdsRef = useRef<Set<number>>(new Set());

  useEffect(() => {
    let cancelled = false;
    getJson<DashboardData>("/api/dashboard/summary")
      .then((payload) => {
        if (cancelled) return;
        setData(applyPendingWatchlistMutations(normalizeDashboardData(payload)));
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
    if (!summaryReady || error != null || data == null) {
      setArchivedLoading(false);
      return;
    }
    let cancelled = false;
    setArchivedError(false);
    setArchivedLoading(false);
    const timerId = window.setTimeout(() => {
      if (cancelled) return;
      setArchivedLoading(true);
      getJson<{ items: ArchivedTopic[] }>("/api/watchlist/archived")
        .then((response) => {
          if (!cancelled) setArchived(filterPendingIds(pendingArchivedTopicIdsRef, response.items, (topic) => topic.id));
        })
        .catch(() => {
          if (!cancelled) {
            setArchived([]);
            setArchivedError(true);
          }
        })
        .finally(() => {
          if (!cancelled) setArchivedLoading(false);
        });
    }, ARCHIVED_FETCH_DELAY_MS);

    return () => {
      cancelled = true;
      window.clearTimeout(timerId);
    };
  }, [data, error, refreshKey, summaryReady]);

  async function handleRewatch(topicId: number) {
    if (rewatchingRef.current !== null) return;
    rewatchingRef.current = topicId;
    setRewatching(topicId);
    try {
      await postJson(`/api/topics/${topicId}/watchlist`, { active: true });
      removeArchivedTopicsFromState([topicId]);
      setRefreshKey((current) => current + 1);
    } catch {
      setError("Failed to re-watch topic. Try again.");
    } finally {
      rewatchingRef.current = null;
      setRewatching(null);
    }
  }

  const topics = data?.topics ?? EMPTY_TOPICS;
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
  const selectedTrackedTopics = visibleTopics.filter((topic) => selectedTrackedTopicIds.has(topic.id));
  const selectedArchivedTopics = visibleArchived.filter((topic) => selectedArchivedTopicIds.has(topic.id));
  const allTrackedSelected =
    visibleTopics.length > 0 && visibleTopics.every((topic) => selectedTrackedTopicIds.has(topic.id));
  const allArchivedSelected =
    visibleArchived.length > 0 && visibleArchived.every((topic) => selectedArchivedTopicIds.has(topic.id));
  const trackedActionsBusy = trackedBulkUpdating || unwatchingTopicId !== null;

  function addPendingIds(ref: MutableRefObject<Set<number>>, ids: number[]) {
    ids.forEach((id) => ref.current.add(id));
  }

  function filterPendingIds<T>(
    ref: MutableRefObject<Set<number>>,
    items: T[],
    getId: (item: T) => number | null | undefined,
  ) {
    if (ref.current.size === 0) return items;
    const nextPending = new Set<number>();
    ref.current.forEach((id) => {
      if (items.some((item) => getId(item) === id)) nextPending.add(id);
    });
    ref.current = nextPending;
    if (nextPending.size === 0) return items;
    return items.filter((item) => {
      const id = getId(item);
      return id == null || !nextPending.has(id);
    });
  }

  function applyPendingWatchlistMutations(nextData: DashboardData) {
    const hiddenTopics = filterPendingIds(pendingTrackedTopicIdsRef, nextData.topics, (topic) => topic.id);
    if (pendingTrackedTopicIdsRef.current.size === 0) {
      return {
        ...nextData,
        topics: hiddenTopics,
      };
    }
    return {
      ...nextData,
      topics: hiddenTopics,
      portfolio_signals: nextData.portfolio_signals.filter(
        (signal) => signal.topic_id == null || !pendingTrackedTopicIdsRef.current.has(signal.topic_id),
      ),
    };
  }

  function removeTrackedTopicsFromState(topicIds: number[]) {
    if (topicIds.length === 0) return;
    addPendingIds(pendingTrackedTopicIdsRef, topicIds);
    setData((current) => {
      if (current == null) return current;
      return {
        ...current,
        topics: current.topics.filter((topic) => !topicIds.includes(topic.id)),
        portfolio_signals: current.portfolio_signals.filter(
          (signal) => signal.topic_id == null || !topicIds.includes(signal.topic_id),
        ),
      };
    });
  }

  function removeArchivedTopicsFromState(topicIds: number[]) {
    if (topicIds.length === 0) return;
    addPendingIds(pendingArchivedTopicIdsRef, topicIds);
    setArchived((current) => current.filter((topic) => !topicIds.includes(topic.id)));
  }

  useEffect(() => {
    const validIds = new Set(topics.map((topic) => topic.id));
    setSelectedTrackedTopicIds((current) => new Set([...current].filter((id) => validIds.has(id))));
  }, [topics]);

  useEffect(() => {
    const validIds = new Set(archived.map((topic) => topic.id));
    setSelectedArchivedTopicIds((current) => new Set([...current].filter((id) => validIds.has(id))));
  }, [archived]);

  async function removeTrackedTopics(topicIds: number[]) {
    await postJson("/api/watchlist/remove", { topic_ids: topicIds });
    removeTrackedTopicsFromState(topicIds);
    setRefreshKey((current) => current + 1);
  }

  const topicColumns = [
    {
      key: "select",
      header: "",
      align: "center" as const,
      render: (topic: TrackedTopic) => (
        <input
          type="checkbox"
          checked={selectedTrackedTopicIds.has(topic.id)}
          onChange={() => {
            setSelectedTrackedTopicIds((current) => {
              const next = new Set(current);
              if (next.has(topic.id)) next.delete(topic.id);
              else next.add(topic.id);
              return next;
            });
          }}
          onClick={(event) => event.stopPropagation()}
          aria-label={`Select topic ${topic.id}`}
        />
      ),
    },
    ...BASE_TOPIC_COLUMNS,
    {
      key: "actions",
      header: "",
      align: "right" as const,
      render: (topic: TrackedTopic) => (
        <button
          type="button"
          className="button ghost"
          style={{ fontSize: "0.75rem", padding: "0.3rem 0.55rem" }}
          onClick={async (event) => {
            event.stopPropagation();
            if (trackedActionsBusy) return;
            setUnwatchingTopicId(topic.id);
            try {
              setError(null);
              await removeTrackedTopics([topic.id]);
              setSelectedTrackedTopicIds((current) => {
                if (!current.has(topic.id)) return current;
                const next = new Set(current);
                next.delete(topic.id);
                return next;
              });
            } catch {
              setError("Failed to unwatch topic. Try again.");
            } finally {
              setUnwatchingTopicId(null);
            }
          }}
          onKeyDown={(event) => event.stopPropagation()}
          disabled={trackedActionsBusy}
          aria-label={`Unwatch ${topic.display_name}`}
        >
          {unwatchingTopicId === topic.id ? "Unwatching..." : "Unwatch"}
        </button>
      ),
    },
  ];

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

  async function handleBulkTrackedUnwatch() {
    if (selectedTrackedTopics.length === 0 || trackedActionsBusy) return;
    setTrackedBulkUpdating(true);
    try {
      setError(null);
      await removeTrackedTopics(selectedTrackedTopics.map((topic) => topic.id));
      setSelectedTrackedTopicIds(new Set());
    } catch {
      setError("Failed to unwatch selected topics. Try again.");
    } finally {
      setTrackedBulkUpdating(false);
    }
  }

  async function handleBulkArchivedRewatch() {
    if (selectedArchivedTopics.length === 0 || archivedBulkUpdating) return;
    setArchivedBulkUpdating(true);
    try {
      setError(null);
      const topicIds = selectedArchivedTopics.map((topic) => topic.id);
      await postJson("/api/watchlist/add", {
        topic_ids: topicIds,
      });
      removeArchivedTopicsFromState(topicIds);
      setSelectedArchivedTopicIds(new Set());
      setRefreshKey((current) => current + 1);
    } catch {
      setError("Failed to re-watch selected topics. Try again.");
    } finally {
      setArchivedBulkUpdating(false);
    }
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
              <CheckboxField
                className="toggle"
                aria-label="Only with Kindle BSR"
                checked={hasBsrOnly}
                onChange={(event) => setHasBsrOnly(event.target.checked)}
              >
                Only with Kindle BSR
              </CheckboxField>
              <CheckboxField
                className="toggle"
                aria-label="Updated in last 7 days"
                checked={recentOnly}
                onChange={(event) => setRecentOnly(event.target.checked)}
              >
                Updated in last 7 days
              </CheckboxField>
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
            {visibleTopics.length > 0 && (
              <div className="callout" style={{ margin: "0 0 0.75rem", padding: "0.7rem 0.9rem", gap: "0.5rem" }}>
                <div className="row-between" style={{ flexWrap: "wrap", gap: "0.6rem" }}>
                  <div style={{ display: "inline-flex", alignItems: "center", gap: "0.7rem", flexWrap: "wrap" }}>
                    <label style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem", fontSize: "0.85rem" }}>
                      <input
                        type="checkbox"
                        checked={allTrackedSelected}
                        onChange={(event) => {
                          const checked = event.target.checked;
                          setSelectedTrackedTopicIds((current) => {
                            const next = new Set(current);
                            visibleTopics.forEach((topic) => {
                              if (checked) next.add(topic.id);
                              else next.delete(topic.id);
                            });
                            return next;
                          });
                        }}
                      />
                      Select visible
                    </label>
                    <span className="muted" style={{ fontSize: "0.85rem" }}>
                      {selectedTrackedTopics.length} selected
                    </span>
                  </div>
                  <div className="button-row" style={{ flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="button ghost"
                      onClick={handleBulkTrackedUnwatch}
                      disabled={selectedTrackedTopics.length === 0 || trackedActionsBusy}
                    >
                      {trackedBulkUpdating ? "Applying..." : "Unwatch selected"}
                    </button>
                    <button
                      type="button"
                      className="button ghost"
                      onClick={() => setSelectedTrackedTopicIds(new Set())}
                      disabled={selectedTrackedTopics.length === 0 || trackedActionsBusy}
                    >
                      Clear
                    </button>
                  </div>
                </div>
              </div>
            )}
            {visibleTopics.length > 0 ? (
              <DataTable
                columns={topicColumns}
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

      {(archivedLoading || archivedError || archived.length > 0) && (
        <section style={{ marginTop: "1rem" }}>
          <h2 className="section-title">Archived IPs</h2>
          <div className="card" aria-busy={archivedLoading}>
            <p className="muted" style={{ marginBottom: "0.75rem" }}>
              Previously tracked IPs. Re-watch to resume monitoring.
            </p>
            {archivedLoading && (
              <div
                className="callout"
                role="status"
                aria-live="polite"
                aria-atomic="true"
                style={{ marginBottom: "0.75rem", gap: "0.35rem" }}
              >
                <strong>Loading archived IPs...</strong>
                <span className="muted">This section loads on demand after the main watchlist is ready.</span>
              </div>
            )}
            {archivedError && !archivedLoading && (
              <p className="muted" style={{ marginBottom: "0.75rem", fontSize: "0.85rem" }}>
                Could not load archived IPs.
              </p>
            )}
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
                    disabled={archivedLoading}
                  />
                </label>
                <label className="tracked-topics-field">
                  Category
                  <select
                    aria-label="Archived category"
                    value={archivedCategory}
                    onChange={(event) => setArchivedCategory(event.target.value)}
                    disabled={archivedLoading}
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
                    disabled={archivedLoading}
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
                  <button type="button" className="button ghost" onClick={clearArchivedControls} disabled={archivedLoading}>
                    Clear archived filters
                  </button>
                )}
              </div>
            </div>
            {!archivedLoading && visibleArchived.length > 0 && (
              <div className="callout" style={{ marginBottom: "0.75rem", padding: "0.7rem 0.9rem", gap: "0.5rem" }}>
                <div className="row-between" style={{ flexWrap: "wrap", gap: "0.6rem" }}>
                  <div style={{ display: "inline-flex", alignItems: "center", gap: "0.7rem", flexWrap: "wrap" }}>
                    <label style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem", fontSize: "0.85rem" }}>
                      <input
                        type="checkbox"
                        checked={allArchivedSelected}
                        onChange={(event) => {
                          const checked = event.target.checked;
                          setSelectedArchivedTopicIds((current) => {
                            const next = new Set(current);
                            visibleArchived.forEach((topic) => {
                              if (checked) next.add(topic.id);
                              else next.delete(topic.id);
                            });
                            return next;
                          });
                        }}
                      />
                      Select visible
                    </label>
                    <span className="muted" style={{ fontSize: "0.85rem" }}>
                      {selectedArchivedTopics.length} selected
                    </span>
                  </div>
                  <div className="button-row" style={{ flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="button"
                      onClick={handleBulkArchivedRewatch}
                      disabled={selectedArchivedTopics.length === 0 || archivedBulkUpdating}
                    >
                      {archivedBulkUpdating ? "Applying..." : "Re-watch selected"}
                    </button>
                    <button
                      type="button"
                      className="button ghost"
                      onClick={() => setSelectedArchivedTopicIds(new Set())}
                      disabled={selectedArchivedTopics.length === 0 || archivedBulkUpdating}
                    >
                      Clear
                    </button>
                  </div>
                </div>
              </div>
            )}
            {!archivedLoading && visibleArchived.length > 0 ? (
              <div className="list">
                {visibleArchived.map((topic) => (
                  <div key={topic.id} className="list-item" style={{ cursor: "default" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
                      <input
                        type="checkbox"
                        checked={selectedArchivedTopicIds.has(topic.id)}
                        onChange={() => {
                          setSelectedArchivedTopicIds((current) => {
                            const next = new Set(current);
                            if (next.has(topic.id)) next.delete(topic.id);
                            else next.add(topic.id);
                            return next;
                          });
                        }}
                        aria-label={`Select archived topic ${topic.id}`}
                      />
                      <div>
                      <div className="list-title">{topic.display_name}</div>
                      <div className="list-subtitle">{topic.category ?? "Uncategorized"}</div>
                      </div>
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
