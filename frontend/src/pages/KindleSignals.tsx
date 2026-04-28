import type { KeyboardEvent as ReactKeyboardEvent } from "react";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import { relativeDate } from "../lib/dates";
import { usePersistedJobId } from "../hooks/usePersistedJobId";
import type { JobStatus, KindleCategory, UnifiedAlert } from "../lib/types";
import CheckboxField from "../components/CheckboxField";
import { preloadLineChart } from "../components/DeferredLineChart";
import PageHeader from "../components/PageHeader";
import UnifiedAlertCard from "../components/UnifiedAlertCard";
import BookSearchBar from "../components/BookSearchBar";
import JobConsole from "../components/JobConsole";
import { SkeletonCard, SkeletonText } from "../components/Skeleton";

const TABS = [
  { id: "new", label: "New" },
  { id: "dismissed", label: "Dismissed" },
] as const;

type TabId = (typeof TABS)[number]["id"];
const TAB_IDS = TABS.map((t) => t.id) as readonly TabId[];

const AGE_OPTIONS = [
  { value: 3, label: "Last 3 days" },
  { value: 7, label: "Last 7 days" },
  { value: 14, label: "Last 14 days" },
  { value: 30, label: "Last 30 days" },
  { value: 60, label: "Last 60 days" },
  { value: 90, label: "Last 90 days" },
  { value: 180, label: "Last 180 days" },
  { value: 0, label: "All time" },
] as const;

const SORT_OPTIONS = [
  { value: "newest", label: "Newest first" },
  { value: "oldest", label: "Oldest first" },
  { value: "biggest", label: "Biggest spike" },
  { value: "best_bsr", label: "Best BSR" },
  { value: "best_corroboration", label: "Best corroboration" },
  { value: "category", label: "Category A-Z" },
  { value: "title", label: "Title A-Z" },
] as const;

const TRIAGE_OPTIONS = [
  { value: "", label: "All confidence" },
  { value: "high", label: "High confidence" },
  { value: "medium", label: "Medium confidence" },
  { value: "noise", label: "Noise" },
  { value: "pending", label: "Pending triage" },
] as const;

const SPIKE_TYPE_OPTIONS = [
  { value: "", label: "All spike types" },
  { value: "organic", label: "Organic" },
  { value: "promo", label: "Promo-driven" },
] as const;

type SortOrder = (typeof SORT_OPTIONS)[number]["value"];
const SORT_IDS = SORT_OPTIONS.map((opt) => opt.value) as readonly SortOrder[];
const AGE_VALUES = AGE_OPTIONS.map((opt) => opt.value) as readonly number[];
const DEFAULT_AGE_DAYS = 30;
const DEFAULT_SORT_ORDER: SortOrder = "newest";
const PAGE_SIZE = 20;

type AdvancedFilterState = {
  spikeType: string;
  categoryNames: string[];
  minImprovement: string;
  maxBsr: string;
  ku: boolean | null;
  triage: string;
};

function isTabId(value: string | null): value is TabId {
  return value != null && (TAB_IDS as readonly string[]).includes(value);
}

function isSortOrder(value: string | null): value is SortOrder {
  return value != null && (SORT_IDS as readonly string[]).includes(value);
}

function parseIntParam(value: string | null): number | null {
  if (value == null || value.trim() === "") return null;
  const n = Number(value);
  if (!Number.isInteger(n)) return null;
  return n;
}

function errorStatusCode(err: unknown): number | null {
  if (typeof err !== "object" || err == null || !("status" in err)) return null;
  const status = (err as { status?: unknown }).status;
  return typeof status === "number" ? status : null;
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  const tagName = target.tagName.toUpperCase();
  return tagName === "INPUT" || tagName === "TEXTAREA" || tagName === "SELECT";
}

function toEpochMs(timestamp: number): number {
  return timestamp > 1_000_000_000_000 ? timestamp : timestamp * 1000;
}

