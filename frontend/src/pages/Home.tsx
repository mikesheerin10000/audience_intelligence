import { useEffect, useRef, useState, type MutableRefObject } from "react";
import { Link } from "react-router-dom";

import AgentFindingsCard from "../components/AgentFindingsCard";
import PageHeader from "../components/PageHeader";
import { SkeletonCard } from "../components/Skeleton";
import { getJson, postJson } from "../lib/api";
import type { AgentFinding } from "../lib/types";
import {
  compareDiscoveries,
  DashboardData,
  DiscoverySortKey,
  FINDINGS_PAGE_SIZE,
  FindingSortKey,
  compareFindings,
  discoveryHref,
  discoveryTooltip,
  normalizeDashboardData,
  signalClass,
} from "./dashboardModel";

type FindingsPaginationProps = {
  currentPage: number;
  totalPages: number;
  itemCount: number;
  pageSize: number;
  sectionLabel: string;
  onPageChange: (page: number) => void;
};

type AgentFindingSeenUndoItem = {
  alert_id: number;
  topic_id: number | null;
  previous_last_seen_alert_id: number | null;
  previous_last_seen_detected_date: string | null;
};

type AgentFindingSeenResponse = {
  ok: boolean;
  items: AgentFindingSeenUndoItem[];
};

const EMPTY_FINDINGS: AgentFinding[] = [];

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

function sortFindings(findings: AgentFinding[], sortKey: FindingSortKey): AgentFinding[] {
  return [...findings].sort((left, right) => compareFindings(left, right, sortKey));
}

function sortDiscoveries(
  discoveries: DashboardData["new_discoveries"],
  sortKey: DiscoverySortKey,
) {
  if (sortKey === "default") return discoveries;
  return [...discoveries].sort((left, right) => compareDiscoveries(left, right, sortKey));
}

function uniqueCategoryOptions(
  items: Array<{ category?: string | null }>,
): string[] {
  const seen = new Set<string>();
  const values: string[] = [];
  for (const item of items) {
    const category = item.category?.trim();
    if (!category || seen.has(category)) continue;
    seen.add(category);
    values.push(category);
  }
  return values.sort((left, right) => left.localeCompare(right));
}

function mergeSeenToastFindings(
  existing: AgentFinding[],
  incoming: AgentFinding[],
): AgentFinding[] {
  const merged = [...existing];
  const seenIds = new Set(existing.map((finding) => finding.id));
  incoming.forEach((finding) => {
    if (seenIds.has(finding.id)) return;
    seenIds.add(finding.id);
    merged.push(finding);
  });
  return merged;
}

function mergeSeenToastUndoItems(
  existing: AgentFindingSeenUndoItem[],
  incoming: AgentFindingSeenUndoItem[],
): AgentFindingSeenUndoItem[] {
  const merged = [...existing];
  incoming.forEach((item) => {
    const existingIndex = merged.findIndex((candidate) => candidate.topic_id === item.topic_id);
    if (existingIndex === -1) {
      merged.push(item);
      return;
    }
    merged[existingIndex] = item;
  });
  return merged;
}

