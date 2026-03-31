import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { getJson, postJson } from "../lib/api";
import type { AgentFinding } from "../lib/types";
import PageHeader from "../components/PageHeader";
import ScoreBar from "../components/ScoreBar";
import DataTable from "../components/DataTable";
import AgentFindingsCard from "../components/AgentFindingsCard";
import { SkeletonCard } from "../components/Skeleton";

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
  asin?: string | null;
  group_ids?: number[] | null;
  book_title?: string | null;
  signal_level?: string;
  current_val?: number;
  prior_val?: number;
  ratio?: number;
};

type DashboardData = {
  topics: TrackedTopic[];
  portfolio_signals: WhatsNewItem[];
  new_discoveries: WhatsNewItem[];
  new_alert_count: number;
  agent_findings: AgentFinding[];
  review_queue: AgentFinding[];
  high_alert_count: number;
  review_alert_count: number;
  summary_line: string;
};

function normalizeDashboardData(
  payload: Partial<DashboardData> | null | undefined,
): DashboardData {
  return {
    topics: payload?.topics ?? [],
    portfolio_signals: payload?.portfolio_signals ?? [],
    new_discoveries: payload?.new_discoveries ?? [],
    new_alert_count: payload?.new_alert_count ?? 0,
    agent_findings: payload?.agent_findings ?? [],
    review_queue: payload?.review_queue ?? [],
    high_alert_count: payload?.high_alert_count ?? 0,
    review_alert_count: payload?.review_alert_count ?? 0,
    summary_line: payload?.summary_line ?? "",
  };
}

type DashboardWebIntelRefreshResponse = {
  items: Array<{
    alert_id: number;
    status: string;
    web_intel_summary: string | null;
  }>;
};

type TopicSortKey = "score" | "momentum" | "updated" | "sources" | "alphabetical";
type ArchivedTopicSortKey = "default" | "az" | "za";
type FindingSortKey = "score" | "newest" | "oldest";
type ArchivedTopic = {
  id: number;
  display_name: string;
  category: string | null;
};

const DEFAULT_TOPIC_SORT: TopicSortKey = "score";
const RECENTLY_UPDATED_DAYS = 7;
const ADVANCED_TRACKED_FILTERS_ID = "tracked-topics-advanced-filters";
const ARCHIVED_FETCH_DELAY_MS = 250;
const FINDINGS_PAGE_SIZE = 10;

type FindingsPaginationProps = {
  currentPage: number;
  totalPages: number;
  itemCount: number;
  pageSize: number;
  sectionLabel: string;
  onPageChange: (page: number) => void;
};

function momentumColorVar(momentum: string): string {
  if (momentum.startsWith("Surging")) return "var(--momentum-surging)";
  if (momentum.startsWith("Accelerating")) return "var(--momentum-accelerating)";
  if (momentum.startsWith("Heating")) return "var(--momentum-heating)";
  if (momentum.startsWith("Growing")) return "var(--momentum-growing)";
  if (momentum === "Steady") return "var(--momentum-steady)";
  if (momentum.startsWith("Cooling")) return "var(--momentum-cooling)";
  if (momentum.startsWith("Declining")) return "var(--momentum-declining)";
  return "var(--ink-muted)";
}

function sourceDotColor(count: number): string {
  if (count >= 5) return "var(--sources-good)";
  if (count >= 3) return "var(--sources-mid)";
  return "var(--sources-low)";
}

function discoveryHref(item: WhatsNewItem): string | null {
  if (item.topic_id) return `/topics/${item.topic_id}`;
  if (item.asin) return `/book/${item.asin}`;
  if (item.source === "tiktok_book") {
    const title = item.book_title || item.display_name;
    if (!title) return null;
    const params = new URLSearchParams();
    params.set("book_title", title);
    params.set("source", "dashboard");
    params.set("view", "discoveries");
    (item.group_ids ?? []).forEach((groupId) => {
      params.append("group_id", String(groupId));
    });
    return `/tiktok?${params.toString()}`;
  }
  return null;
}

function categoryLabel(topic: TrackedTopic): string {
  return topic.category || topic.subcategory || "Uncategorized";
}