function formatElapsed(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return "0s";
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const secs = Math.floor(seconds % 60);
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m ${secs}s`;
  return `${secs}s`;
}

// Fallback only: this infers a friendly stage from logs when structured stage is absent.
function inferScanStageFallback(latestLine: string | null): string {
  const line = (latestLine ?? "").toLowerCase();
  if (!line) return "Starting scan";
  if (line.includes("rate limit") || line.includes("429")) return "Waiting for rate limits";
  if (line.includes("keepa") || line.includes("kindle")) return "Pulling Kindle rankings";
  if (line.includes("organic") || line.includes("spike")) return "Detecting organic spikes";
  if (line.includes("google")) return "Running Google corroboration";
  if (line.includes("store") || line.includes("write")) return "Saving results";
  return "Processing";
}

function catLabel(cat: KindleCategory): string {
  const path = cat.category_path?.replace(/^Kindle Store\s*>\s*/, "");
  if (path && path !== cat.category_name) return path;
  return cat.category_name;
}

function scheduleNonCriticalWork(callback: () => void) {
  if (typeof window === "undefined") return () => {};
  const idleWindow = window as Window & typeof globalThis & {
    requestIdleCallback?: (callback: IdleRequestCallback) => number;
    cancelIdleCallback?: (id: number) => void;
  };
  if (typeof idleWindow.requestIdleCallback === "function" && typeof idleWindow.cancelIdleCallback === "function") {
    const idleId = idleWindow.requestIdleCallback(() => callback());
    return () => idleWindow.cancelIdleCallback!(idleId);
  }
  const timeoutId = globalThis.setTimeout(callback, 150);
  return () => globalThis.clearTimeout(timeoutId);
}

function buildAdvancedFilterQuery(filters: AdvancedFilterState): string {
  const parts: string[] = [];
  if (filters.spikeType) parts.push(`&spike_type=${encodeURIComponent(filters.spikeType)}`);
  for (const categoryName of filters.categoryNames) {
    parts.push(`&category_name=${encodeURIComponent(categoryName)}`);
  }
  if (filters.minImprovement) parts.push(`&min_improvement=${filters.minImprovement}`);
  if (filters.maxBsr) parts.push(`&max_bsr=${filters.maxBsr}`);
  if (filters.ku != null) parts.push(`&kindle_unlimited=${filters.ku}`);
  if (filters.triage) parts.push(`&triage_status=${encodeURIComponent(filters.triage)}`);
  return parts.join("");
}

function defaultAdvancedFilters(triage = ""): AdvancedFilterState {
  return {
    spikeType: "",
    categoryNames: [],
    minImprovement: "",
    maxBsr: "",
    ku: null,
    triage,
  };
}

function sameAdvancedFilters(left: AdvancedFilterState, right: AdvancedFilterState): boolean {
  return left.spikeType === right.spikeType
    && left.categoryNames.length === right.categoryNames.length
    && left.categoryNames.every((categoryName, index) => categoryName === right.categoryNames[index])
    && left.minImprovement === right.minImprovement
    && left.maxBsr === right.maxBsr
    && left.ku === right.ku
    && left.triage === right.triage;
}

export default function KindleSignals() {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const tabParam = searchParams.get("tab");
  const sortParam = searchParams.get("sort");
  const ageParam = parseIntParam(searchParams.get("age"));
  const pageParam = parseIntParam(searchParams.get("page"));
  const triageParam = searchParams.get("triage_status");

  const [activeTab, setActiveTab] = useState<TabId>(
    isTabId(tabParam) ? tabParam : "new"
  );
  const [alerts, setAlerts] = useState<UnifiedAlert[]>([]);
  const [counts, setCounts] = useState<Record<string, number | string>>({});
  const [trackedIpCount, setTrackedIpCount] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = usePersistedJobId("kindle-signals");
  const [refreshKey, setRefreshKey] = useState(0);
  const [scanStatus, setScanStatus] = useState<JobStatus | null>(null);
  const [scanLatestLine, setScanLatestLine] = useState<string | null>(null);
  const [scanNowMs, setScanNowMs] = useState<number>(() => Date.now());
  const [alertsLoading, setAlertsLoading] = useState(true);
  const [hasLoadedInitialAlerts, setHasLoadedInitialAlerts] = useState(false);
  const [countsLoading, setCountsLoading] = useState(true);
  const [triageSummary, setTriageSummary] = useState<Record<string, { count: number }>>({});

  // Kindle scan settings
  const [scanOpen, setScanOpen] = useState(false);
  const [topN, setTopN] = useState(50);
  const [selectedCategoryId, setSelectedCategoryId] = useState<number | null>(null);
  const [isScanning, setIsScanning] = useState(false);
  const [trackedCategories, setTrackedCategories] = useState<KindleCategory[]>([]);
  const [allCategories, setAllCategories] = useState<KindleCategory[]>([]);
  const [catRefreshKey, setCatRefreshKey] = useState(0);
  const [trackedCategoriesLoading, setTrackedCategoriesLoading] = useState(true);
  const [trackedCategoriesError, setTrackedCategoriesError] = useState(false);
  const [allCategoriesLoading, setAllCategoriesLoading] = useState(false);
  const [allCategoriesError, setAllCategoriesError] = useState(false);
  const [loadedAllCategoriesVersion, setLoadedAllCategoriesVersion] = useState<number | null>(null);

  // Alert filters
  const [maxAgeDays, setMaxAgeDays] = useState<number>(
    ageParam != null && AGE_VALUES.includes(ageParam) ? ageParam : DEFAULT_AGE_DAYS
  );
  const [sortOrder, setSortOrder] = useState<SortOrder>(
    isSortOrder(sortParam) ? sortParam : DEFAULT_SORT_ORDER
  );
  const [page, setPage] = useState<number>(
    pageParam != null && pageParam >= 1 ? pageParam : 1
  );

  // Advanced filters
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [categorySearch, setCategorySearch] = useState("");
  const [categoryHighlight, setCategoryHighlight] = useState(0);
  const categoryInputId = useId();
  const categoryListboxId = useId();
  const categoryOptionId = useCallback(
    (index: number) => `${categoryListboxId}-option-${index}`,
    [categoryListboxId],
  );
  const [pendingFilters, setPendingFilters] = useState<AdvancedFilterState>(() => defaultAdvancedFilters(triageParam || ""));
  const [appliedFilters, setAppliedFilters] = useState<AdvancedFilterState>(() => defaultAdvancedFilters(triageParam || ""));
  const BULK_TRACK_CONCURRENCY = 4;

  const [toastMessage, setToastMessage] = useState<string | null>(null);
  const [undoState, setUndoState] = useState<{
    alertId: number;
    previousStatus: TabId;
  } | null>(null);
  const [selectedAlertIds, setSelectedAlertIds] = useState<Set<number>>(new Set());
  const [bulkUpdating, setBulkUpdating] = useState(false);
  const [bulkTracking, setBulkTracking] = useState(false);
  const [refreshingAlertIds, setRefreshingAlertIds] = useState<Set<number>>(new Set());
  const [focusedAlertId, setFocusedAlertId] = useState<number | null>(null);
  const pageResetReadyRef = useRef(false);
  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const addCategoryRef = useRef<HTMLSelectElement>(null);
  const alertRowRefs = useRef<Record<number, HTMLDivElement | null>>({});
  const refreshingAlertIdsRef = useRef<Set<number>>(new Set());
  const dismissedPrefetchRefreshKeyRef = useRef<number | null>(null);
  const alertsRef = useRef<UnifiedAlert[]>([]);
  const focusedAlertIdRef = useRef<number | null>(null);
  const undoStateRef = useRef<{
    alertId: number;
    previousStatus: TabId;
  } | null>(null);
  const untrackedCategories = useMemo(() => allCategories.filter((c) => !c.tracked), [allCategories]);
  const hasPendingFilterChanges = useMemo(
    () => !sameAdvancedFilters(pendingFilters, appliedFilters),
    [pendingFilters, appliedFilters],
  );
  const categoryFilterOptions = useMemo(() => {
    const seen = new Set<string>();
    const options: string[] = [];
    for (const category of allCategories) {
      const name = category.category_name?.trim();
      if (!name || seen.has(name)) continue;
      seen.add(name);
      options.push(name);
    }
    return options.sort((left, right) => left.localeCompare(right));
  }, [allCategories]);
  const categorySuggestions = useMemo(() => {
    const query = categorySearch.trim().toLowerCase();
    const selected = new Set(pendingFilters.categoryNames);
    const available = categoryFilterOptions.filter((categoryName) => !selected.has(categoryName));
    if (!query) return available;
    return available.filter((categoryName) => categoryName.toLowerCase().includes(query));
  }, [categoryFilterOptions, categorySearch, pendingFilters.categoryNames]);

  const [categoryFocused, setCategoryFocused] = useState(false);
  const isCategorySearchActive = categorySearch.trim().length > 0;
  const showCategorySuggestions = categoryFocused || isCategorySearchActive;
  const hasCategoryMatches = categorySuggestions.length > 0;

  useEffect(() => {
    setCategoryHighlight(0);
  }, [categorySearch, pendingFilters.categoryNames]);

  const addPendingCategoryFilter = useCallback((categoryName: string) => {
    setPendingFilters((prev) => {
      if (prev.categoryNames.includes(categoryName)) return prev;
      return { ...prev, categoryNames: [...prev.categoryNames, categoryName] };
    });
  }, []);

  const removePendingCategoryFilter = useCallback((categoryName: string) => {
    setPendingFilters((prev) => ({
      ...prev,
      categoryNames: prev.categoryNames.filter((name) => name !== categoryName),
    }));
  }, []);

  const addAllPendingCategoryFilters = useCallback((categoryNames: string[]) => {
    if (categoryNames.length === 0) return;
    setPendingFilters((prev) => {
      const existing = new Set(prev.categoryNames);
      const additions = categoryNames.filter((name) => !existing.has(name));
      if (additions.length === 0) return prev;
      return { ...prev, categoryNames: [...prev.categoryNames, ...additions] };
    });
    setCategorySearch("");
  }, []);

  const handleCategoryKeyDown = useCallback(
    (event: ReactKeyboardEvent<HTMLInputElement>) => {
      if (event.key === "Escape") {
        if (categorySearch) {
          event.preventDefault();
          setCategorySearch("");
        }
        return;
      }
      if (!hasCategoryMatches) return;
      if (event.key === "ArrowDown") {
        event.preventDefault();
        setCategoryHighlight((idx) => Math.min(idx + 1, categorySuggestions.length - 1));
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        setCategoryHighlight((idx) => Math.max(idx - 1, 0));
      } else if (event.key === "Enter") {
        event.preventDefault();
        const safeIndex = Math.max(
          0,
          Math.min(categoryHighlight, categorySuggestions.length - 1),
        );
        addPendingCategoryFilter(categorySuggestions[safeIndex]);
      }
    },
    [
      addPendingCategoryFilter,
      categoryHighlight,
      categorySearch,
      categorySuggestions,
      hasCategoryMatches,
    ],
  );

  const refreshAlerts = useCallback(() => {
    setRefreshKey((k) => k + 1);
    window.dispatchEvent(new Event("triage-changed"));
  }, []);

  const showToast = useCallback(
    (
      message: string,
      undo?: { alertId: number; previousStatus: TabId } | null
    ) => {
      setToastMessage(message);
      setUndoState(undo ?? null);
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
      toastTimerRef.current = setTimeout(() => {
        setToastMessage(null);
        setUndoState(null);
      }, 7000);
    },
    []
  );

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    };
  }, []);

  useEffect(() => {
    if (!(isScanning || !!jobId)) return;
    setScanNowMs(Date.now());
    const intervalId = window.setInterval(() => setScanNowMs(Date.now()), 1000);
    return () => window.clearInterval(intervalId);
  }, [isScanning, jobId]);

  useEffect(() => {
    if (!hasLoadedInitialAlerts) return;
    let cancelled = false;
    setTrackedCategoriesLoading(true);
    setTrackedCategoriesError(false);
    const cancelScheduled = scheduleNonCriticalWork(() => {
      getJson<{ items: Array<Pick<KindleCategory, "id" | "amazon_node_id" | "category_name">> }>("/api/kindle/categories/tracked")
        .then((resp) => {
          if (cancelled) return;
          setTrackedCategories(resp.items.map((item) => ({ ...item, tracked: true })));
        })
        .catch(() => {
          if (!cancelled) setTrackedCategoriesError(true);
        })
        .finally(() => {
          if (!cancelled) setTrackedCategoriesLoading(false);
        });
    });
    return () => {
      cancelled = true;
      cancelScheduled();
    };
  }, [catRefreshKey, hasLoadedInitialAlerts]);

  useEffect(() => {
    if (!hasLoadedInitialAlerts) return;
    if (!(scanOpen || filtersOpen)) return;
    if (loadedAllCategoriesVersion === catRefreshKey) return;

    let cancelled = false;
    setAllCategoriesLoading(true);
    setAllCategoriesError(false);
    getJson<{ items: KindleCategory[] }>("/api/kindle/categories")
      .then((resp) => {
        if (cancelled) return;
        setAllCategories(resp.items);
        setLoadedAllCategoriesVersion(catRefreshKey);
      })
      .catch(() => {
        if (!cancelled) setAllCategoriesError(true);
      })
      .finally(() => {
        if (!cancelled) setAllCategoriesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [catRefreshKey, filtersOpen, hasLoadedInitialAlerts, loadedAllCategoriesVersion, scanOpen]);

  const ageQuery = maxAgeDays > 0 ? `&max_age_days=${maxAgeDays}` : "";
  const advancedFilterQuery = useMemo(
    () => buildAdvancedFilterQuery(appliedFilters),
    [appliedFilters],
  );

  useEffect(() => {
    const next = new URLSearchParams(searchParams);
    if (activeTab === "new") next.delete("tab");
    else next.set("tab", activeTab);

    if (sortOrder === DEFAULT_SORT_ORDER) next.delete("sort");
    else next.set("sort", sortOrder);

    if (maxAgeDays === DEFAULT_AGE_DAYS) next.delete("age");
    else next.set("age", String(maxAgeDays));

    if (page <= 1) next.delete("page");
    else next.set("page", String(page));

    if (appliedFilters.triage) next.set("triage_status", appliedFilters.triage);
    else next.delete("triage_status");

    if (next.toString() !== searchParams.toString()) {
      setSearchParams(next, { replace: true });
    }
  }, [activeTab, maxAgeDays, sortOrder, page, appliedFilters.triage, searchParams, setSearchParams]);

  useEffect(() => {
    if (!hasLoadedInitialAlerts) return;
    let cancelled = false;
    setCountsLoading(true);
    getJson<Record<string, number | string>>(`/api/alerts/counts?_=${refreshKey}${ageQuery}&source=kindle`)
      .then((resp) => {
        if (!cancelled) setCounts(resp);
      })
      .catch(() => {
        if (!cancelled) setError("Failed to load alert counts");
      })
      .finally(() => {
        if (!cancelled) setCountsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [refreshKey, ageQuery, hasLoadedInitialAlerts]);

  useEffect(() => {
    if (!hasLoadedInitialAlerts) return;
    let cancelled = false;
    getJson<Record<string, { count: number }>>(`/api/alerts/triage-summary?max_age_days=${maxAgeDays || 9999}&source=kindle&status=${activeTab}`)
      .then((data) => {
        if (!cancelled) setTriageSummary(data);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [refreshKey, maxAgeDays, activeTab, hasLoadedInitialAlerts]);

  useEffect(() => {
    if (!hasLoadedInitialAlerts) return;
    let cancelled = false;
    getJson<{ items: { id: number }[] }>("/api/watchlist/topics?kindle_only=true")
      .then((resp) => {
        if (!cancelled) setTrackedIpCount(resp.items.length);
      })
      .catch(() => {
        if (!cancelled) setTrackedIpCount(null);
      });
    return () => {
      cancelled = true;
    };
  }, [refreshKey, hasLoadedInitialAlerts]);

  const [alertTotal, setAlertTotal] = useState(0);
  const buildAlertsPath = useCallback((status: TabId, pageNumber: number) => {
    const offsetParam = `&offset=${(pageNumber - 1) * PAGE_SIZE}&limit=${PAGE_SIZE}`;
    return `/api/alerts?status=${status}&sort=${sortOrder}${ageQuery}&source=kindle${offsetParam}${advancedFilterQuery}&_=${refreshKey}`;
  }, [advancedFilterQuery, ageQuery, refreshKey, sortOrder]);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    setAlertsLoading(true);
    getJson<{ items: UnifiedAlert[]; total: number }>(buildAlertsPath(activeTab, page))
      .then((resp) => {
        if (cancelled) return;
        setAlerts(resp.items);
        setAlertTotal(resp.total);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load alerts");
      })
      .finally(() => {
        if (cancelled) return;
        setAlertsLoading(false);
        setHasLoadedInitialAlerts(true);
      });
    return () => {
      cancelled = true;
    };
  }, [activeTab, buildAlertsPath, page]);

  useEffect(() => {
    if (!hasLoadedInitialAlerts) return;
    const cancelScheduled = scheduleNonCriticalWork(() => {
      preloadLineChart();
    });
    return cancelScheduled;
  }, [hasLoadedInitialAlerts]);

  useEffect(() => {
    if (activeTab !== "new" || page !== 1 || !hasLoadedInitialAlerts) return;
    if (sortOrder !== DEFAULT_SORT_ORDER || maxAgeDays !== DEFAULT_AGE_DAYS) return;
    if (advancedFilterQuery) return;
    dismissedPrefetchRefreshKeyRef.current = null;
  }, [
    activeTab,
    advancedFilterQuery,
    hasLoadedInitialAlerts,
    maxAgeDays,
    page,
    refreshKey,
    sortOrder,
  ]);

  useEffect(() => {
    if (activeTab !== "new" || page !== 1 || !hasLoadedInitialAlerts) return;
    if (sortOrder !== DEFAULT_SORT_ORDER || maxAgeDays !== DEFAULT_AGE_DAYS) return;
    if (advancedFilterQuery) return;
    if (dismissedPrefetchRefreshKeyRef.current === refreshKey) return;
    dismissedPrefetchRefreshKeyRef.current = refreshKey;
    void getJson<{ items: UnifiedAlert[]; total: number }>(buildAlertsPath("dismissed", 1)).catch(() => {
      if (dismissedPrefetchRefreshKeyRef.current === refreshKey) {
        dismissedPrefetchRefreshKeyRef.current = null;
      }
    });
  }, [
    activeTab,
    advancedFilterQuery,
    buildAlertsPath,
    hasLoadedInitialAlerts,
    maxAgeDays,
    page,
    refreshKey,
    sortOrder,
  ]);

  const [scanMessage, setScanMessage] = useState<string | null>(null);

  const handleScan = async (force = false) => {
    if (trackedCategories.length === 0 || isScanning || !!jobId) return;
    try {
      setIsScanning(true);
      setScanStatus(null);
      setScanLatestLine(null);
      setScanMessage(null);
      const payload: { category_id?: number; top_n: number; force: boolean } = { top_n: topN, force };
      if (selectedCategoryId !== null) {
        payload.category_id = selectedCategoryId;
      }
      const resp = await postJson<{ job_id?: string; skipped?: boolean; reason?: string }>("/api/operations/kindle/scan", payload);
      if (resp.skipped) {
        setScanMessage(resp.reason || "Already scanned today");
      } else if (resp.job_id) {
        setJobId(resp.job_id);
        showToast("Kindle scan started. You can keep triaging while it runs.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start scan");
    } finally {
      setIsScanning(false);
    }
  };

  const handleScanUpdate = useCallback((status: JobStatus) => {
    setScanStatus(status);
    if (status.lines.length > 0) {
      setScanLatestLine(status.lines[status.lines.length - 1]);
    }
  }, []);

  const handleScanDone = useCallback((status: JobStatus) => {
    setJobId(null);
    setScanStatus(status);
    refreshAlerts();
    if (status.status === "complete") {
      showToast("Kindle scan complete.");
    } else if (status.status === "error") {
      showToast("Kindle scan finished with errors. Check job output for details.");
    }
  }, [showToast]);

  const updateAlertStatus = useCallback(async (alertId: number, nextStatus: string) => {
    try {
      await postJson(`/api/alerts/${alertId}/status`, { status: nextStatus });
    } catch (err) {
      if (errorStatusCode(err) !== 404) throw err;
    }
  }, []);

  const promoteAlert = useCallback(async (alertId: number, autoSetup: boolean) => {
    try {
      return await postJson<{ topic_id: number; job_id: string | null }>(
        `/api/alerts/${alertId}/promote`,
        { auto_setup: autoSetup },
      );
    } catch (err) {
      if (errorStatusCode(err) !== 404) throw err;
      return null;
    }
  }, []);

  const handlePromote = useCallback(async (alertId: number) => {
    const resp = await promoteAlert(alertId, true);
    if (!resp) return;
    const params = resp.job_id ? `?job_id=${resp.job_id}` : "";
    navigate(`/topics/${resp.topic_id}${params}`);
  }, [navigate, promoteAlert]);

  const handleStatus = useCallback(async (
    alertId: number,
    nextStatus: string,
    previousStatusRaw?: string
  ) => {
    const currentStatusRaw = previousStatusRaw ?? activeTab;
    const currentStatus: TabId = isTabId(currentStatusRaw) ? currentStatusRaw : activeTab;
    await updateAlertStatus(alertId, nextStatus);
    setSelectedAlertIds((prev) => {
      if (!prev.has(alertId)) return prev;
      const next = new Set(prev);
      next.delete(alertId);
      return next;
    });
    refreshAlerts();
    const actionLabel =
      nextStatus === "dismissed"
        ? "Dismissed"
        : nextStatus === "new"
          ? "Restored"
          : `Moved to ${nextStatus}`;
    showToast(
      actionLabel,
      nextStatus !== currentStatus
        ? { alertId, previousStatus: currentStatus }
        : null
    );
  }, [activeTab, showToast, updateAlertStatus]);

  const handleToggleSelection = useCallback((alertId: number) => {
    setSelectedAlertIds((prev) => {
      const next = new Set(prev);
      if (next.has(alertId)) next.delete(alertId);
      else next.add(alertId);
      return next;
    });
    setFocusedAlertId(alertId);
  }, []);

  const handleSelectPage = useCallback((nextChecked: boolean, idsOnPage: number[]) => {
    setSelectedAlertIds((prev) => {
      if (nextChecked) return new Set(idsOnPage);
      if (prev.size === 0) return prev;
      return new Set<number>();
    });
  }, []);

  const handleBulkStatus = useCallback(async (
    selectedIds: number[],
    nextStatus: "new" | "dismissed"
  ) => {
    if (selectedIds.length === 0 || bulkUpdating) return;
    setBulkUpdating(true);
    try {
      let successCount = 0;
      for (const alertId of selectedIds) {
        try {
          await updateAlertStatus(alertId, nextStatus);
          successCount += 1;
        } catch {
          // Continue applying updates even if one alert fails.
        }
      }
      const failCount = selectedIds.length - successCount;
      setSelectedAlertIds(new Set());
      refreshAlerts();
      if (successCount > 0 && failCount === 0) {
        showToast(
          nextStatus === "dismissed"
            ? `${successCount} alert${successCount === 1 ? "" : "s"} updated to Dismissed.`
            : `${successCount} alert${successCount === 1 ? "" : "s"} restored.`
        );
      } else if (successCount > 0) {
        showToast(
          `${successCount} updated, ${failCount} failed.`
        );
      } else {
        showToast("Bulk update failed. Please retry.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Bulk update failed");
      showToast("Bulk update failed. Please retry.");
    } finally {
      setBulkUpdating(false);
    }
  }, [bulkUpdating, showToast, updateAlertStatus]);

  const handleBulkTrack = useCallback(async (selectedAlerts: UnifiedAlert[]) => {
    if (selectedAlerts.length === 0 || bulkUpdating || bulkTracking) return;
    setBulkTracking(true);
    try {
      const trackableAlerts = selectedAlerts.filter((alert) => !alert.topic_id);
      const alreadyTrackedCount = selectedAlerts.length - trackableAlerts.length;
      if (trackableAlerts.length === 0) {
        showToast("All selected alerts are already tracked.");
        return;
      }

      let successCount = 0;
      const failedAlertIds: number[] = [];

      for (let offset = 0; offset < trackableAlerts.length; offset += BULK_TRACK_CONCURRENCY) {
        const batch = trackableAlerts.slice(offset, offset + BULK_TRACK_CONCURRENCY);
        const settled = await Promise.allSettled(
          batch.map((alert) => promoteAlert(alert.id, false))
        );
        settled.forEach((result, index) => {
          const alertId = batch[index].id;
          if (result.status === "fulfilled" && result.value) {
            successCount += 1;
            return;
          }
          failedAlertIds.push(alertId);
        });
      }

      const failCount = failedAlertIds.length;
      if (successCount > 0) {
        refreshAlerts();
      }
      if (failCount === 0) {
        setSelectedAlertIds(new Set());
      } else {
        setSelectedAlertIds(new Set(failedAlertIds));
      }

      if (successCount > 0 && failCount === 0) {
        const skippedSuffix = alreadyTrackedCount > 0
          ? ` (${alreadyTrackedCount} already tracked)`
          : "";
        showToast(
          `${successCount} alert${successCount === 1 ? "" : "s"} tracked.${skippedSuffix}`
        );
      } else if (successCount > 0) {
        const skippedSuffix = alreadyTrackedCount > 0
          ? `, ${alreadyTrackedCount} already tracked`
          : "";
        showToast(
          `${successCount} tracked, ${failCount} failed${skippedSuffix}. Failed alerts remain selected.`
        );
      } else {
        const skippedSuffix = alreadyTrackedCount > 0
          ? ` ${alreadyTrackedCount} were already tracked.`
          : "";
        showToast(`Tracking selected alerts failed. Please retry.${skippedSuffix}`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Bulk track failed");
      showToast("Tracking selected alerts failed. Please retry.");
    } finally {
      setBulkTracking(false);
    }
  }, [BULK_TRACK_CONCURRENCY, bulkTracking, bulkUpdating, promoteAlert, showToast]);

  const handleTrackCategory = async (categoryId: number) => {
    try {
      await postJson("/api/kindle/categories/set-tracked", { track_ids: [categoryId], untrack_ids: [] });
      setCatRefreshKey((k) => k + 1);
      showToast("Category tracked.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to track category");
    }
  };

  const handleRefreshCorroboration = useCallback(async (alertId: number) => {
    if (refreshingAlertIdsRef.current.has(alertId)) return;
    refreshingAlertIdsRef.current.add(alertId);
    setRefreshingAlertIds((prev) => {
      const next = new Set(prev);
      next.add(alertId);
      return next;
    });

    try {
      await postJson(`/api/alerts/${alertId}/refresh-corroboration`);
      refreshAlerts();
      showToast("Corroboration refreshed.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to refresh corroboration");
      showToast("Corroboration refresh failed. Please retry.");
    } finally {
      refreshingAlertIdsRef.current.delete(alertId);
      setRefreshingAlertIds((prev) => {
        if (!prev.has(alertId)) return prev;
        const next = new Set(prev);
        next.delete(alertId);
        return next;
      });
    }
  }, [refreshAlerts, showToast]);

  const handleUndoStatus = useCallback(async () => {
    const pendingUndo = undoStateRef.current;
    if (!pendingUndo) return;
    try {
      await postJson(`/api/alerts/${pendingUndo.alertId}/status`, {
        status: pendingUndo.previousStatus,
      });
      refreshAlerts();
      showToast("Action undone.");
    } catch (err) {
      setUndoState(null);
      setError(err instanceof Error ? err.message : "Failed to undo action");
      showToast("Unable to undo. Please retry.");
    }
  }, [showToast]);

  useEffect(() => {
    alertsRef.current = alerts;
  }, [alerts]);

  useEffect(() => {
    focusedAlertIdRef.current = focusedAlertId;
  }, [focusedAlertId]);

  useEffect(() => {
    undoStateRef.current = undoState;
  }, [undoState]);

  useEffect(() => {
    const idsOnPage = new Set(alerts.map((alert) => alert.id));
    for (const key of Object.keys(alertRowRefs.current)) {
      const alertId = Number(key);
      if (!idsOnPage.has(alertId)) delete alertRowRefs.current[alertId];
    }
    setSelectedAlertIds((prev) => {
      if (prev.size === 0) return prev;
      const next = new Set<number>();
      for (const id of prev) {
        if (idsOnPage.has(id)) next.add(id);
      }
      return next.size === prev.size ? prev : next;
    });
    setFocusedAlertId((prev) => {
      if (alerts.length === 0) return null;
      if (prev != null && idsOnPage.has(prev)) return prev;
      return alerts[0].id;
    });
  }, [alerts]);

  useEffect(() => {
    if (focusedAlertId == null) return;
    const node = alertRowRefs.current[focusedAlertId];
    if (node) node.scrollIntoView({ block: "nearest" });
  }, [focusedAlertId]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
      if (isEditableTarget(event.target)) return;
      const key = event.key.toLowerCase();
      const currentAlerts = alertsRef.current;
      const currentFocusedAlertId = focusedAlertIdRef.current;

      if (key === "u") {
        if (undoStateRef.current) {
          event.preventDefault();
          void handleUndoStatus();
        }
        return;
      }

      if (alertsLoading) return;

      const isMoveDown = key === "j" || key === "arrowdown";
      const isMoveUp = key === "k" || key === "arrowup";
      if (isMoveDown || isMoveUp) {
        if (currentAlerts.length === 0) return;
        event.preventDefault();
        const currentIndex = currentFocusedAlertId != null
          ? currentAlerts.findIndex((alert) => alert.id === currentFocusedAlertId)
          : 0;
        const safeIndex = currentIndex >= 0 ? currentIndex : 0;
        const nextIndex = isMoveDown
          ? Math.min(safeIndex + 1, currentAlerts.length - 1)
          : Math.max(safeIndex - 1, 0);
        setFocusedAlertId(currentAlerts[nextIndex].id);
        return;
      }

      const activeAlert = currentFocusedAlertId != null
        ? currentAlerts.find((alert) => alert.id === currentFocusedAlertId) ?? currentAlerts[0]
        : currentAlerts[0];
      if (!activeAlert) return;

      if (key === "x") {
        event.preventDefault();
        handleToggleSelection(activeAlert.id);
      } else if (key === "d") {
        event.preventDefault();
        const nextStatus = activeAlert.status === "dismissed" ? "new" : "dismissed";
        void handleStatus(activeAlert.id, nextStatus, activeAlert.status);
      } else if (key === "t") {
        event.preventDefault();
        if (activeAlert.topic_id) navigate(`/topics/${activeAlert.topic_id}`);
        else void handlePromote(activeAlert.id);
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [alertsLoading, handlePromote, handleStatus, handleToggleSelection, handleUndoStatus, navigate]);

  useEffect(() => {
    if (!pageResetReadyRef.current) {
      pageResetReadyRef.current = true;
      return;
    }
    setPage(1);
  }, [activeTab, sortOrder, maxAgeDays, advancedFilterQuery]);

  const totalPages = Math.max(1, Math.ceil(alertTotal / PAGE_SIZE));
  const paginatedAlerts = alerts;
  const idsOnPage = paginatedAlerts.map((alert) => alert.id);
  const selectedAlerts = paginatedAlerts.filter((alert) => selectedAlertIds.has(alert.id));
  const selectedIds = selectedAlerts.map((alert) => alert.id);
  const selectedCount = selectedIds.length;
  const selectedTrackableCount = selectedAlerts.filter((alert) => !alert.topic_id).length;
  const allSelectedOnPage = paginatedAlerts.length > 0 && selectedCount === paginatedAlerts.length;

  const lastScanDate = counts["_last_scan_date"] as string | null | undefined;
  const scanStartedAtMs = scanStatus?.started_at != null ? toEpochMs(scanStatus.started_at) : null;
  const scanElapsedSeconds = scanStartedAtMs != null
    ? Math.max(0, Math.floor((scanNowMs - scanStartedAtMs) / 1000))
    : null;
  const scanStage = scanStatus?.stage?.trim() || inferScanStageFallback(scanLatestLine);
  const scanProgressText =
    scanStatus?.progress_current != null && scanStatus?.progress_total != null
      ? `${scanStatus.progress_current}/${scanStatus.progress_total}`
      : scanStatus?.command_total != null && scanStatus.command_total > 1
        ? `${scanStatus.command_index}/${scanStatus.command_total}`
        : null;
  const scanEtaText =
    scanStatus?.eta_seconds != null && scanStatus.eta_seconds > 0
      ? formatElapsed(scanStatus.eta_seconds)
      : null;
  const scanProgressMessage = scanStatus?.progress_message?.trim() || null;
  const scanSummary = scanStatus
    ? [
      `${scanStatus.line_count.toLocaleString()} log lines`,
      scanElapsedSeconds != null ? `${formatElapsed(scanElapsedSeconds)} elapsed` : null,
      scanProgressText ? `${scanProgressText} complete` : null,
      scanEtaText ? `~${scanEtaText} remaining` : null,
    ]
      .filter(Boolean)
      .join(" • ")
    : "Launching scan job...";
  const showLatestLogLine = scanLatestLine && scanLatestLine !== scanProgressMessage;
  // Skeletons are only for first paint; subsequent refetches keep content visible.
  const isInitialLoading = alertsLoading && !hasLoadedInitialAlerts;
  const isRefreshingAlerts = alertsLoading && hasLoadedInitialAlerts;
  const displayedAlertTab: TabId =
    paginatedAlerts.length > 0 && paginatedAlerts.every((alert) => alert.status === "dismissed")
      ? "dismissed"
      : "new";
  const listActionsDisabled = isRefreshingAlerts || bulkUpdating || bulkTracking;
  const keyboardHintDismissAction = displayedAlertTab === "dismissed" ? "d restore" : "d dismiss";
  const alertsLoadingLabel = activeTab === "dismissed" ? "Loading dismissed alerts..." : "Loading new alerts...";
  const scanDisabled = trackedCategoriesLoading || trackedCategoriesError || trackedCategories.length === 0;
  const trackedCategoriesLabel = trackedCategoriesLoading
    ? "Loading categories..."
    : `${trackedCategories.length} categories tracked`;
  const showTrackedCategoriesEmptyState =
    !trackedCategoriesLoading && !trackedCategoriesError && trackedCategories.length === 0;

  if (isInitialLoading) {
    return (
      <section className="page">
        <PageHeader
          eyebrow="Scan"
          title="Kindle signals first"
          subtitle="Loading latest Kindle signals..."
        />
        <div className="grid grid-4">
          <SkeletonCard count={4} />
        </div>
        <div className="card">
          <SkeletonText width="24%" />
          <div style={{ marginTop: "0.8rem", display: "grid", gap: "0.6rem" }}>
            <SkeletonText width="100%" />
            <SkeletonText width="92%" />
            <SkeletonText width="96%" />
            <SkeletonText width="90%" />
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="page">
      <PageHeader
        eyebrow="Scan"
        title="Kindle signals first"
        subtitle="Start with fresh Kindle spikes, then open a topic to corroborate with other sources."
        actions={
          <>
            {lastScanDate && (
              <span className="chip muted">Last scan: {relativeDate(lastScanDate)}</span>
            )}
            <button className="button ghost" onClick={() => setScanOpen((v) => !v)}>
              {scanOpen ? "Hide settings" : "Scan settings"}
            </button>
            <button
              className="button"
              onClick={() => handleScan(false)}
              disabled={isScanning || !!jobId || scanDisabled}
            >
              {jobId ? "Scan running..." : isScanning ? "Starting..." : "Run Kindle scan"}
            </button>
            {scanMessage && (
              <button
                className="button ghost"
                onClick={() => handleScan(true)}
                disabled={isScanning || !!jobId}
              >
                Force Re-scan
              </button>
            )}
          </>
        }
      />

      {scanMessage && (
        <div className="callout">
          <span>{scanMessage}. Re-scanning will consume Keepa API tokens for no new data.</span>
        </div>
      )}

      {scanOpen && (
        <div className="card" style={{ marginBottom: "1rem" }}>
          <p className="muted" style={{ marginBottom: "0.75rem" }}>
            Pulls top N bestsellers from tracked Kindle categories via Keepa API, stores BSR history, and then flags organic spikes for review.
          </p>
          <div style={{ display: "flex", gap: "1rem", alignItems: "flex-end", flexWrap: "wrap" }}>
            <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
              <span className="muted">Top N</span>
              <input
                type="number"
                min={1}
                max={500}
                value={topN}
                onChange={(e) => setTopN(Math.max(1, Math.min(500, Number(e.target.value))))}
                style={{ width: "5rem" }}
              />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
              <span className="muted">Category</span>
              <select
                value={selectedCategoryId ?? ""}
                onChange={(e) => setSelectedCategoryId(e.target.value ? Number(e.target.value) : null)}
              >
                <option value="">All tracked categories</option>
                {trackedCategories.map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {catLabel(cat)}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div style={{ marginTop: "1rem", display: "flex", alignItems: "center", gap: "1rem", flexWrap: "wrap" }}>
            <span className="muted">{trackedCategoriesLabel}</span>
            <button
              className="button ghost"
              style={{ fontSize: "0.85rem" }}
              onClick={() => navigate("/kindle/categories")}
            >
              Manage categories
            </button>
            {!allCategoriesLoading && !allCategoriesError && untrackedCategories.length > 0 && (
              <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                <select ref={addCategoryRef} defaultValue="" style={{ fontSize: "0.85rem" }}>
                  <option value="" disabled>Quick add...</option>
                  {untrackedCategories.map((cat) => (
                    <option key={cat.id} value={cat.id}>{catLabel(cat)}</option>
                  ))}
                </select>
                <button
                  className="button ghost"
                  style={{ fontSize: "0.85rem" }}
                  onClick={() => {
                    const el = addCategoryRef.current;
                    if (el?.value) {
                      handleTrackCategory(Number(el.value));
                      el.value = "";
                    }
                  }}
                >
                  Track
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {showTrackedCategoriesEmptyState && (
        <div className="callout" style={{ marginBottom: "1rem" }}>
          <strong>No categories tracked.</strong>
          <span> Add at least one Kindle category to start scanning.</span>
          {!scanOpen && (
            <button className="button ghost" style={{ marginLeft: "0.5rem", fontSize: "0.85rem" }} onClick={() => setScanOpen(true)}>
              Open settings
            </button>
          )}
        </div>
      )}

      {(isScanning || !!jobId) && (
        <div
          className="callout"
          style={{
            marginBottom: "1rem",
            borderColor: "rgba(43, 154, 139, 0.35)",
            background: "var(--accent-soft)",
            gap: "0.5rem",
          }}
        >
          <div className="row-between" style={{ alignItems: "center" }}>
            <strong>{scanStage}</strong>
            <span className={`status-tag ${scanStatus?.status ?? ""}`}>
              {scanStatus?.status ?? (isScanning ? "starting" : "running")}
            </span>
          </div>
          <span className="muted" style={{ fontSize: "0.85rem" }}>
            {scanSummary}
          </span>
          {scanProgressMessage && (
            <span className="muted" style={{ fontSize: "0.8rem", opacity: 0.9 }}>
              {scanProgressMessage}
            </span>
          )}
          {showLatestLogLine && (
            <code style={{ fontSize: "0.75rem", opacity: 0.85 }}>
              {scanLatestLine}
            </code>
          )}
        </div>
      )}

      {error && (
        <div className="callout error">
          <strong>Backend unavailable.</strong>
          <span>{error}</span>
        </div>
      )}

      {toastMessage && (
        <div
          className="callout"
          role="status"
          aria-live="polite"
          aria-atomic="true"
          style={{
            marginBottom: "1rem",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "0.75rem",
          }}
        >
          <span>{toastMessage}</span>
          {undoState && (
            <button
              className="button ghost"
              style={{ fontSize: "0.85rem" }}
              onClick={handleUndoStatus}
            >
              Undo
            </button>
          )}
        </div>
      )}

      <JobConsole jobId={jobId} onDone={handleScanDone} onUpdate={handleScanUpdate} />

      <BookSearchBar onNavigate={(topicId) => navigate(`/topics/${topicId}`)} />

      {Object.keys(triageSummary).length > 0 && (
        <div className="triage-summary-bar">
          {(["high", "medium", "noise"] as const).map((status) => {
            const entry = triageSummary[status];
            if (!entry?.count) return null;
            const labels: Record<string, string> = {
              high: "High confidence",
              medium: "Medium",
              noise: "Filtered",
            };
            const classes: Record<string, string> = {
              high: "triage-pill high",
              medium: "triage-pill medium",
              noise: "triage-pill noise",
            };
            return (
              <button
                key={status}
                className={`${classes[status]}${appliedFilters.triage === status ? " is-active" : ""}`}
                onClick={() => {
                  const nextTriage = appliedFilters.triage === status ? "" : status;
                  setPendingFilters((prev) => ({ ...prev, triage: nextTriage }));
                  setAppliedFilters((prev) => ({ ...prev, triage: nextTriage }));
                }}
              >
                {entry.count} {labels[status]}
              </button>
            );
          })}
        </div>
      )}

      <div className="row-between" style={{ alignItems: "center", gap: "0.75rem" }}>
        <div className="tabs">
          {TABS.map((tab) => (
            <button
              key={tab.id}
              className={`tab${activeTab === tab.id ? " is-active" : ""}`}
              onClick={() => setActiveTab(tab.id)}
              disabled={isRefreshingAlerts}
            >
              {tab.label}
              <span className="chip muted">{countsLoading ? "--" : (counts[tab.id] ?? 0)}</span>
            </button>
          ))}
        </div>
        <span className="chip muted" style={{ whiteSpace: "nowrap" }}>
          Tracked IPs: {trackedIpCount != null ? trackedIpCount.toLocaleString() : "--"}
        </span>
      </div>
      <p className="muted" style={{ fontSize: "0.8rem", marginTop: "-1rem" }}>
        Shortcuts: ↑/↓ (or j/k) move, x select, {keyboardHintDismissAction}, t track/open, u undo.
      </p>

      <div className="card" aria-busy={isRefreshingAlerts}>
          <div className="row-between">
            <h3>Signals</h3>
            <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
              <select
                value={maxAgeDays}
                onChange={(e) => setMaxAgeDays(Number(e.target.value))}
                style={{ fontSize: "0.85rem" }}
                disabled={isRefreshingAlerts}
              >
                {AGE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
              <select
                value={sortOrder}
                onChange={(e) => setSortOrder(e.target.value as SortOrder)}
                style={{ fontSize: "0.85rem" }}
                disabled={isRefreshingAlerts}
              >
                {SORT_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
              <button className="button ghost" onClick={refreshAlerts}>
                Refresh
              </button>
              {isRefreshingAlerts && (
                <span className="chip muted" role="status" aria-live="polite" aria-atomic="true">
                  Refreshing...
                </span>
              )}
              <button
                className="button ghost"
                onClick={() => setFiltersOpen((v) => !v)}
                style={{ fontSize: "0.85rem" }}
              >
                {filtersOpen ? "Hide filters" : "Filters"}
              </button>
            </div>
          </div>

          {filtersOpen && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", margin: "0.5rem 0 0.75rem", padding: "0.75rem", background: "var(--bg-soft, #f9f9f9)", borderRadius: "8px" }}>
              <label style={{ display: "flex", flexDirection: "column", gap: "0.2rem", fontSize: "0.85rem" }}>
                <span className="muted">Spike type</span>
                <select
                  value={pendingFilters.spikeType}
                  onChange={(e) => setPendingFilters((prev) => ({ ...prev, spikeType: e.target.value }))}
                >
                  {SPIKE_TYPE_OPTIONS.map((opt) => (
                    <option key={opt.value || "all"} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </label>
              <div style={{ display: "flex", flexDirection: "column", gap: "0.2rem", fontSize: "0.85rem" }}>
                <label htmlFor={categoryInputId} className="muted">Category</label>
                <div style={{ minWidth: "15rem", display: "grid", gap: "0.35rem", position: "relative" }}>
                  <input
                    id={categoryInputId}
                    type="text"
                    role="combobox"
                    aria-autocomplete="list"
                    aria-expanded={showCategorySuggestions}
                    aria-controls={showCategorySuggestions ? categoryListboxId : undefined}
                    aria-activedescendant={
                      showCategorySuggestions && hasCategoryMatches
                        ? categoryOptionId(categoryHighlight)
                        : undefined
                    }
                    value={categorySearch}
                    onChange={(e) => setCategorySearch(e.target.value)}
                    onKeyDown={handleCategoryKeyDown}
                    onFocus={() => setCategoryFocused(true)}
                    onBlur={() => setCategoryFocused(false)}
                    placeholder={allCategoriesLoading ? "Loading categories..." : "Browse or type a category"}
                    disabled={allCategoriesLoading || allCategoriesError}
                    autoComplete="off"
                  />
                  {pendingFilters.categoryNames.length > 0 && (
                    <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem" }}>
                      {pendingFilters.categoryNames.map((categoryName) => (
                        <span
                          key={categoryName}
                          className="chip"
                          style={{ display: "inline-flex", alignItems: "center", gap: "0.25rem" }}
                        >
                          {categoryName}
                          <button
                            type="button"
                            className="button ghost"
                            aria-label={`Remove ${categoryName}`}
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={() => removePendingCategoryFilter(categoryName)}
                            style={{ padding: "0.05rem 0.35rem", fontSize: "0.75rem", minHeight: "auto" }}
                          >
                            x
                          </button>
                        </span>
                      ))}
                    </div>
                  )}
                  {showCategorySuggestions && isCategorySearchActive && categorySuggestions.length >= 2 && (
                    <button
                      type="button"
                      className="button ghost"
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => addAllPendingCategoryFilters(categorySuggestions)}
                      style={{ justifyContent: "flex-start", fontSize: "0.78rem", padding: "0.2rem 0.4rem" }}
                    >
                      Add all {categorySuggestions.length} matches
                    </button>
                  )}
                  {showCategorySuggestions && (
                    <ul
                      id={categoryListboxId}
                      role="listbox"
                      aria-label="Category suggestions"
                      style={{
                        listStyle: "none",
                        margin: 0,
                        padding: 0,
                        display: "grid",
                        gap: "0.15rem",
                        maxHeight: "12rem",
                        overflowY: "auto",
                      }}
                    >
                      {hasCategoryMatches
                        ? categorySuggestions.map((categoryName, index) => {
                            const isHighlighted = index === categoryHighlight;
                            return (
                              <li
                                key={categoryName}
                                id={categoryOptionId(index)}
                                role="option"
                                aria-selected={isHighlighted}
                                onMouseDown={(e) => e.preventDefault()}
                                onMouseEnter={() => setCategoryHighlight(index)}
                                onClick={() => addPendingCategoryFilter(categoryName)}
                                style={{
                                  padding: "0.25rem 0.5rem",
                                  fontSize: "0.82rem",
                                  cursor: "pointer",
                                  borderRadius: "4px",
                                  background: isHighlighted ? "rgba(255,255,255,0.08)" : "transparent",
                                }}
                              >
                                {categoryName}
                              </li>
                            );
                          })
                        : (
                          <li
                            role="option"
                            aria-selected={false}
                            aria-disabled
                            className="muted"
                            style={{ padding: "0.25rem 0.5rem", fontSize: "0.82rem" }}
                          >
                            {isCategorySearchActive ? "No matches" : "All categories added"}
                          </li>
                        )}
                    </ul>
                  )}
                </div>
              </div>
              <label style={{ display: "flex", flexDirection: "column", gap: "0.2rem", fontSize: "0.85rem" }}>
                <span className="muted">Min improvement</span>
                <input
                  type="number"
                  value={pendingFilters.minImprovement}
                  onChange={(e) => setPendingFilters((prev) => ({ ...prev, minImprovement: e.target.value }))}
                  placeholder="e.g. 50"
                  style={{ width: "5rem" }}
                />
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: "0.2rem", fontSize: "0.85rem" }}>
                <span className="muted">Max BSR</span>
                <input
                  type="number"
                  value={pendingFilters.maxBsr}
                  onChange={(e) => setPendingFilters((prev) => ({ ...prev, maxBsr: e.target.value }))}
                  placeholder="e.g. 10000"
                  style={{ width: "6rem" }}
                />
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: "0.2rem", fontSize: "0.85rem" }}>
                <span className="muted">Kindle Unlimited (KU)</span>
                <select
                  value={pendingFilters.ku == null ? "" : String(pendingFilters.ku)}
                  onChange={(e) => setPendingFilters((prev) => ({
                    ...prev,
                    ku: e.target.value === "" ? null : e.target.value === "true",
                  }))}
                >
                  <option value="">Any</option>
                  <option value="true">In KU</option>
                  <option value="false">Not in KU</option>
                </select>
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: "0.2rem", fontSize: "0.85rem" }}>
                <span className="muted">Confidence</span>
                <select
                  value={pendingFilters.triage}
                  onChange={(e) => setPendingFilters((prev) => ({ ...prev, triage: e.target.value }))}
                >
                  {TRIAGE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                  ))}
                </select>
              </label>
              <button
                className="button"
                style={{ alignSelf: "flex-end", fontSize: "0.8rem" }}
                onClick={() => {
                  setAppliedFilters({ ...pendingFilters });
                  setCategorySearch("");
                }}
                disabled={!hasPendingFilterChanges || isRefreshingAlerts}
              >
                Apply filters
              </button>
              <button
                className="button ghost"
                style={{ alignSelf: "flex-end", fontSize: "0.8rem" }}
                onClick={() => {
                  const cleared = defaultAdvancedFilters();
                  setPendingFilters(cleared);
                  setAppliedFilters(cleared);
                  setCategorySearch("");
                }}
              >
                Clear filters
              </button>
              <div style={{ flexBasis: "100%", fontSize: "0.78rem" }} className="muted">
                Spike type: <strong>Organic</strong> means BSR rose without obvious promo pricing.
                <strong> Promo-driven</strong> means likely discount-triggered movement.
                <strong> KU</strong> = Kindle Unlimited eligibility.
              </div>
            </div>
          )}

          {isRefreshingAlerts && (
            <div
              className="callout"
              role="status"
              aria-live="polite"
              aria-atomic="true"
              style={{ marginBottom: "0.75rem", gap: "0.35rem" }}
            >
              <strong>{alertsLoadingLabel}</strong>
              <span className="muted">The current list will update automatically when the request finishes.</span>
            </div>
          )}

          <div
            style={{
              opacity: isRefreshingAlerts ? 0.62 : 1,
              pointerEvents: isRefreshingAlerts ? "none" : undefined,
              transition: "opacity 140ms ease",
            }}
          >
          {!alerts.length && <div className="empty">No {activeTab} alerts.</div>}

          {alertTotal > 0 && (
            <p className="muted" style={{ fontSize: "0.85rem", margin: "0.25rem 0 0.5rem" }}>
              Showing {(page - 1) * PAGE_SIZE + 1}--{Math.min(page * PAGE_SIZE, alertTotal)} of {alertTotal} alerts
            </p>
          )}

          {paginatedAlerts.length > 0 && (
            <div className="callout" style={{ marginBottom: "0.75rem", padding: "0.7rem 0.9rem", gap: "0.5rem" }}>
              <div className="row-between" style={{ flexWrap: "wrap", gap: "0.6rem" }}>
                <div style={{ display: "inline-flex", alignItems: "center", gap: "0.7rem", flexWrap: "wrap" }}>
                  <CheckboxField
                    checked={allSelectedOnPage}
                    onChange={(e) => handleSelectPage(e.target.checked, idsOnPage)}
                    disabled={listActionsDisabled}
                    stopClickPropagation
                    style={{ fontSize: "0.85rem" }}
                  >
                    Select page
                  </CheckboxField>
                  <span className="muted" style={{ fontSize: "0.85rem" }}>
                    {selectedCount} selected
                  </span>
                </div>
                <div className="button-row" style={{ flexWrap: "wrap" }}>
                  <button
                    className="button"
                    onClick={() => handleBulkTrack(selectedAlerts)}
                    disabled={selectedTrackableCount === 0 || listActionsDisabled}
                    title={selectedTrackableCount === 0 ? "Selected alerts are already tracked" : undefined}
                  >
                    {bulkTracking ? "Tracking..." : "Track selected"}
                  </button>
                  {displayedAlertTab === "dismissed" ? (
                    <button
                      className="button ghost"
                      onClick={() => handleBulkStatus(selectedIds, "new")}
                      disabled={selectedCount === 0 || listActionsDisabled}
                    >
                      {bulkUpdating ? "Applying..." : "Restore selected"}
                    </button>
                  ) : (
                    <button
                      className="button ghost"
                      onClick={() => handleBulkStatus(selectedIds, "dismissed")}
                      disabled={selectedCount === 0 || listActionsDisabled}
                    >
                      {bulkUpdating ? "Applying..." : "Dismiss selected"}
                    </button>
                  )}
                  <button
                    className="button ghost"
                    onClick={() => setSelectedAlertIds(new Set())}
                    disabled={selectedCount === 0 || listActionsDisabled}
                  >
                    Clear
                  </button>
                </div>
              </div>
            </div>
          )}

          <div
            className="alert-list"
            aria-busy={isRefreshingAlerts}
          >
            {paginatedAlerts.map((alert) => (
              <div
                key={alert.id}
                ref={(node) => {
                  if (node) alertRowRefs.current[alert.id] = node;
                  else delete alertRowRefs.current[alert.id];
                }}
                onMouseEnter={() => setFocusedAlertId(alert.id)}
                onClickCapture={() => setFocusedAlertId(alert.id)}
                style={{
                  borderRadius: "18px",
                  outline: focusedAlertId === alert.id ? "2px solid var(--accent)" : "2px solid transparent",
                  outlineOffset: "1px",
                  transition: "outline-color 140ms ease",
                }}
              >
                <UnifiedAlertCard
                  alert={alert}
                  hiddenCorroborationSources={["instagram"]}
                  headerControl={(
                    <CheckboxField
                      className="checkbox-field--subtle"
                      checked={selectedAlertIds.has(alert.id)}
                      onChange={() => handleToggleSelection(alert.id)}
                      disabled={listActionsDisabled}
                      aria-label={`Select alert ${alert.id}`}
                      stopClickPropagation
                      style={{ fontSize: "0.75rem", opacity: 0.85 }}
                    >
                      Select
                    </CheckboxField>
                  )}
                  actions={
                    <>
                      {alert.status !== "dismissed" && (
                        <>
                          <button
                            className="button ghost"
                            onClick={() => handleRefreshCorroboration(alert.id)}
                            disabled={listActionsDisabled || refreshingAlertIds.has(alert.id)}
                          >
                            {refreshingAlertIds.has(alert.id) ? "Refreshing..." : "Refresh corroboration"}
                          </button>
                        </>
                      )}
                      {alert.topic_id ? (
                        <button
                          className="button"
                          onClick={() => navigate(`/topics/${alert.topic_id}`)}
                          disabled={listActionsDisabled}
                        >
                          Open topic
                        </button>
                      ) : (
                        <button
                          className="button"
                          onClick={() => handlePromote(alert.id)}
                          disabled={listActionsDisabled}
                        >
                          Track
                        </button>
                      )}
                      {alert.status === "dismissed" ? (
                        <button
                          className="button ghost"
                          onClick={() => handleStatus(alert.id, "new", alert.status)}
                          disabled={listActionsDisabled}
                        >
                          Restore
                        </button>
                      ) : (
                        <button
                          className="button ghost"
                          onClick={() => handleStatus(alert.id, "dismissed", alert.status)}
                          disabled={listActionsDisabled}
                        >
                          Dismiss
                        </button>
                      )}
                    </>
                  }
                />
              </div>
            ))}
          </div>

          {totalPages > 1 && (
            <nav aria-label="Pagination" style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "0.35rem", marginTop: "1rem", flexWrap: "wrap" }}>
              <button className="button ghost" disabled={isRefreshingAlerts || page <= 1} onClick={() => setPage(1)} title="First page" aria-label="First page">
                &laquo;
              </button>
              <button className="button ghost" disabled={isRefreshingAlerts || page <= 1} onClick={() => setPage((p) => p - 1)}>
                Prev
              </button>
              {(() => {
                const pages: (number | "...")[] = [];
                if (totalPages <= 7) {
                  for (let i = 1; i <= totalPages; i++) pages.push(i);
                } else {
                  pages.push(1);
                  if (page > 3) pages.push("...");
                  for (let i = Math.max(2, page - 1); i <= Math.min(totalPages - 1, page + 1); i++) pages.push(i);
                  if (page < totalPages - 2) pages.push("...");
                  pages.push(totalPages);
                }
                return pages.map((p, idx) =>
                  p === "..." ? (
                    <span key={`ellipsis-${idx}`} className="muted" style={{ padding: "0 0.15rem" }}>&hellip;</span>
                  ) : (
                    <button
                      key={p}
                      className={`button ghost${p === page ? " active" : ""}`}
                      style={{
                        minWidth: "2rem",
                        fontWeight: p === page ? 700 : 400,
                        textDecoration: p === page ? "underline" : "none",
                      }}
                      disabled={isRefreshingAlerts}
                      aria-current={p === page ? "page" : undefined}
                      aria-label={`Page ${p}`}
                      onClick={() => setPage(p)}
                    >
                      {p}
                    </button>
                  )
                );
              })()}
              <button className="button ghost" disabled={isRefreshingAlerts || page >= totalPages} onClick={() => setPage((p) => p + 1)}>
                Next
              </button>
              <button className="button ghost" disabled={isRefreshingAlerts || page >= totalPages} onClick={() => setPage(totalPages)} title="Last page" aria-label="Last page">
                &raquo;
              </button>
              <form
                style={{ display: "inline-flex", alignItems: "center", gap: "0.3rem", marginLeft: "0.5rem" }}
                onSubmit={(e) => {
                  e.preventDefault();
                  const input = (e.target as HTMLFormElement).elements.namedItem("goPage") as HTMLInputElement;
                  const val = parseInt(input.value, 10);
                  if (val >= 1 && val <= totalPages) {
                    setPage(val);
                    input.value = "";
                  }
                }}
              >
                <input
                  name="goPage"
                  type="number"
                  min={1}
                  max={totalPages}
                  placeholder={`${page}`}
                  disabled={isRefreshingAlerts}
                  aria-label="Go to page"
                  style={{ width: "3.5rem", fontSize: "0.85rem", textAlign: "center" }}
                />
                <button type="submit" className="button ghost" style={{ fontSize: "0.8rem" }} disabled={isRefreshingAlerts}>Go</button>
              </form>
            </nav>
          )}
          </div>
        </div>
    </section>
  );
}