export default function Home() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [summaryReady, setSummaryReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [agentFindingsSortKey, setAgentFindingsSortKey] = useState<FindingSortKey>("score");
  const [reviewQueueSortKey, setReviewQueueSortKey] = useState<FindingSortKey>("score");
  const [agentFindingsCategoryFilter, setAgentFindingsCategoryFilter] = useState("");
  const [discoveriesSortKey, setDiscoveriesSortKey] = useState<DiscoverySortKey>("default");
  const [discoveriesCategoryFilter, setDiscoveriesCategoryFilter] = useState("");
  const [agentFindingsPage, setAgentFindingsPage] = useState(1);
  const [reviewQueuePage, setReviewQueuePage] = useState(1);
  const [selectedAgentFindingIds, setSelectedAgentFindingIds] = useState<Set<number>>(() => new Set());
  const [selectedReviewQueueIds, setSelectedReviewQueueIds] = useState<Set<number>>(() => new Set());
  const [agentFindingsBusy, setAgentFindingsBusy] = useState(false);
  const [reviewQueueBusy, setReviewQueueBusy] = useState(false);
  const [activeAgentFindingId, setActiveAgentFindingId] = useState<number | null>(null);
  const [activeSeenAgentFindingId, setActiveSeenAgentFindingId] = useState<number | null>(null);
  const [activeReviewQueueId, setActiveReviewQueueId] = useState<number | null>(null);
  const [seenToast, setSeenToast] = useState<{
    message: string;
    findings: AgentFinding[];
    undoItems: AgentFindingSeenUndoItem[];
  } | null>(null);
  const pendingAgentFindingTopicIdsRef = useRef<Set<number>>(new Set());
  const pendingSeenAgentFindingIdsRef = useRef<Set<number>>(new Set());
  const pendingReviewQueueIdsRef = useRef<Set<number>>(new Set());
  const seenToastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    let cancelled = false;
    setAgentFindingsPage(1);
    setReviewQueuePage(1);
    getJson<DashboardData>("/api/dashboard/summary")
      .then((payload) => {
        if (cancelled) return;
        setData(applyPendingInboxMutations(normalizeDashboardData(payload)));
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

  const agentFindings = data?.agent_findings ?? EMPTY_FINDINGS;
  const reviewQueue = data?.review_queue ?? EMPTY_FINDINGS;
  const discoveries = data?.new_discoveries ?? [];
  const filteredAgentFindings = agentFindings.filter((finding) =>
    !agentFindingsCategoryFilter || finding.category === agentFindingsCategoryFilter,
  );
  const sortedAgentFindings = sortFindings(filteredAgentFindings, agentFindingsSortKey);
  const sortedReviewQueue = sortFindings(reviewQueue, reviewQueueSortKey);
  const filteredDiscoveries = discoveries.filter((item) =>
    !discoveriesCategoryFilter || item.category === discoveriesCategoryFilter,
  );
  const sortedDiscoveries = sortDiscoveries(filteredDiscoveries, discoveriesSortKey);
  const agentFindingsCategoryOptions = uniqueCategoryOptions(agentFindings);
  const discoveryCategoryOptions = uniqueCategoryOptions(discoveries);
  const agentFindingsTotalPages = Math.max(1, Math.ceil(sortedAgentFindings.length / FINDINGS_PAGE_SIZE));
  const reviewQueueTotalPages = Math.max(1, Math.ceil(sortedReviewQueue.length / FINDINGS_PAGE_SIZE));
  const visibleAgentFindings = sortedAgentFindings.slice(
    (agentFindingsPage - 1) * FINDINGS_PAGE_SIZE,
    agentFindingsPage * FINDINGS_PAGE_SIZE,
  );
  const visibleReviewQueue = sortedReviewQueue.slice(
    (reviewQueuePage - 1) * FINDINGS_PAGE_SIZE,
    reviewQueuePage * FINDINGS_PAGE_SIZE,
  );
  const selectedAgentFindings = visibleAgentFindings.filter((finding) => selectedAgentFindingIds.has(finding.id));
  const selectedAgentFindingTopicIds = Array.from(
    new Set(
      selectedAgentFindings
        .map((finding) => finding.topic_id)
        .filter((topicId): topicId is number => topicId != null),
    ),
  );
  const allAgentFindingsSelected =
    visibleAgentFindings.length > 0 && visibleAgentFindings.every((finding) => selectedAgentFindingIds.has(finding.id));
  const selectedReviewQueue = visibleReviewQueue.filter((finding) => selectedReviewQueueIds.has(finding.id));
  const allReviewQueueSelected =
    visibleReviewQueue.length > 0 && visibleReviewQueue.every((finding) => selectedReviewQueueIds.has(finding.id));
  const agentFindingsActionsBusy =
    agentFindingsBusy || activeAgentFindingId !== null || activeSeenAgentFindingId !== null;
  const reviewQueueActionsBusy = reviewQueueBusy || activeReviewQueueId !== null;
  const bookLinkState = { returnTo: "/", returnLabel: "Inbox" };
  const isInboxEmpty =
    summaryReady &&
    agentFindings.length === 0 &&
    reviewQueue.length === 0 &&
    discoveries.length === 0;

  useEffect(() => {
    setAgentFindingsPage((current) => Math.min(current, agentFindingsTotalPages));
  }, [agentFindingsTotalPages]);

  useEffect(() => {
    setReviewQueuePage((current) => Math.min(current, reviewQueueTotalPages));
  }, [reviewQueueTotalPages]);

  useEffect(() => {
    const validIds = new Set(agentFindings.map((finding) => finding.id));
    setSelectedAgentFindingIds((current) => new Set([...current].filter((id) => validIds.has(id))));
  }, [agentFindings]);

  useEffect(() => {
    const validIds = new Set(reviewQueue.map((finding) => finding.id));
    setSelectedReviewQueueIds((current) => new Set([...current].filter((id) => validIds.has(id))));
  }, [reviewQueue]);

  useEffect(() => {
    return () => {
      if (seenToastTimerRef.current) window.clearTimeout(seenToastTimerRef.current);
    };
  }, []);

  async function refreshSummary() {
    setRefreshKey((current) => current + 1);
  }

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

  function applyPendingInboxMutations(nextData: DashboardData) {
    return {
      ...nextData,
      agent_findings: filterPendingIds(
        pendingSeenAgentFindingIdsRef,
        filterPendingIds(
          pendingAgentFindingTopicIdsRef,
          nextData.agent_findings,
          (finding) => finding.topic_id,
        ),
        (finding) => finding.id,
      ),
      review_queue: filterPendingIds(
        pendingReviewQueueIdsRef,
        nextData.review_queue,
        (finding) => finding.id,
      ),
    };
  }

  function removeAgentFindingsFromState(topicIds: number[]) {
    if (topicIds.length === 0) return;
    addPendingIds(pendingAgentFindingTopicIdsRef, topicIds);
    setData((current) => {
      if (current == null) return current;
      return {
        ...current,
        agent_findings: current.agent_findings.filter((finding) => !topicIds.includes(finding.topic_id ?? -1)),
      };
    });
  }

  function removeSeenAgentFindingsFromState(findings: AgentFinding[]) {
    if (findings.length === 0) return;
    const findingIds = findings.map((finding) => finding.id);
    addPendingIds(pendingSeenAgentFindingIdsRef, findingIds);
    setSelectedAgentFindingIds((current) => {
      const next = new Set(current);
      findingIds.forEach((id) => next.delete(id));
      return next;
    });
    setData((current) => {
      if (current == null) return current;
      return {
        ...current,
        agent_findings: current.agent_findings.filter((item) => !findingIds.includes(item.id)),
      };
    });
  }

  function restoreSeenAgentFindingsToState(findings: AgentFinding[]) {
    findings.forEach((finding) => pendingSeenAgentFindingIdsRef.current.delete(finding.id));
    setData((current) => {
      if (current == null) return current;
      const restored = findings.filter(
        (finding) => !current.agent_findings.some((item) => item.id === finding.id),
      );
      if (restored.length === 0) return current;
      return {
        ...current,
        agent_findings: [...restored, ...current.agent_findings],
      };
    });
  }

  function showSeenToast(findings: AgentFinding[], undoItems: AgentFindingSeenUndoItem[]) {
    setSeenToast((current) => {
      const mergedFindings = current ? mergeSeenToastFindings(current.findings, findings) : findings;
      const mergedUndoItems = current ? mergeSeenToastUndoItems(current.undoItems, undoItems) : undoItems;
      const count = mergedFindings.length;
      return {
        message:
          count === 1
            ? "Removed from Agent Findings. Still on Watchlist / Portfolio."
            : `${count} removed from Agent Findings. Still on Watchlist / Portfolio.`,
        findings: mergedFindings,
        undoItems: mergedUndoItems,
      };
    });
    if (seenToastTimerRef.current) window.clearTimeout(seenToastTimerRef.current);
    seenToastTimerRef.current = window.setTimeout(() => {
      setSeenToast(null);
    }, 7000);
  }

  function removeReviewQueueFromState(findingIds: number[]) {
    if (findingIds.length === 0) return;
    addPendingIds(pendingReviewQueueIdsRef, findingIds);
    setData((current) => {
      if (current == null) return current;
      return {
        ...current,
        review_queue: current.review_queue.filter((finding) => !findingIds.includes(finding.id)),
      };
    });
  }

  async function removeTrackedTopics(topicIds: number[]) {
    await postJson("/api/watchlist/remove", { topic_ids: topicIds });
    removeAgentFindingsFromState(topicIds);
    await refreshSummary();
  }

  async function undoSeenAgentFinding() {
    if (seenToast == null) return;
    const { findings, undoItems } = seenToast;
    const firstFinding = findings[0];
    setActiveSeenAgentFindingId(firstFinding?.id ?? -1);
    try {
      setError(null);
      await postJson("/api/dashboard/agent-findings/undo-seen", { items: undoItems });
      restoreSeenAgentFindingsToState(findings);
      if (seenToastTimerRef.current) window.clearTimeout(seenToastTimerRef.current);
      setSeenToast(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to restore Agent Finding.");
    } finally {
      setActiveSeenAgentFindingId(null);
    }
  }

  async function watchReviewQueueFindings(findings: AgentFinding[]) {
    const linkedFindings = findings.filter((finding) => finding.topic_id != null);
    const unlinkedFindings = findings.filter((finding) => finding.topic_id == null);
    await Promise.all([
      ...linkedFindings.map((finding) =>
        postJson(`/api/alerts/${finding.id}/status`, { status: "new" })),
      ...unlinkedFindings.map((finding) =>
        postJson(`/api/alerts/${finding.id}/promote`, { auto_setup: false })),
    ]);
    removeReviewQueueFromState(findings.map((finding) => finding.id));
    await refreshSummary();
  }

  function toggleSelection(
    setter: React.Dispatch<React.SetStateAction<Set<number>>>,
    id: number,
  ) {
    setter((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function selectVisible(
    setter: React.Dispatch<React.SetStateAction<Set<number>>>,
    findings: AgentFinding[],
    checked: boolean,
  ) {
    setter((current) => {
      const next = new Set(current);
      findings.forEach((finding) => {
        if (checked) next.add(finding.id);
        else next.delete(finding.id);
      });
      return next;
    });
  }

  async function handleBulkAgentFindingsUnwatch() {
    if (selectedAgentFindingTopicIds.length === 0 || agentFindingsActionsBusy) return;
    setAgentFindingsBusy(true);
    try {
      setError(null);
      await removeTrackedTopics(selectedAgentFindingTopicIds);
      setSelectedAgentFindingIds(new Set());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update watchlist.");
    } finally {
      setAgentFindingsBusy(false);
    }
  }

  async function handleBulkAgentFindingsSeen() {
    if (selectedAgentFindings.length === 0 || agentFindingsActionsBusy) return;
    setAgentFindingsBusy(true);
    try {
      setError(null);
      const findings = [...selectedAgentFindings];
      const response = await postJson<AgentFindingSeenResponse>(
        "/api/dashboard/agent-findings/mark-seen",
        { alert_ids: findings.map((finding) => finding.id) },
      );
      removeSeenAgentFindingsFromState(findings);
      showSeenToast(findings, response.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to clear Agent Findings.");
    } finally {
      setAgentFindingsBusy(false);
    }
  }

  async function handleBulkReviewQueueWatch() {
    if (selectedReviewQueue.length === 0 || reviewQueueActionsBusy) return;
    setReviewQueueBusy(true);
    try {
      setError(null);
      await watchReviewQueueFindings(selectedReviewQueue);
      setSelectedReviewQueueIds(new Set());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to watch selected findings.");
    } finally {
      setReviewQueueBusy(false);
    }
  }

  async function handleBulkReviewQueueDismiss() {
    if (selectedReviewQueue.length === 0 || reviewQueueActionsBusy) return;
    setReviewQueueBusy(true);
    try {
      setError(null);
      await Promise.all(
        selectedReviewQueue.map((finding) =>
          postJson(`/api/alerts/${finding.id}/status`, { status: "dismissed" })),
      );
      removeReviewQueueFromState(selectedReviewQueue.map((finding) => finding.id));
      setSelectedReviewQueueIds(new Set());
      await refreshSummary();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to dismiss selected findings.");
    } finally {
      setReviewQueueBusy(false);
    }
  }

  if (loading) {
    return (
      <div className="page">
        <PageHeader title="Inbox" subtitle="Loading inbox..." />
        <div className="grid grid-4">
          <SkeletonCard count={4} />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="page">
        <PageHeader title="Inbox" />
        <div className="callout error">
          <strong>Could not load inbox.</strong>
          <span>{error}</span>
        </div>
      </div>
    );
  }

  return (
    <div className="page">
      <PageHeader title="Inbox" subtitle={data?.summary_line} />

      <div
        className="card"
        style={{
          padding: "0.9rem 1rem",
          marginBottom: "1rem",
          background: "var(--bg-highlight, rgba(37, 99, 235, 0.04))",
          borderLeft: "3px solid var(--accent, #2563eb)",
          display: "grid",
          gap: "0.75rem",
        }}
      >
        <div>
          <strong style={{ display: "block", marginBottom: "0.25rem" }}>Full source queues</strong>
          <p className="muted" style={{ margin: 0, fontSize: "0.85rem", lineHeight: 1.6 }}>
            Agent Findings shows promoted findings already added to Watchlist / Portfolio. Use
            the source queues below when you want to inspect the full Kindle and TikTok alert feeds
            directly.
          </p>
        </div>
        <div className="button-row" style={{ flexWrap: "wrap" }}>
          <Link to="/kindle" className="button ghost">Kindle alerts</Link>
          <Link to="/tiktok" className="button ghost">TikTok alerts</Link>
          <Link to="/about-the-data#inbox-watchlist-signals" className="muted" style={{ alignSelf: "center" }}>
            About the Data
          </Link>
        </div>
      </div>

      {summaryReady && (
        <section>
          <h2 className="section-title">Agent Findings</h2>
          <p className="muted" style={{ margin: "0 0 0.5rem", fontSize: "0.85rem" }}>
            List of promoted findings the agent already added to Watchlist / Portfolio. You can
            use Seen to clear a title from Inbox while keeping it on Watchlist / Portfolio, or
            unwatch it if you are not interested. Internal rank is a relative ordering signal based on
            corroboration quality, not a probability.
          </p>
          {seenToast && (
            <div className="callout" style={{ marginBottom: "0.75rem", padding: "0.7rem 0.9rem" }}>
              <div className="row-between" style={{ gap: "0.75rem", flexWrap: "wrap" }}>
                <span>{seenToast.message}</span>
                <button
                  type="button"
                  className="button ghost"
                  onClick={() => {
                    void undoSeenAgentFinding();
                  }}
                  disabled={activeSeenAgentFindingId !== null}
                >
                  Undo
                </button>
              </div>
            </div>
          )}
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
                {sortedAgentFindings.length} {sortedAgentFindings.length === 1 ? "finding" : "findings"}
              </span>
              <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap" }}>
                <label
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: "0.45rem",
                    fontSize: "0.85rem",
                  }}
                >
                  Category
                  <select
                    aria-label="Filter Agent Findings by category"
                    value={agentFindingsCategoryFilter}
                    onChange={(event) => {
                      setAgentFindingsCategoryFilter(event.target.value);
                      setAgentFindingsPage(1);
                    }}
                  >
                    <option value="">All</option>
                    {agentFindingsCategoryOptions.map((category) => (
                      <option key={category} value={category}>{category}</option>
                    ))}
                  </select>
                </label>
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
                    <option value="score">Best rank</option>
                    <option value="newest">Newest</option>
                    <option value="oldest">Oldest</option>
                    <option value="category">Category A-Z</option>
                  </select>
                </label>
              </div>
            </div>
          )}
          {visibleAgentFindings.length > 0 && (
            <div className="callout" style={{ marginBottom: "0.75rem", padding: "0.7rem 0.9rem", gap: "0.5rem" }}>
              <div className="row-between" style={{ flexWrap: "wrap", gap: "0.6rem" }}>
                <div style={{ display: "inline-flex", alignItems: "center", gap: "0.7rem", flexWrap: "wrap" }}>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem", fontSize: "0.85rem" }}>
                    <input
                      type="checkbox"
                      checked={allAgentFindingsSelected}
                      onChange={(event) => selectVisible(setSelectedAgentFindingIds, visibleAgentFindings, event.target.checked)}
                    />
                    Select page
                  </label>
                  <span className="muted" style={{ fontSize: "0.85rem" }}>
                    {selectedAgentFindings.length} selected
                  </span>
                </div>
                <div className="button-row" style={{ flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="button ghost"
                    onClick={handleBulkAgentFindingsSeen}
                    disabled={selectedAgentFindings.length === 0 || agentFindingsActionsBusy}
                  >
                    {agentFindingsBusy ? "Applying..." : "Seen selected"}
                  </button>
                  <button
                    type="button"
                    className="button ghost"
                    onClick={handleBulkAgentFindingsUnwatch}
                    disabled={selectedAgentFindingTopicIds.length === 0 || agentFindingsActionsBusy}
                  >
                    {agentFindingsBusy ? "Applying..." : "Unwatch selected"}
                  </button>
                  <button
                    type="button"
                    className="button ghost"
                    onClick={() => setSelectedAgentFindingIds(new Set())}
                    disabled={selectedAgentFindings.length === 0 || agentFindingsActionsBusy}
                  >
                    Clear
                  </button>
                </div>
              </div>
            </div>
          )}
          {agentFindings.length > 0 ? (
            <div className="alert-list" style={{ gap: "0.5rem" }}>
              {visibleAgentFindings.map((finding) => (
                <AgentFindingsCard
                  key={finding.id}
                  finding={finding}
                  headerControl={(
                    <label style={{ display: "inline-flex", alignItems: "center", gap: "0.3rem", fontSize: "0.75rem" }}>
                      <input
                        type="checkbox"
                        checked={selectedAgentFindingIds.has(finding.id)}
                        onChange={() => toggleSelection(setSelectedAgentFindingIds, finding.id)}
                        aria-label={`Select finding ${finding.id}`}
                      />
                      Select
                    </label>
                  )}
                  actions={(
                    <>
                      <button
                        type="button"
                        className="button ghost"
                        style={{ fontSize: "0.75rem", padding: "0.3rem 0.55rem" }}
                        onClick={async () => {
                          if (agentFindingsActionsBusy) return;
                          setActiveSeenAgentFindingId(finding.id);
                          try {
                            setError(null);
                            const response = await postJson<AgentFindingSeenResponse>(
                              "/api/dashboard/agent-findings/mark-seen",
                              {
                              alert_ids: [finding.id],
                              },
                            );
                            removeSeenAgentFindingsFromState([finding]);
                            showSeenToast([finding], response.items);
                          } catch (err) {
                            setError(err instanceof Error ? err.message : "Failed to clear Agent Finding.");
                          } finally {
                            setActiveSeenAgentFindingId(null);
                          }
                        }}
                        disabled={agentFindingsActionsBusy}
                        aria-label={`Seen ${finding.subject_title}${finding.subject_author ? ` -- ${finding.subject_author}` : ""}`}
                      >
                        {activeSeenAgentFindingId === finding.id ? "Saving..." : "Seen"}
                      </button>
                      <button
                        type="button"
                        className="button ghost"
                        style={{ fontSize: "0.75rem", padding: "0.3rem 0.55rem" }}
                        onClick={async () => {
                          if (finding.topic_id == null || agentFindingsActionsBusy) return;
                          setActiveAgentFindingId(finding.id);
                          try {
                            setError(null);
                            await removeTrackedTopics([finding.topic_id]);
                            setSelectedAgentFindingIds((current) => {
                              if (!current.has(finding.id)) return current;
                              const next = new Set(current);
                              next.delete(finding.id);
                              return next;
                            });
                          } catch (err) {
                            setError(err instanceof Error ? err.message : "Failed to update watchlist.");
                          } finally {
                            setActiveAgentFindingId(null);
                          }
                        }}
                        disabled={finding.topic_id == null || agentFindingsActionsBusy}
                        aria-label={`Unwatch ${finding.subject_title}${finding.subject_author ? ` -- ${finding.subject_author}` : ""}`}
                      >
                        {activeAgentFindingId === finding.id ? "Unwatching..." : "Unwatch"}
                      </button>
                    </>
                  )}
                />
              ))}
            </div>
          ) : (
            <div className="card" style={{ padding: "1rem 1.2rem", opacity: 0.85 }}>
              <p className="muted" style={{ margin: 0, fontSize: "0.85rem" }}>
                No promoted findings in the last 30 days. Check Review Queue for actionable alerts
                awaiting promotion, or open Kindle and TikTok alerts for the full source queues.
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
            Actionable alerts that have not been promoted yet. This includes high-rank findings
            still awaiting confirmation, alongside medium-rank discoveries that need manual review.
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
                <option value="score">Best rank</option>
                <option value="newest">Newest</option>
                <option value="oldest">Oldest</option>
              </select>
            </label>
          </div>
          <div className="alert-list" style={{ gap: "0.5rem" }}>
            <div className="callout" style={{ marginBottom: "0.75rem", padding: "0.7rem 0.9rem", gap: "0.5rem" }}>
              <div className="row-between" style={{ flexWrap: "wrap", gap: "0.6rem" }}>
                <div style={{ display: "inline-flex", alignItems: "center", gap: "0.7rem", flexWrap: "wrap" }}>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem", fontSize: "0.85rem" }}>
                    <input
                      type="checkbox"
                      checked={allReviewQueueSelected}
                      onChange={(event) => selectVisible(setSelectedReviewQueueIds, visibleReviewQueue, event.target.checked)}
                    />
                    Select page
                  </label>
                  <span className="muted" style={{ fontSize: "0.85rem" }}>
                    {selectedReviewQueue.length} selected
                  </span>
                </div>
                <div className="button-row" style={{ flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="button"
                    onClick={handleBulkReviewQueueWatch}
                    disabled={selectedReviewQueue.length === 0 || reviewQueueActionsBusy}
                  >
                    {reviewQueueBusy ? "Applying..." : "Watch selected"}
                  </button>
                  <button
                    type="button"
                    className="button ghost"
                    onClick={handleBulkReviewQueueDismiss}
                    disabled={selectedReviewQueue.length === 0 || reviewQueueActionsBusy}
                  >
                    {reviewQueueBusy ? "Applying..." : "Dismiss selected"}
                  </button>
                  <button
                    type="button"
                    className="button ghost"
                    onClick={() => setSelectedReviewQueueIds(new Set())}
                    disabled={selectedReviewQueue.length === 0 || reviewQueueActionsBusy}
                  >
                    Clear
                  </button>
                </div>
              </div>
            </div>
            {visibleReviewQueue.map((finding) => (
              <AgentFindingsCard
                key={finding.id}
                finding={finding}
                headerControl={(
                  <label style={{ display: "inline-flex", alignItems: "center", gap: "0.3rem", fontSize: "0.75rem" }}>
                    <input
                      type="checkbox"
                      checked={selectedReviewQueueIds.has(finding.id)}
                      onChange={() => toggleSelection(setSelectedReviewQueueIds, finding.id)}
                      aria-label={`Select finding ${finding.id}`}
                    />
                    Select
                  </label>
                )}
                actions={(
                  <button
                    type="button"
                    className="button"
                    style={{ fontSize: "0.75rem", padding: "0.3rem 0.55rem" }}
                    onClick={async () => {
                      if (reviewQueueActionsBusy) return;
                      setActiveReviewQueueId(finding.id);
                      try {
                        setError(null);
                        await watchReviewQueueFindings([finding]);
                        setSelectedReviewQueueIds((current) => {
                          if (!current.has(finding.id)) return current;
                          const next = new Set(current);
                          next.delete(finding.id);
                          return next;
                        });
                      } catch (err) {
                        setError(err instanceof Error ? err.message : "Failed to watch finding.");
                      } finally {
                        setActiveReviewQueueId(null);
                      }
                    }}
                    disabled={reviewQueueActionsBusy}
                    aria-label={`Watch ${finding.subject_title}${finding.subject_author ? ` -- ${finding.subject_author}` : ""}`}
                  >
                    {activeReviewQueueId === finding.id ? "Watching..." : "Watch"}
                  </button>
                )}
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
        </section>
      )}

      {discoveries.length > 0 && (
        <section>
          <h2 className="section-title">New Discoveries</h2>
          <p className="muted" style={{ margin: "0 0 0.5rem", fontSize: "0.85rem" }}>
            Fresh source-level discoveries. Click through to inspect the primary-source evidence first.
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
              {sortedDiscoveries.length} {sortedDiscoveries.length === 1 ? "discovery" : "discoveries"}
            </span>
            <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap" }}>
              <label
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "0.45rem",
                  fontSize: "0.85rem",
                }}
              >
                Category
                <select
                  aria-label="Filter New Discoveries by category"
                  value={discoveriesCategoryFilter}
                  onChange={(event) => setDiscoveriesCategoryFilter(event.target.value)}
                >
                  <option value="">All</option>
                  {discoveryCategoryOptions.map((category) => (
                    <option key={category} value={category}>{category}</option>
                  ))}
                </select>
              </label>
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
                  aria-label="Sort New Discoveries by"
                  value={discoveriesSortKey}
                  onChange={(event) => setDiscoveriesSortKey(event.target.value as DiscoverySortKey)}
                >
                  <option value="default">Newest</option>
                  <option value="category">Category A-Z</option>
                </select>
              </label>
            </div>
          </div>
          <div className="alert-list" style={{ gap: "0.4rem" }}>
            {sortedDiscoveries.map((item, index) => {
              const href = discoveryHref(item);
              return (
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
                    {item.category && (
                      <span className="chip muted" style={{ fontSize: "0.65rem", flexShrink: 0 }}>
                        {item.category}
                      </span>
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

      {isInboxEmpty && (
        <div className="card" style={{ textAlign: "center", padding: "2.5rem" }}>
          <h3>No alerts need attention right now</h3>
          <p className="muted" style={{ marginBottom: "1rem" }}>
            Review the Kindle and TikTok source queues for fresh activity, or monitor existing IP in Watchlist / Portfolio.
          </p>
          <div className="button-row" style={{ justifyContent: "center" }}>
            <Link to="/kindle" className="button">Kindle alerts</Link>
            <Link to="/tiktok" className="button ghost">TikTok alerts</Link>
            <Link to="/watchlist" className="button ghost">Watchlist / Portfolio</Link>
          </div>
        </div>
      )}
    </div>
  );
}