function topicSearchText(topic: TrackedTopic): string {
  return [topic.display_name, topic.category, topic.subcategory]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

function parseTopicDate(value: string | null): Date | null {
  if (!value) return null;
  const dateOnlyMatch = value.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (dateOnlyMatch) {
    const [, year, month, day] = dateOnlyMatch;
    return new Date(Number(year), Number(month) - 1, Number(day));
  }

  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return null;
  return parsed;
}

function toTimestamp(value: string | null): number {
  const parsed = parseTopicDate(value);
  return parsed ? parsed.getTime() : Number.NEGATIVE_INFINITY;
}

function compareNumbersDesc(a: number | null | undefined, b: number | null | undefined): number {
  const left = a ?? Number.NEGATIVE_INFINITY;
  const right = b ?? Number.NEGATIVE_INFINITY;
  return right - left;
}

function compareTopics(a: TrackedTopic, b: TrackedTopic, sortKey: TopicSortKey): number {
  if (sortKey === "alphabetical") {
    return a.display_name.localeCompare(b.display_name);
  }

  if (sortKey === "momentum") {
    return (
      compareNumbersDesc(a.score_change_pct, b.score_change_pct) ||
      compareNumbersDesc(a.composite_score, b.composite_score) ||
      a.display_name.localeCompare(b.display_name)
    );
  }

  if (sortKey === "updated") {
    return (
      compareNumbersDesc(toTimestamp(a.last_updated), toTimestamp(b.last_updated)) ||
      compareNumbersDesc(a.composite_score, b.composite_score) ||
      a.display_name.localeCompare(b.display_name)
    );
  }

  if (sortKey === "sources") {
    return (
      compareNumbersDesc(a.active_sources, b.active_sources) ||
      compareNumbersDesc(a.composite_score, b.composite_score) ||
      a.display_name.localeCompare(b.display_name)
    );
  }

  return (
    compareNumbersDesc(a.composite_score, b.composite_score) ||
    compareNumbersDesc(a.score_change_pct, b.score_change_pct) ||
    a.display_name.localeCompare(b.display_name)
  );
}

function wasUpdatedRecently(value: string | null): boolean {
  const parsed = parseTopicDate(value);
  if (!parsed) return false;
  const cutoff = new Date();
  cutoff.setDate(cutoff.getDate() - RECENTLY_UPDATED_DAYS);
  cutoff.setHours(0, 0, 0, 0);
  return parsed.getTime() >= cutoff.getTime();
}

function topicCountLabel(visibleCount: number, totalCount: number, filtered: boolean): string {
  const suffix = totalCount === 1 ? "IP" : "IPs";
  if (!filtered) return `${totalCount} ${suffix}`;
  return `${visibleCount} of ${totalCount} ${suffix}`;
}

function archivedSearchText(topic: ArchivedTopic): string {
  return [topic.display_name, topic.category]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

function compareArchivedTopics(a: ArchivedTopic, b: ArchivedTopic, sortKey: ArchivedTopicSortKey): number {
  if (sortKey === "az") {
    return a.display_name.localeCompare(b.display_name);
  }

  if (sortKey === "za") {
    return b.display_name.localeCompare(a.display_name);
  }

  return 0;
}

function archivedCountLabel(visibleCount: number, totalCount: number, filtered: boolean): string {
  const suffix = totalCount === 1 ? "archived IP" : "archived IPs";
  if (!filtered) return `${totalCount} ${suffix}`;
  return `${visibleCount} of ${totalCount} ${suffix}`;
}

function compareFindings(a: AgentFinding, b: AgentFinding, sortKey: FindingSortKey): number {
  if (sortKey === "newest") {
    return (
      compareNumbersDesc(toTimestamp(a.detected_date), toTimestamp(b.detected_date)) ||
      compareNumbersDesc(a.corroboration_score, b.corroboration_score) ||
      a.subject_title.localeCompare(b.subject_title)
    );
  }

  if (sortKey === "oldest") {
    return (
      compareNumbersDesc(toTimestamp(b.detected_date), toTimestamp(a.detected_date)) ||
      compareNumbersDesc(a.corroboration_score, b.corroboration_score) ||
      a.subject_title.localeCompare(b.subject_title)
    );
  }

  return (
    compareNumbersDesc(a.corroboration_score, b.corroboration_score) ||
    compareNumbersDesc(toTimestamp(a.detected_date), toTimestamp(b.detected_date)) ||
    a.subject_title.localeCompare(b.subject_title)
  );
}

function paginationPages(currentPage: number, totalPages: number): Array<number | "..."> {
  if (totalPages <= 7) {
    return Array.from({ length: totalPages }, (_, index) => index + 1);
  }

  const pages: Array<number | "..."> = [1];
  if (currentPage > 3) pages.push("...");
  for (
    let page = Math.max(2, currentPage - 1);
    page <= Math.min(totalPages - 1, currentPage + 1);
    page += 1
  ) {
    pages.push(page);
  }
  if (currentPage < totalPages - 2) pages.push("...");
  pages.push(totalPages);
  return pages;
}

function FindingsPagination({
  currentPage,
  totalPages,
  itemCount,
  pageSize,
  sectionLabel,
  onPageChange,
}: FindingsPaginationProps) {
  if (totalPages <= 1) return null;

  const start = itemCount > 0 ? (currentPage - 1) * pageSize + 1 : 0;
  const end = Math.min(currentPage * pageSize, itemCount);
  const goToInputName = `${sectionLabel.toLowerCase().replace(/\s+/g, "-")}-page`;

  return (
    <div style={{ marginTop: "0.6rem", display: "grid", gap: "0.5rem" }}>
      <span className="muted" style={{ fontSize: "0.8rem" }}>
        Showing {start}-{end} of {itemCount}
      </span>
      <nav
        aria-label={`${sectionLabel} pagination`}
        style={{ display: "flex", alignItems: "center", gap: "0.35rem", flexWrap: "wrap" }}
      >
        <button
          type="button"
          className="button ghost"
          disabled={currentPage <= 1}
          onClick={() => onPageChange(1)}
          title="First page"
          aria-label={`First ${sectionLabel} page`}
        >
          &laquo;
        </button>
        <button
          type="button"
          className="button ghost"
          disabled={currentPage <= 1}
          onClick={() => onPageChange(currentPage - 1)}
          aria-label={`Previous ${sectionLabel} page`}
        >
          Prev
        </button>
        {paginationPages(currentPage, totalPages).map((page, index) =>
          page === "..." ? (
            <span key={`ellipsis-${sectionLabel}-${index}`} className="muted" style={{ padding: "0 0.15rem" }}>
              &hellip;
            </span>
          ) : (
            <button
              key={page}
              type="button"
              className={`button ghost${page === currentPage ? " active" : ""}`}
              style={{
                minWidth: "2rem",
                fontWeight: page === currentPage ? 700 : 400,
                textDecoration: page === currentPage ? "underline" : "none",
              }}
              aria-current={page === currentPage ? "page" : undefined}
              aria-label={`Page ${page}`}
              onClick={() => onPageChange(page)}
            >
              {page}
            </button>
          ),
        )}
        <button
          type="button"
          className="button ghost"
          disabled={currentPage >= totalPages}
          onClick={() => onPageChange(currentPage + 1)}
          aria-label={`Next ${sectionLabel} page`}
        >
          Next
        </button>
        <button
          type="button"
          className="button ghost"
          disabled={currentPage >= totalPages}
          onClick={() => onPageChange(totalPages)}
          title="Last page"
          aria-label={`Last ${sectionLabel} page`}
        >
          &raquo;
        </button>
        <form
          style={{ display: "inline-flex", alignItems: "center", gap: "0.3rem", marginLeft: "0.5rem" }}
          onSubmit={(event) => {
            event.preventDefault();
            const input = event.currentTarget.elements.namedItem(goToInputName);
            if (!(input instanceof HTMLInputElement)) return;
            const nextPage = parseInt(input.value, 10);
            if (Number.isNaN(nextPage) || nextPage < 1 || nextPage > totalPages) return;
            onPageChange(nextPage);
            input.value = "";
          }}
        >
          <input
            name={goToInputName}
            type="number"
            min={1}
            max={totalPages}
            placeholder={`${currentPage}`}
            aria-label={`${sectionLabel} page number`}
            style={{ width: "3.5rem", fontSize: "0.85rem", textAlign: "center" }}
          />
          <button
            type="submit"
            className="button ghost"
            style={{ fontSize: "0.8rem" }}
            aria-label={`Go to ${sectionLabel} page`}
          >
            Go
          </button>
        </form>
      </nav>
    </div>
  );
}

function supportsDashboardWebIntel(finding: AgentFinding): boolean {
  return finding.source === "kindle" || finding.source === "tiktok_book";
}

const TOPIC_COLUMNS = [
  {
    key: "name",
    header: "IP",
    render: (t: TrackedTopic) => (
      <span style={{ color: "var(--accent)", fontWeight: 600 }}>
        {t.display_name}
      </span>
    ),
  },
  {
    key: "category",
    header: "Category",
    render: (t: TrackedTopic) => (
      <span className="chip muted" style={{ fontSize: "0.7rem" }}>
        {t.category || t.subcategory || "--"}
      </span>
    ),
  },
  {
    key: "score",
    header: "Composite Score",
    align: "center" as const,
    render: (t: TrackedTopic) => <ScoreBar score={t.composite_score} />,
  },
  {
    key: "momentum",
    header: "Momentum",
    align: "center" as const,
    render: (t: TrackedTopic) => (
      <span className="momentum-label" style={{ color: momentumColorVar(t.momentum) }}>
        {t.momentum}
      </span>
    ),
  },
  {
    key: "bsr",
    header: "Kindle BSR",
    align: "center" as const,
    render: (t: TrackedTopic) =>
      t.best_bsr ? (
        <span title={t.bsr_label} style={{ fontSize: "0.8rem" }}>
          #{Math.round(t.best_bsr).toLocaleString()}
        </span>
      ) : (
        <span className="muted">--</span>
      ),
  },
  {
    key: "sources",
    header: "Sources",
    align: "center" as const,
    render: (t: TrackedTopic) =>
      t.active_sources > 0 ? (
        <span style={{ display: "inline-flex", alignItems: "center", gap: "0.3rem", fontSize: "0.8rem" }}>
          <span className="source-dot" style={{ background: sourceDotColor(t.active_sources) }} />
          {t.active_sources}
        </span>
      ) : (
        <span className="muted" style={{ fontSize: "0.8rem" }}>0</span>
      ),
  },
  {
    key: "updated",
    header: "Updated",
    align: "right" as const,
    render: (t: TrackedTopic) => (
      <span className="muted" style={{ fontSize: "0.8rem" }}>
        {t.last_updated || "--"}
      </span>
    ),
  },
];

export default function Home() {
  const navigate = useNavigate();
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [summaryReady, setSummaryReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [archived, setArchived] = useState<ArchivedTopic[]>([]);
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
  const [pendingWebIntelIds, setPendingWebIntelIds] = useState<number[]>([]);
  const [agentFindingsSortKey, setAgentFindingsSortKey] = useState<FindingSortKey>("score");
  const [reviewQueueSortKey, setReviewQueueSortKey] = useState<FindingSortKey>("score");
  const [agentFindingsPage, setAgentFindingsPage] = useState(1);
  const [reviewQueuePage, setReviewQueuePage] = useState(1);
  const requestedWebIntelIdsRef = useRef<Set<number>>(new Set());

  useEffect(() => {
    let cancelled = false;
    setSummaryReady(false);
    requestedWebIntelIdsRef.current = new Set();
    setPendingWebIntelIds([]);
    setAgentFindingsPage(1);
    setReviewQueuePage(1);
    getJson<DashboardData>("/api/dashboard/summary")
      .then((d) => {
        if (cancelled) return;
        setData(normalizeDashboardData(d));
        setError(null);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e.message);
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

  const [archivedError, setArchivedError] = useState(false);
  useEffect(() => {
    if (!summaryReady || error != null || data == null) return;
    let cancelled = false;
    setArchivedError(false);
    const timerId = window.setTimeout(() => {
      getJson<{ items: typeof archived }>("/api/watchlist/archived")
        .then((resp) => {
          if (!cancelled) setArchived(resp.items);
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

  useEffect(() => {
    if (!summaryReady || error != null || data == null) return;

    const candidates = [...(data.agent_findings ?? []), ...(data.review_queue ?? [])].filter(
      (finding) =>
        supportsDashboardWebIntel(finding)
        && !finding.web_intel_summary
        && !requestedWebIntelIdsRef.current.has(finding.id),
    );
    if (candidates.length === 0) return;

    const alertIds = candidates.map((finding) => finding.id);
    for (const alertId of alertIds) {
      requestedWebIntelIdsRef.current.add(alertId);
    }
    setPendingWebIntelIds((prev) => Array.from(new Set([...prev, ...alertIds])));

    let cancelled = false;
    postJson<DashboardWebIntelRefreshResponse>("/api/dashboard/findings/web-intel", {
      alert_ids: alertIds,
    })
      .then((resp) => {
        if (cancelled) return;
        const summaryById = new Map(
          resp.items.map((item) => [item.alert_id, item.web_intel_summary]),
        );
        setData((prev) => {
          if (!prev) return prev;
          const mergeFinding = (finding: AgentFinding): AgentFinding => {
            if (!summaryById.has(finding.id)) return finding;
            const summary = summaryById.get(finding.id);
            return {
              ...finding,
              web_intel_summary: summary,
            };
          };
          return {
            ...prev,
            agent_findings: prev.agent_findings.map(mergeFinding),
            review_queue: prev.review_queue.map(mergeFinding),
          };
        });
      })
      .catch(() => {})
      .finally(() => {
        if (cancelled) return;
        setPendingWebIntelIds((prev) => prev.filter((id) => !alertIds.includes(id)));
      });

    return () => {
      cancelled = true;
    };
  }, [data, error, summaryReady]);

  const [rewatching, setRewatching] = useState<number | null>(null);
  const rewatchingRef = useRef<number | null>(null);

  const handleRewatch = useCallback(async (topicId: number) => {
    if (rewatchingRef.current !== null) return;
    rewatchingRef.current = topicId;
    setRewatching(topicId);
    try {
      await postJson(`/api/topics/${topicId}/watchlist`, { active: true });
      setRefreshKey((k) => k + 1);
    } catch {
      setError("Failed to re-watch topic. Try again.");
    } finally {
      rewatchingRef.current = null;
      setRewatching(null);
    }
  }, []);

  const agentFindings = data?.agent_findings ?? [];
  const reviewQueue = data?.review_queue ?? [];
  const sortedAgentFindings = [...agentFindings].sort((a, b) =>
    compareFindings(a, b, agentFindingsSortKey),
  );
  const sortedReviewQueue = [...reviewQueue].sort((a, b) =>
    compareFindings(a, b, reviewQueueSortKey),
  );
  const agentFindingsTotalPages = Math.max(
    1,
    Math.ceil(sortedAgentFindings.length / FINDINGS_PAGE_SIZE),
  );
  const reviewQueueTotalPages = Math.max(
    1,
    Math.ceil(sortedReviewQueue.length / FINDINGS_PAGE_SIZE),
  );
  const visibleAgentFindings = sortedAgentFindings.slice(
    (agentFindingsPage - 1) * FINDINGS_PAGE_SIZE,
    agentFindingsPage * FINDINGS_PAGE_SIZE,
  );
  const visibleReviewQueue = sortedReviewQueue.slice(
    (reviewQueuePage - 1) * FINDINGS_PAGE_SIZE,
    reviewQueuePage * FINDINGS_PAGE_SIZE,
  );

  useEffect(() => {
    setAgentFindingsPage((current) => Math.min(current, agentFindingsTotalPages));
  }, [agentFindingsTotalPages]);

  useEffect(() => {
    setReviewQueuePage((current) => Math.min(current, reviewQueueTotalPages));
  }, [reviewQueueTotalPages]);

  if (loading) {
    return (
      <div className="page">
        <PageHeader title="Dashboard" subtitle="Loading dashboard..." />
        <div className="grid grid-4">
          <SkeletonCard count={4} />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="page">
        <PageHeader title="Dashboard" />
        <div className="callout error">
          <strong>Could not load dashboard.</strong>
          <span>{error}</span>
        </div>
      </div>
    );
  }

  const topics = data?.topics ?? [];
  const portfolio = data?.portfolio_signals ?? [];
  const discoveries = data?.new_discoveries ?? [];
  const bookLinkState = { returnTo: "/", returnLabel: "Dashboard" };
  const normalizedSearchQuery = searchQuery.trim().toLowerCase();
  const categoryOptions = Array.from(new Set(topics.map(categoryLabel))).sort((a, b) => a.localeCompare(b));
  const hasAdvancedFilters = hasBsrOnly || recentOnly || minSources !== "0";
  const topicFiltersChanged =
    normalizedSearchQuery.length > 0 ||
    selectedCategory !== "all" ||
    hasAdvancedFilters;
  const topicControlsChanged =
    topicFiltersChanged ||
    topicSortKey !== DEFAULT_TOPIC_SORT;
  const visibleTopics = topics
    .filter((topic) => {
      if (normalizedSearchQuery && !topicSearchText(topic).includes(normalizedSearchQuery)) return false;
      if (selectedCategory !== "all" && categoryLabel(topic) !== selectedCategory) return false;
      if (hasBsrOnly && topic.best_bsr == null) return false;
      if (recentOnly && !wasUpdatedRecently(topic.last_updated)) return false;
      if (Number(minSources) > 0 && topic.active_sources < Number(minSources)) return false;
      return true;
    })
    .sort((a, b) => compareTopics(a, b, topicSortKey));
  const normalizedArchivedSearchQuery = archivedSearchQuery.trim().toLowerCase();
  const archivedCategoryOptions = Array.from(
    new Set(archived.map((topic) => topic.category || "Uncategorized")),
  ).sort((a, b) => a.localeCompare(b));
  const archivedFiltersChanged =
    normalizedArchivedSearchQuery.length > 0 ||
    archivedCategory !== "all";
  const archivedControlsChanged =
    archivedFiltersChanged ||
    archivedSortKey !== "default";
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
    .sort((a, b) => compareArchivedTopics(a, b, archivedSortKey));
  const hasKindleReviewQueue = reviewQueue.some((finding) => finding.source === "kindle");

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

  return (
    <div className="page">
      <PageHeader title="Dashboard" subtitle={data?.summary_line} />

      <div
        className="card"
        style={{
          padding: "0.85rem 1rem",
          marginBottom: "1rem",
          background: "var(--bg-highlight, rgba(37, 99, 235, 0.04))",
          borderLeft: "3px solid var(--accent, #2563eb)",
        }}
      >
        <p className="muted" style={{ margin: 0, fontSize: "0.85rem", lineHeight: 1.6 }}>
          Agent Findings are books or IP the agent detected from strong Kindle or TikTok signals
          and corroborated across other sources. The strongest findings can be auto-promoted into
          your tracked portfolio. <strong>AI Brief</strong> summarizes the full corroboration
          picture. <strong>Web Intelligence</strong> is the web-research slice only.{" "}
          <strong>Heating up</strong> and <strong>cooling off</strong> compare each tracked IP&apos;s
          composite score with roughly a week ago; cooling off means a tracked IP&apos;s composite
          score is down at least 20% vs roughly a week ago.{" "}
          <Link to="/about-the-data#dashboard-signals">About the Data</Link>
        </p>
      </div>

      {summaryReady && (
        <section>
          <h2 className="section-title">Agent Findings</h2>
          {agentFindings.length > 0 && (
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: "0.75rem",
                flexWrap: "wrap",
                marginBottom: "0.65rem",
              }}
            >
              <span className="muted" style={{ fontSize: "0.8rem" }}>
                {agentFindings.length} findings
              </span>
              <label
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "0.45rem",
                  fontSize: "0.85rem",
                }}
              >
                Sort
                <select
                  aria-label="Sort Agent Findings by"
                  value={agentFindingsSortKey}
                  onChange={(event) => {
                    setAgentFindingsSortKey(event.target.value as FindingSortKey);
                    setAgentFindingsPage(1);
                  }}
                >
                  <option value="score">Best score</option>
                  <option value="newest">Newest</option>
                  <option value="oldest">Oldest</option>
                </select>
              </label>
            </div>
          )}
          {agentFindings.length > 0 ? (
            <div className="alert-list" style={{ gap: "0.5rem" }}>
              {visibleAgentFindings.map((finding) => (
                <AgentFindingsCard
                  key={finding.id}
                  finding={finding}
                  webIntelLoading={pendingWebIntelIds.includes(finding.id)}
                />
              ))}
            </div>
          ) : (
            <div className="card" style={{ padding: "1rem 1.2rem", opacity: 0.85 }}>
              <p className="muted" style={{ margin: 0, fontSize: "0.85rem" }}>
                No high-confidence signals detected in the last 30 days.
                The agent detects spiking books from Kindle BSR and TikTok,
                then corroborates each across Google Trends, Reddit, Kindle,
                and web/news signals. High-confidence alerts that remain in the
                discovery queue appear here automatically.
              </p>
            </div>
          )}
          <FindingsPagination
            currentPage={agentFindingsPage}
            totalPages={agentFindingsTotalPages}
            itemCount={sortedAgentFindings.length}
            pageSize={FINDINGS_PAGE_SIZE}
            sectionLabel="Agent Findings"
            onPageChange={setAgentFindingsPage}
          />
        </section>
      )}

      {summaryReady && reviewQueue.length > 0 && (
        <section>
          <h2 className="section-title">Review Queue</h2>
          <p className="muted" style={{ margin: "0 0 0.5rem", fontSize: "0.85rem" }}>
            Strong originating signals that have some corroboration, but still need manual review before promotion.
          </p>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "0.75rem",
              flexWrap: "wrap",
              marginBottom: "0.65rem",
            }}
          >
            <span className="muted" style={{ fontSize: "0.8rem" }}>
              {reviewQueue.length} findings
            </span>
            <label
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "0.45rem",
                fontSize: "0.85rem",
              }}
            >
              Sort
              <select
                aria-label="Sort Review Queue by"
                value={reviewQueueSortKey}
                onChange={(event) => {
                  setReviewQueueSortKey(event.target.value as FindingSortKey);
                  setReviewQueuePage(1);
                }}
              >
                <option value="score">Best score</option>
                <option value="newest">Newest</option>
                <option value="oldest">Oldest</option>
              </select>
            </label>
          </div>
          <div className="alert-list" style={{ gap: "0.5rem" }}>
            {visibleReviewQueue.map((finding) => (
              <AgentFindingsCard
                key={finding.id}
                finding={finding}
                webIntelLoading={pendingWebIntelIds.includes(finding.id)}
              />
            ))}
          </div>
          <FindingsPagination
            currentPage={reviewQueuePage}
            totalPages={reviewQueueTotalPages}
            itemCount={sortedReviewQueue.length}
            pageSize={FINDINGS_PAGE_SIZE}
            sectionLabel="Review Queue"
            onPageChange={setReviewQueuePage}
          />
          {hasKindleReviewQueue && (
            <Link
              to="/kindle?triage_status=medium"
              className="muted"
              style={{ fontSize: "0.8rem", display: "inline-block", marginTop: "0.4rem" }}
            >
              View all in Kindle alerts
            </Link>
          )}
        </section>
      )}

      {portfolio.length > 0 && (
        <section>
          <h2 className="section-title">Portfolio Signals</h2>
          <div className="alert-list" style={{ gap: "0.4rem" }}>
            {portfolio.map((item, i) => (
              <div
                key={i}
                className={`alert-card ${signalClass(item.signal_level)}`}
                style={{ padding: "0.6rem 1rem" }}
              >
                <span style={{ fontSize: "0.9rem", display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap", minWidth: 0 }}>
                  <span className="chip muted" style={{ fontSize: "0.65rem", flexShrink: 0 }}>
                    {item.source.replace(/_/g, " ").toUpperCase()}
                  </span>
                  {item.topic_id ? (
                    <Link to={`/topics/${item.topic_id}`} style={{ color: "inherit", textDecoration: "none", fontWeight: 600 }}>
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

      {discoveries.length > 0 && (
        <section>
          <h2 className="section-title">New Discoveries</h2>
          <div className="alert-list" style={{ gap: "0.4rem" }}>
            {discoveries.map((item, i) => {
              const href = discoveryHref(item);
              return (
                <div
                  key={i}
                  className={`alert-card ${signalClass(item.signal_level)}`}
                  style={{ padding: "0.6rem 1rem" }}
                >
                  <span style={{ fontSize: "0.9rem", display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap", minWidth: 0 }}>
                    <span className="chip muted" style={{ fontSize: "0.65rem", flexShrink: 0 }}>
                      {item.source.replace(/_/g, " ").toUpperCase()}
                    </span>
                    {href ? (
                      <Link
                        to={href}
                        state={item.topic_id ? undefined : bookLinkState}
                        style={{ color: "inherit", textDecoration: "none", fontWeight: 600 }}
                      >
                        {item.headline}
                      </Link>
                    ) : (
                      item.headline
                    )}
                    {item.signal_level && (
                      <span className="muted" style={{ fontSize: "0.75rem", fontStyle: "italic" }}>
                        {item.signal_level} ({discoveryTooltip(item.signal_level)})
                      </span>
                    )}
                  </span>
                </div>
              );
            })}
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
            <Link to="/kindle" className="button">Kindle Discovery</Link>
            <Link to="/tiktok" className="button ghost">TikTok Discovery</Link>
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
                  onChange={(e) => setSearchQuery(e.target.value)}
                />
              </label>
              <label className="tracked-topics-field">
                Category
                <select
                  aria-label="Category"
                  value={selectedCategory}
                  onChange={(e) => setSelectedCategory(e.target.value)}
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
                  onChange={(e) => setTopicSortKey(e.target.value as TopicSortKey)}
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
                <button
                  type="button"
                  className="button ghost"
                  onClick={clearTopicControls}
                >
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
                  onChange={(e) => setHasBsrOnly(e.target.checked)}
                />
                Only with Kindle BSR
              </label>
              <label className="toggle">
                <input
                  aria-label={`Updated in last ${RECENTLY_UPDATED_DAYS} days`}
                  type="checkbox"
                  checked={recentOnly}
                  onChange={(e) => setRecentOnly(e.target.checked)}
                />
                Updated in last {RECENTLY_UPDATED_DAYS} days
              </label>
              <label className="tracked-topics-field">
                Minimum sources
                <select
                  aria-label="Minimum active sources"
                  value={minSources}
                  onChange={(e) => setMinSources(e.target.value)}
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
                rowKey={(t) => t.id}
                onRowClick={(t) => navigate(`/topics/${t.id}`)}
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
                  <button
                    type="button"
                    className="button ghost"
                    onClick={clearTopicControls}
                  >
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
                    onChange={(e) => setArchivedSearchQuery(e.target.value)}
                  />
                </label>
                <label className="tracked-topics-field">
                  Category
                  <select
                    aria-label="Archived category"
                    value={archivedCategory}
                    onChange={(e) => setArchivedCategory(e.target.value)}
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
                    onChange={(e) => setArchivedSortKey(e.target.value as ArchivedTopicSortKey)}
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
                  <button
                    type="button"
                    className="button ghost"
                    onClick={clearArchivedControls}
                  >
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
            ) : (
              <div className="tracked-topics-empty">
                <div>
                  <strong>No archived IPs match these filters.</strong>
                  <p className="muted" style={{ margin: "0.35rem 0 0" }}>
                    Try a broader search or clear the current controls.
                  </p>
                </div>
                <div className="button-row">
                  <button
                    type="button"
                    className="button ghost"
                    onClick={clearArchivedControls}
                  >
                    Clear archived filters
                  </button>
                </div>
              </div>
            )}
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
        </div>
      </section>
    </div>
  );
}

function signalClass(level?: string): string {
  if (level === "Breakout signal") return "breakout";
  if (level === "Early but rising") return "";
  return "new_platform";
}

function portfolioTooltip(level?: string): string {
  if (level === "Breakout signal") return "5x+ vs. prior week";
  if (level === "Early but rising") return "2.5x to under 5x vs. prior week";
  if (level === "Worth watching") return "2x to under 2.5x vs. prior week";
  return "";
}

function discoveryTooltip(level?: string): string {
  if (level === "Breakout signal") return "+200%+ over baseline";
  if (level === "Early but rising") return "+50% to under +200% over baseline";
  if (level === "New signal") return "low or no improvement data";
  return "";
}
