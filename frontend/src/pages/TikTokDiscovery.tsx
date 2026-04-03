import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { getJson, postJson, putJson, deleteJson } from "../lib/api";
import { bookSearchUrls } from "../lib/bookLinks";
import { usePersistedJobId } from "../hooks/usePersistedJobId";
import type {
  JobStatus,
  TikTokBookMention,
  TikTokCreator,
  TikTokHashtagGroup,
  TikTokGroupStats,
  TikTokKeywordTimelinePoint,
  TikTokPost,
  TikTokTimelinePoint,
  TikTokHashtagTimelinePoint,
  TikTokTrendingBook,
  TikTokSpikingBook,
  UnifiedAlert,
} from "../lib/types";
import TikTokCreators from "../components/TikTokCreators";
import TikTokBookDetail from "../components/TikTokBookDetail";
import JobConsole from "../components/JobConsole";
import ChartBoundary from "../components/ChartBoundary";
import LineChart from "../components/LineChart";
import PageHeader from "../components/PageHeader";
import { SkeletonCard, SkeletonText } from "../components/Skeleton";
import UnifiedAlertCard from "../components/UnifiedAlertCard";
import { normalizeTikTokGroupIds } from "../lib/tiktok";

const HASHTAG_COLORS = [
  "#e74c3c",
  "#3498db",
  "#2ecc71",
  "#9b59b6",
  "#f39c12",
  "#1abc9c",
  "#e67e22",
  "#34495e",
  "#d35400",
  "#8e44ad",
];

const GROUP_PRESETS: Record<string, { name: string; hashtags: string[] }[]> = {
  Food: [
    {
      name: "Barbecue",
      hashtags: [
        "bbq",
        "barbecue",
        "pitmaster",
        "smokedmeat",
        "brisket",
        "grilling",
      ],
    },
    {
      name: "Home Baking",
      hashtags: [
        "homebaking",
        "baking",
        "bakingfromscratch",
        "homebaker",
        "sourdough",
        "bakingtok",
      ],
    },
    {
      name: "Pro Baking",
      hashtags: [
        "pastry",
        "pastrychef",
        "bakerylife",
        "cakedecorating",
        "customcakes",
      ],
    },
  ],
  Home: [
    {
      name: "US Real Estate",
      hashtags: [
        "realestate",
        "realestatetiktok",
        "househunting",
        "firsttimehomebuyer",
        "dreamhome",
      ],
    },
    {
      name: "Family Reno",
      hashtags: [
        "homerenovation",
        "fixerupper",
        "houseflip",
        "familybusiness",
        "beforeandafter",
        "diyrenovation",
      ],
    },
  ],
  Romance: [
    {
      name: "Romance BookTok",
      hashtags: [
        "romancebooks",
        "romancebooktok",
        "romancereads",
        "bookboyfriend",
      ],
    },
    {
      name: "Spicy / Erotica",
      hashtags: [
        "spicybooktok",
        "spicybooks",
        "smutbooks",
        "spicyromance",
        "steamyromance",
      ],
    },
    {
      name: "Women in Peril",
      hashtags: [
        "romanticsuspense",
        "darkromance",
        "darkromancebooks",
        "thrillerbooks",
        "mafiaromance",
      ],
    },
    {
      name: "Black Romance",
      hashtags: [
        "blackromance",
        "blackromancebooks",
        "blackbooktok",
        "blackafbooktok",
        "urbanromance",
      ],
    },
    {
      name: "Hallmark Romance",
      hashtags: [
        "cleanromance",
        "smalltownromance",
        "cozyromance",
        "hallmarkromance",
        "romcom",
        "grumpysunshine",
      ],
    },
    {
      name: "Romantasy",
      hashtags: ["romantasy", "romantasybooktok", "fantasyromance"],
    },
  ],
  "BookTok General": [
    {
      name: "General BookTok",
      hashtags: [
        "booktok",
        "bookrecommendations",
        "bookrecs",
        "readersoftiktok",
      ],
    },
    {
      name: "KU / Indie",
      hashtags: [
        "kindleunlimited",
        "indiebooks",
        "indieauthor",
        "selfpublished",
      ],
    },
    {
      name: "Tropes",
      hashtags: [
        "forcedproximity",
        "grumpysunshine",
        "foundfamily",
        "slowburn",
        "secondchance",
        "enemiestolovers",
      ],
    },
  ],
};

type SelectedTikTokBook = {
  title: string;
  groupIds: number[];
  groupOptions?: Array<{ id: number; name: string }>;
};

type DiscoveryHighlightSection = "spiking" | "trending";

function parseInboxGroupIds(searchParams: URLSearchParams): number[] {
  return searchParams
    .getAll("group_id")
    .map((value) => Number.parseInt(value, 10))
    .filter((value) => Number.isInteger(value) && value > 0);
}

function normalizeDiscoveryTitle(value: string | null | undefined): string {
  return (value ?? "").trim().toLowerCase();
}

function TikTokDiscoveryLoadingShell() {
  return (
    <>
      <TikTokDiscoveryInsightsLoadingShell />
      <div className="grid grid-2 tiktok-operations-grid" aria-hidden="true">
        <div className="card">
          <SkeletonText width="12rem" />
          <div style={{ marginTop: "0.75rem" }}>
            <SkeletonText width="84%" />
          </div>
          <div style={{ marginTop: "1rem" }}>
            <SkeletonCard count={1} />
          </div>
        </div>
        <div className="card">
          <SkeletonText width="14rem" />
          <div style={{ marginTop: "0.75rem" }}>
            <SkeletonText width="78%" />
          </div>
          <div style={{ marginTop: "1rem" }}>
            <SkeletonCard count={1} />
          </div>
        </div>
      </div>
      <div className="card" aria-hidden="true">
        <SkeletonText width="13rem" />
        <div style={{ marginTop: "0.75rem" }}>
          <SkeletonText width="86%" />
        </div>
        <div style={{ marginTop: "1rem" }}>
          <SkeletonCard count={2} />
        </div>
      </div>
    </>
  );
}

function TikTokDiscoveryInsightsLoadingShell() {
  return (
    <>
      <div className="tiktok-summary-grid" aria-hidden="true">
        <SkeletonCard count={4} />
      </div>
      <div className="card accent" aria-hidden="true">
        <SkeletonText width="11rem" />
        <div style={{ marginTop: "0.75rem" }}>
          <SkeletonText width="88%" />
        </div>
        <div style={{ marginTop: "0.5rem" }}>
          <SkeletonText width="72%" />
        </div>
        <div style={{ marginTop: "1rem" }}>
          <SkeletonCard count={1} />
        </div>
      </div>
    </>
  );
}

export default function TikTokDiscovery() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const triageParam = searchParams.get("triage_status");
  const [groups, setGroups] = useState<TikTokHashtagGroup[]>([]);
  const [groupStats, setGroupStats] = useState<TikTokGroupStats[]>([]);
  const [jobId, setJobId] = usePersistedJobId("tiktok-discovery");
  const [triageAlerts, setTriageAlerts] = useState<UnifiedAlert[]>([]);
  const [triageLoading, setTriageLoading] = useState(false);

  const [newGroupName, setNewGroupName] = useState("");
  const [newGroupHashtags, setNewGroupHashtags] = useState("");

  const [editingId, setEditingId] = useState<number | null>(null);
  const [editName, setEditName] = useState("");
  const [editHashtags, setEditHashtags] = useState("");

  const [expandedGroupId, setExpandedGroupId] = useState<number | null>(null);
  const [timeline, setTimeline] = useState<TikTokTimelinePoint[]>([]);
  const [hashtagTimeline, setHashtagTimeline] = useState<
    Record<string, TikTokHashtagTimelinePoint[]>
  >({});
  const [topPosts, setTopPosts] = useState<TikTokPost[]>([]);
  const [bookMentions, setBookMentions] = useState<TikTokBookMention[]>([]);
  const [creators, setCreators] = useState<TikTokCreator[]>([]);
  const [keywordTimeline, setKeywordTimeline] = useState<
    TikTokKeywordTimelinePoint[]
  >([]);
  const [chartMode, setChartMode] = useState<"combined" | "per-hashtag">(
    "combined",
  );

  const [showPresets, setShowPresets] = useState(false);
  const [scanMode, setScanMode] = useState<"all" | "single">("all");
  const [scanGroupId, setScanGroupId] = useState<number | null>(null);
  const [selectedBook, setSelectedBook] = useState<SelectedTikTokBook | null>(
    null,
  );
  const [trendingBooks, setTrendingBooks] = useState<TikTokTrendingBook[]>([]);
  const [trendingSort, setTrendingSort] = useState<"velocity" | "recency">(
    "velocity",
  );
  const [spikingBooks, setSpikingBooks] = useState<TikTokSpikingBook[]>([]);
  const [isSetupLoading, setIsSetupLoading] = useState(true);
  const [isDiscoveryLoading, setIsDiscoveryLoading] = useState(true);
  const [isRefreshingCore, setIsRefreshingCore] = useState(false);
  const [inboxNotice, setInboxNotice] = useState<string | null>(null);
  const [highlightedDiscovery, setHighlightedDiscovery] = useState<{
    section: DiscoveryHighlightSection;
    title: string;
  } | null>(null);
  const [jobStatus, setJobStatus] = useState<JobStatus | null>(null);
  const [jobLatestLine, setJobLatestLine] = useState<string | null>(null);
  const [jobKind, setJobKind] = useState<"scan" | "warmup" | null>(null);
  const [jobWarmupGroupId, setJobWarmupGroupId] = useState<number | null>(null);
  const [isStartingScan, setIsStartingScan] = useState(false);
  const [startingWarmupGroupId, setStartingWarmupGroupId] = useState<number | null>(null);

  const [completedKey, setCompletedKey] = useState(0);
  const refreshKey = completedKey;
  const processedInboxQueryRef = useRef<string | null>(null);
  const spikingRowRefs = useRef<Record<string, HTMLTableRowElement | null>>({});
  const trendingRowRefs = useRef<Record<string, HTMLTableRowElement | null>>({});

  const handleJobUpdate = useCallback((status: JobStatus) => {
    setJobStatus(status);
    if (status.lines.length > 0) {
      setJobLatestLine(status.lines[status.lines.length - 1]);
    }
    setIsStartingScan(false);
    setStartingWarmupGroupId(null);
  }, []);

  const handleJobDone = useCallback((status: JobStatus) => {
    handleJobUpdate(status);
    setJobId(null);
    setJobStatus(null);
    setJobLatestLine(null);
    setJobKind(null);
    setJobWarmupGroupId(null);
    setCompletedKey((k) => k + 1);
  }, [handleJobUpdate]);

  const fetchGroupsData = async () => {
    const [gResp, sResp] = await Promise.all([
      getJson<{ items: TikTokHashtagGroup[] }>("/api/tiktok/groups").catch(
        () => ({ items: [] }),
      ),
      getJson<{ items: TikTokGroupStats[] }>("/api/tiktok/groups/stats").catch(
        () => ({ items: [] }),
      ),
    ]);
    return { groups: gResp.items, groupStats: sResp.items };
  };

  const refreshGroups = async () => {
    const resp = await fetchGroupsData();
    setGroups(resp.groups);
    setGroupStats(resp.groupStats);
  };

  useEffect(() => {
    let cancelled = false;

    const loadCoreData = async () => {
      const isFirstLoad = isSetupLoading || isDiscoveryLoading;

      if (!isFirstLoad) {
        setIsRefreshingCore(true);
      }

      const groupsPromise = fetchGroupsData();
      const discoveryPromise = Promise.all([
        getJson<{ items: TikTokTrendingBook[] }>(
          `/api/tiktok/books/trending?sort=${trendingSort}`,
        ).catch(() => ({ items: [] })),
        getJson<{ items: TikTokSpikingBook[] }>(
          "/api/tiktok/books/spiking",
        ).catch(() => ({ items: [] })),
      ]);

      groupsPromise.then((groupsResp) => {
        if (cancelled) return;
        setGroups(groupsResp.groups);
        setGroupStats(groupsResp.groupStats);
        setIsSetupLoading(false);
      });

      discoveryPromise.then(([trendingResp, spikingResp]) => {
        if (cancelled) return;
        setTrendingBooks(trendingResp.items);
        setSpikingBooks(spikingResp.items);
        setIsDiscoveryLoading(false);
      });

      await Promise.allSettled([groupsPromise, discoveryPromise]);

      if (cancelled) return;
      setIsRefreshingCore(false);
    };

    loadCoreData();

    return () => {
      cancelled = true;
    };
  }, [refreshKey, trendingSort]);

  useEffect(() => {
    if (!triageParam) {
      setTriageAlerts([]);
      setTriageLoading(false);
      return;
    }
    let cancelled = false;
    setTriageLoading(true);
    getJson<{ items: UnifiedAlert[]; total: number }>(
      `/api/alerts?status=new&source=tiktok&triage_status=${encodeURIComponent(triageParam)}&sort=best_corroboration&limit=20`,
    )
      .then((resp) => {
        if (!cancelled) setTriageAlerts(resp.items);
      })
      .catch(() => {
        if (!cancelled) setTriageAlerts([]);
      })
      .finally(() => {
        if (!cancelled) setTriageLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [triageParam, refreshKey]);

  useEffect(() => {
    const bookTitle = searchParams.get("book_title");
    if (!bookTitle) {
      processedInboxQueryRef.current = null;
      setInboxNotice(null);
      setHighlightedDiscovery(null);
      return;
    }
    if (isDiscoveryLoading) return;

    const signature = searchParams.toString();
    if (processedInboxQueryRef.current === signature) return;

    const requestedGroupIds = normalizeTikTokGroupIds(
      searchParams.getAll("group_id"),
    );
    const normalizedTitle = normalizeDiscoveryTitle(bookTitle);
    const spikingMatch = spikingBooks.find(
      (book) => normalizeDiscoveryTitle(book.book_title) === normalizedTitle,
    );

    const deepLinkGroupIds =
      requestedGroupIds.length > 0
        ? requestedGroupIds
        : normalizeTikTokGroupIds(spikingMatch?.group_ids ?? []);
    if (deepLinkGroupIds.length > 0) {
      setSelectedBook({
        title: bookTitle,
        groupIds: deepLinkGroupIds,
      });
    }

    if (spikingMatch) {
      processedInboxQueryRef.current = signature;
      setInboxNotice(null);
      setHighlightedDiscovery({ section: "spiking", title: spikingMatch.book_title });
      spikingRowRefs.current[normalizedTitle]?.scrollIntoView({
        block: "center",
        behavior: "smooth",
      });
      return;
    }

    const trendingMatch = trendingBooks.find(
      (book) => normalizeDiscoveryTitle(book.book_title) === normalizedTitle,
    );
    const fallbackGroupIds =
      deepLinkGroupIds.length > 0
        ? deepLinkGroupIds
        : normalizeTikTokGroupIds(trendingMatch?.group_ids ?? []);
    if (fallbackGroupIds.length > 0) {
      setSelectedBook({
        title: bookTitle,
        groupIds: fallbackGroupIds,
      });
    }
    if (trendingMatch) {
      processedInboxQueryRef.current = signature;
      setInboxNotice(null);
      setHighlightedDiscovery({
        section: "trending",
        title: trendingMatch.book_title,
      });
      trendingRowRefs.current[normalizedTitle]?.scrollIntoView({
        block: "center",
        behavior: "smooth",
      });
      return;
    }

    const inboxGroupIds = parseInboxGroupIds(searchParams);
    if (inboxGroupIds.length > 0) {
      processedInboxQueryRef.current = signature;
      setInboxNotice(null);
      setHighlightedDiscovery(null);
      setSelectedBook({
        title: bookTitle,
        groupIds: inboxGroupIds,
        groupOptions: inboxGroupIds.map((id) => ({
          id,
          name: groups.find((group) => group.id === id)?.name ?? `Group ${id}`,
        })),
      });
      return;
    }

    processedInboxQueryRef.current = signature;
    setHighlightedDiscovery(null);
    setInboxNotice("Inbox discovery not found in current TikTok results.");
  }, [groups, isDiscoveryLoading, searchParams, spikingBooks, trendingBooks]);

  useEffect(() => {
    if (expandedGroupId == null) {
      setTimeline([]);
      setHashtagTimeline({});
      setTopPosts([]);
      setBookMentions([]);
      setCreators([]);
      setKeywordTimeline([]);
      return;
    }
    const expandedGroup = groups.find((g) => g.id === expandedGroupId);
    const topicId = expandedGroup?.topic_id;
    Promise.all([
      getJson<{ items: TikTokTimelinePoint[] }>(
        `/api/tiktok/timeline?group_id=${expandedGroupId}`,
      ),
      getJson<{ by_hashtag: Record<string, TikTokHashtagTimelinePoint[]> }>(
        `/api/tiktok/timeline/by-hashtag?group_id=${expandedGroupId}`,
      ),
      getJson<{ items: TikTokPost[] }>(
        `/api/tiktok/posts?group_id=${expandedGroupId}&limit=20`,
      ),
      getJson<{ items: TikTokBookMention[] }>(
        `/api/tiktok/books?group_id=${expandedGroupId}`,
      ).catch(() => ({ items: [] })),
      getJson<{ items: TikTokCreator[] }>(
        `/api/tiktok/creators?group_id=${expandedGroupId}`,
      ).catch(() => ({ items: [] })),
      topicId
        ? getJson<{ items: TikTokKeywordTimelinePoint[] }>(
            `/api/tiktok/keyword-timeline?topic_id=${topicId}`,
          ).catch(() => ({ items: [] }))
        : Promise.resolve({ items: [] as TikTokKeywordTimelinePoint[] }),
    ])
      .then(([aggResp, htResp, postsResp, booksResp, creatorsResp, kwResp]) => {
        setTimeline(aggResp.items);
        setHashtagTimeline(htResp.by_hashtag);
        setTopPosts(postsResp.items);
        setBookMentions(booksResp.items);
        setCreators(creatorsResp.items);
        setKeywordTimeline(kwResp.items);
      })
      .catch(() => {
        setTimeline([]);
        setHashtagTimeline({});
        setTopPosts([]);
        setBookMentions([]);
        setCreators([]);
        setKeywordTimeline([]);
      });
  }, [expandedGroupId, refreshKey, groups]);

  const trackedGroups = useMemo(
    () => groups.filter((g) => g.tracked),
    [groups],
  );

  const needsWarmup = useMemo(
    () => groupStats.filter((g) => g.tracked && (g.days_with_data ?? 0) < 14),
    [groupStats],
  );

  const hasGroups = groups.length > 0;
  const hasTrackedGroups = trackedGroups.length > 0;

  const hashtags = useMemo(
    () => Object.keys(hashtagTimeline).sort(),
    [hashtagTimeline],
  );

  const [scanMessage, setScanMessage] = useState<string | null>(null);
  const summaryItems = [
    {
      label: "Tracked groups",
      value: trackedGroups.length.toLocaleString(),
      tone: "default",
    },
    {
      label: "Need warmup",
      value: needsWarmup.length.toLocaleString(),
      tone: needsWarmup.length > 0 ? "warning" : "default",
    },
    {
      label: "Spiking books",
      value: spikingBooks.length.toLocaleString(),
      tone: spikingBooks.length > 0 ? "accent" : "default",
    },
    {
      label: "Trending books",
      value: trendingBooks.length.toLocaleString(),
      tone: "default",
    },
  ] as const;

  const handleScan = async (force = false) => {
    if (isStartingScan || startingWarmupGroupId != null || jobId) return;
    setScanMessage(null);
    setJobStatus(null);
    setJobLatestLine(null);
    setJobKind("scan");
    setJobWarmupGroupId(null);
    setIsStartingScan(true);
    try {
      const resp = await postJson<{
        job_id?: string;
        skipped?: boolean;
        reason?: string;
      }>("/api/operations/tiktok/scan", {
        group_id: scanMode === "single" ? scanGroupId : null,
        force,
      });
      if (resp.skipped) {
        setScanMessage(resp.reason || "Already scanned today");
        setJobKind(null);
        setIsStartingScan(false);
      } else if (resp.job_id) {
        setJobId(resp.job_id);
      } else {
        setJobKind(null);
        setIsStartingScan(false);
      }
    } catch {
      setJobKind(null);
      setIsStartingScan(false);
    }
  };

  const handleCreateGroup = async () => {
    if (!newGroupName.trim() || !newGroupHashtags.trim()) return;
    const tags = newGroupHashtags
      .split(",")
      .map((h) => h.trim())
      .filter(Boolean);
    await postJson("/api/tiktok/groups", {
      name: newGroupName.trim(),
      hashtags: tags,
    });
    setNewGroupName("");
    setNewGroupHashtags("");
    await refreshGroups();
  };

  const handleDeleteGroup = async (groupId: number) => {
    await deleteJson(`/api/tiktok/groups/${groupId}`);
    if (expandedGroupId === groupId) setExpandedGroupId(null);
    await refreshGroups();
  };

  const handleToggleTracked = async (groupId: number, tracked: boolean) => {
    await putJson(`/api/tiktok/groups/${groupId}`, { tracked });
    setGroups((prev) =>
      prev.map((g) => (g.id === groupId ? { ...g, tracked } : g)),
    );
  };

  const startEdit = (g: TikTokHashtagGroup) => {
    setEditingId(g.id);
    setEditName(g.name);
    setEditHashtags((g.hashtags || []).join(", "));
  };

  const handleSaveEdit = async () => {
    if (editingId == null) return;
    const tags = editHashtags
      .split(",")
      .map((h) => h.trim())
      .filter(Boolean);
    await putJson(`/api/tiktok/groups/${editingId}`, {
      name: editName.trim(),
      hashtags: tags,
    });
    setEditingId(null);
    await refreshGroups();
  };

  const handleWarmup = async (groupId: number) => {
    if (isStartingScan || startingWarmupGroupId != null || jobId) return;
    setJobStatus(null);
    setJobLatestLine(null);
    setJobKind("warmup");
    setJobWarmupGroupId(groupId);
    setStartingWarmupGroupId(groupId);
    try {
      const resp = await postJson<{ job_id: string }>(
        "/api/operations/tiktok/warmup",
        {
          group_id: groupId,
        },
      );
      setJobId(resp.job_id);
    } catch {
      setJobKind(null);
      setJobWarmupGroupId(null);
      setStartingWarmupGroupId(null);
    }
  };

  const toggleExpand = (groupId: number) => {
    setExpandedGroupId((prev) => (prev === groupId ? null : groupId));
  };

  const expandedGroupName =
    expandedGroupId != null
      ? (groups.find((g) => g.id === expandedGroupId)?.name ?? "")
      : "";
  const activeWarmupGroupId =
    startingWarmupGroupId ?? (jobKind === "warmup" ? jobWarmupGroupId : null);
  const activeWarmupGroupName =
    activeWarmupGroupId != null
      ? (groups.find((g) => g.id === activeWarmupGroupId)?.name ??
        `Group ${activeWarmupGroupId}`)
      : null;
  const isOperationActive =
    isStartingScan || activeWarmupGroupId != null || jobId != null;
  const operationStatusTitle = isStartingScan
    ? "Starting TikTok scan"
    : startingWarmupGroupId != null
      ? `Starting warmup for ${activeWarmupGroupName}`
      : jobStatus?.stage?.trim() ||
        (jobKind === "scan"
          ? "TikTok scan running"
          : jobKind === "warmup" && activeWarmupGroupName
            ? `Warmup running for ${activeWarmupGroupName}`
            : "TikTok job running");
  const operationStatusMessage = isStartingScan
    ? "TikTok scan started. Waiting for job output..."
    : startingWarmupGroupId != null && activeWarmupGroupName
      ? `Warmup started for ${activeWarmupGroupName}. Waiting for job output...`
      : jobStatus?.progress_message?.trim() ||
        (jobLatestLine?.trim() ? jobLatestLine.trim() : "Waiting for job output...");
  const operationProgressText =
    jobStatus?.progress_current != null && jobStatus?.progress_total != null
      ? `${jobStatus.progress_current}/${jobStatus.progress_total}`
      : jobStatus?.command_total != null && jobStatus.command_total > 1
        ? `${jobStatus.command_index}/${jobStatus.command_total}`
        : null;

  const handleAddPreset = async (preset: {
    name: string;
    hashtags: string[];
  }) => {
    const exists = groups.some((g) => g.name === preset.name);
    if (exists) return;
    await postJson("/api/tiktok/groups", {
      name: preset.name,
      hashtags: preset.hashtags,
    });
    await refreshGroups();
  };

  const handleAddAllPresets = async () => {
    const existingNames = new Set(groups.map((g) => g.name));
    for (const presets of Object.values(GROUP_PRESETS)) {
      for (const preset of presets) {
        if (existingNames.has(preset.name)) continue;
        await postJson("/api/tiktok/groups", {
          name: preset.name,
          hashtags: preset.hashtags,
        });
      }
    }
    await refreshGroups();
  };

  const renderPerHashtagChart = (
    metric: string,
    accessor: (p: TikTokHashtagTimelinePoint) => number,
    height = 220,
  ) => {
    const allDates = Array.from(
      new Set(
        Object.values(hashtagTimeline)
          .flat()
          .map((p) => p.snapshot_date),
      ),
    ).sort();
    if (allDates.length < 2) return null;
    const series = hashtags.map((ht, i) => {
      const points = hashtagTimeline[ht] || [];
      const byDate: Record<string, number> = {};
      for (const p of points) byDate[p.snapshot_date] = accessor(p);
      return {
        label: `#${ht}`,
        data: allDates.map((d) => byDate[d] ?? null),
        borderColor: HASHTAG_COLORS[i % HASHTAG_COLORS.length],
      };
    });
    return (
      <div className="card inner">
        <strong>{metric}</strong>
        <ChartBoundary>
          <LineChart labels={allDates} series={series} height={height} />
        </ChartBoundary>
      </div>
    );
  };

  const renderCombinedChart = (
    metric: string,
    accessor: (p: TikTokTimelinePoint) => number,
    color: string,
    height = 200,
  ) => {
    if (timeline.length < 2) return null;
    return (
      <div className="card inner">
        <strong>{metric}</strong>
        <ChartBoundary>
          <LineChart
            labels={timeline.map((r) => r.snapshot_date)}
            series={[
              {
                label: metric,
                data: timeline.map(accessor),
                borderColor: color,
              },
            ]}
            height={height}
          />
        </ChartBoundary>
      </div>
    );
  };

  const hasTimelineData =
    timeline.length > 1 || Object.keys(hashtagTimeline).length > 0;

  const renderBookLinks = (title: string, author?: string | null) => {
    const urls = bookSearchUrls(title, author);
    return (
      <span
        style={{ display: "inline-flex", gap: "0.3rem", marginLeft: "0.4rem" }}
      >
        <a
          href={urls.google}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Google search for ${title}`}
          style={{ fontSize: "0.75rem", color: "var(--muted, #666)" }}
        >
          Google
        </a>
        <a
          href={urls.amazon}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={urls.amazonLabel}
          style={{ fontSize: "0.75rem", color: "var(--muted, #666)" }}
        >
          Amazon
        </a>
        <a
          href={urls.goodreads}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Goodreads search for ${title}`}
          style={{ fontSize: "0.75rem", color: "var(--muted, #666)" }}
        >
          GR
        </a>
      </span>
    );
  };

  const renderBookStatus = (book: {
    watchlist_active?: boolean;
    topic_id?: number | null;
    alert_status?: string | null;
  }) => {
    if (book.watchlist_active && book.topic_id) {
      return (
        <button
          className="chip"
          style={{
            cursor: "pointer",
            border: "none",
            background: "rgba(39,174,96,0.12)",
            color: "#27ae60",
          }}
          onClick={() => navigate(`/topics/${book.topic_id}`)}
        >
          Tracked
        </button>
      );
    }
    if (book.alert_status === "promoted" && book.topic_id) {
      return (
        <button
          className="chip"
          style={{
            cursor: "pointer",
            border: "none",
            background: "rgba(39,174,96,0.12)",
            color: "#27ae60",
          }}
          onClick={() => navigate(`/topics/${book.topic_id}`)}
        >
          Tracked
        </button>
      );
    }
    if (book.alert_status === "dismissed") {
      return <span className="chip muted">Dismissed</span>;
    }
    if (book.alert_status === "new") {
      return (
        <span
          className="chip"
          style={{
            background: "rgba(37,99,235,0.1)",
            color: "var(--link, #2563eb)",
          }}
        >
          New
        </span>
      );
    }
    return null;
  };

  const openBookDetail = (
    title: string,
    groupIds: number[],
    groupOptions?: Array<{ id: number; name: string }>,
  ) => {
    if (!groupIds.length) return;
    setSelectedBook({ title, groupIds, groupOptions });
  };

  const isHighlightedDiscovery = (
    section: DiscoveryHighlightSection,
    title: string,
  ) =>
    highlightedDiscovery?.section === section &&
    normalizeDiscoveryTitle(highlightedDiscovery.title) ===
      normalizeDiscoveryTitle(title);

  const discoveryHighlightStyle = {
    background: "rgba(37, 99, 235, 0.08)",
    boxShadow: "inset 4px 0 0 var(--link, #2563eb)",
  } as const;
  const showRefreshingDiscovery = isRefreshingCore && !isSetupLoading;

  return (
    <section className="page">
      <PageHeader
        eyebrow="TikTok Discovery"
        title="Monitor TikTok hashtags for engagement spikes"
        subtitle={
          isSetupLoading
            ? "Loading TikTok discovery..."
            : !hasGroups
              ? "Start by creating a hashtag group below, then scan to detect spikes."
              : !hasTrackedGroups
                ? "You have groups but none are tracked. Enable tracking, then scan."
                : `Tracking ${trackedGroups.length} group${trackedGroups.length !== 1 ? "s" : ""}. Scan to fetch latest data and detect spikes.`
        }
      />

      {jobId && (
        <JobConsole
          jobId={jobId}
          onDone={handleJobDone}
          onUpdate={handleJobUpdate}
        />
      )}

      {showRefreshingDiscovery && (
        <div
          className="callout"
          role="status"
          aria-live="polite"
          aria-atomic="true"
          style={{ marginTop: "-0.5rem", marginBottom: "1rem", gap: "0.35rem" }}
        >
          <strong>Refreshing TikTok discovery...</strong>
          <span className="muted">Current discovery results stay visible until the refresh finishes.</span>
        </div>
      )}

      {inboxNotice && (
        <p
          className="muted"
          role="status"
          style={{ marginTop: "-0.5rem", marginBottom: "1rem" }}
        >
          {inboxNotice}
        </p>
      )}

      {isOperationActive && (
        <div
          className="callout"
          role="status"
          style={{
            marginBottom: "1rem",
            borderColor: "rgba(43, 154, 139, 0.35)",
            background: "var(--accent-soft)",
            gap: "0.45rem",
          }}
        >
          <div className="row-between" style={{ alignItems: "center" }}>
            <strong>{operationStatusTitle}</strong>
            <span className={`status-tag ${jobStatus?.status ?? ""}`}>
              {jobStatus?.status ?? (isStartingScan || startingWarmupGroupId != null ? "starting" : "running")}
            </span>
          </div>
          {operationProgressText && (
            <span className="muted" style={{ fontSize: "0.85rem" }}>
              {operationProgressText} complete
            </span>
          )}
          <span className="muted" style={{ fontSize: "0.85rem" }}>
            {operationStatusMessage}
          </span>
        </div>
      )}

      {triageParam && (
        <div className="card" style={{ marginBottom: "1rem" }}>
          <h3 style={{ marginBottom: "0.35rem" }}>High-confidence alerts</h3>
          <p className="muted" style={{ marginBottom: "0.75rem" }}>
            Inbox-routed TikTok alerts filtered to `{triageParam}` confidence.
          </p>
          {triageLoading ? (
            <p className="muted">Loading high-confidence alerts...</p>
          ) : triageAlerts.length > 0 ? (
            <div className="alert-list" style={{ gap: "0.5rem" }}>
              {triageAlerts.map((alert) => (
                <UnifiedAlertCard key={alert.id} alert={alert} actions={<></>} />
              ))}
            </div>
          ) : (
            <p className="muted">No matching TikTok alerts.</p>
          )}
        </div>
      )}

      {isSetupLoading && <TikTokDiscoveryLoadingShell />}

      {!isSetupLoading && (
        <>
          {isDiscoveryLoading ? (
            <TikTokDiscoveryInsightsLoadingShell />
          ) : (
            <div
              aria-busy={showRefreshingDiscovery}
              style={{
                opacity: showRefreshingDiscovery ? 0.62 : 1,
                transition: "opacity 140ms ease",
              }}
            >
              <div className="tiktok-summary-grid">
                {summaryItems.map((item) => (
                  <div
                    key={item.label}
                    className={`card inner tiktok-summary-card tiktok-summary-card--${item.tone}`}
                  >
                    <span className="muted">{item.label}</span>
                    <strong>{item.value}</strong>
                  </div>
                ))}
              </div>

              {/* Spiking Books (7d vs 30d spike detection) */}
              {(trendingBooks.length > 0 || spikingBooks.length > 0) && (
                <div className="card accent table-scroll">
                  <h3>Spiking Books</h3>
                  <p className="muted">
                    Books with a recent surge in TikTok activity. Detected by
                    comparing the last 7 days against the prior 30-day baseline
                    (same method as hashtag group spike alerts). A book appears
                    here only when its recent post count or view count is 50%+
                    above the 30-day average -- meaning something changed, not
                    just that it's popular. Book rows come from AI extraction
                    on scanned captions, so books mentioned only in the video
                    itself can be missed.
                  </p>
                  {spikingBooks.length > 0 ? (
                    <table
                      style={{
                        width: "100%",
                        borderCollapse: "collapse",
                        fontSize: "0.9rem",
                        marginTop: "0.5rem",
                      }}
                    >
                      <thead>
                        <tr
                          style={{
                            borderBottom: "1px solid var(--border, #ddd)",
                            textAlign: "left",
                          }}
                        >
                          <th style={{ padding: "0.4rem 0.5rem" }}>Book</th>
                          <th style={{ padding: "0.4rem 0.5rem" }}>Author</th>
                          <th style={{ padding: "0.4rem 0.5rem" }}>Spike In</th>
                          <th
                            style={{
                              padding: "0.4rem 0.5rem",
                              textAlign: "right",
                            }}
                          >
                            7d Avg
                          </th>
                          <th
                            style={{
                              padding: "0.4rem 0.5rem",
                              textAlign: "right",
                            }}
                          >
                            30d Avg
                          </th>
                          <th
                            style={{
                              padding: "0.4rem 0.5rem",
                              textAlign: "right",
                            }}
                          >
                            Change
                          </th>
                          <th style={{ padding: "0.4rem 0.5rem" }}>Groups</th>
                          <th style={{ padding: "0.4rem 0.5rem" }}>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {spikingBooks.map((b) => (
                          <tr
                            key={`${b.book_title}-${b.spike_metric}`}
                            ref={(node) => {
                              spikingRowRefs.current[
                                normalizeDiscoveryTitle(b.book_title)
                              ] =
                                node;
                            }}
                            data-discovery-section="spiking"
                            data-discovery-highlight={
                              isHighlightedDiscovery("spiking", b.book_title)
                                ? "true"
                                : "false"
                            }
                            style={{
                              borderBottom: "1px solid var(--border, #eee)",
                              ...(isHighlightedDiscovery("spiking", b.book_title)
                                ? discoveryHighlightStyle
                                : {}),
                            }}
                          >
                            <td style={{ padding: "0.4rem 0.5rem" }}>
                              <button
                                onClick={() =>
                                  openBookDetail(
                                    b.book_title,
                                    b.group_ids,
                                    b.group_ids.map((id, index) => ({
                                      id,
                                      name:
                                        b.group_names[index] ??
                                        groups.find((group) => group.id === id)
                                          ?.name ??
                                        `Group ${id}`,
                                    })),
                                  )
                                }
                                style={{
                                  background: "none",
                                  border: "none",
                                  padding: 0,
                                  cursor: "pointer",
                                  fontWeight: 600,
                                  fontSize: "inherit",
                                  color: "var(--link, #2563eb)",
                                  textAlign: "left",
                                  textDecoration: "underline",
                                }}
                              >
                                {b.book_title}
                              </button>
                              {renderBookLinks(b.book_title, b.book_author)}
                            </td>
                            <td style={{ padding: "0.4rem 0.5rem" }}>
                              <span className="muted">
                                {b.book_author || "--"}
                              </span>
                            </td>
                            <td style={{ padding: "0.4rem 0.5rem" }}>
                              <span className="muted">
                                {b.spike_metric === "post_count"
                                  ? "Posts"
                                  : "Views"}
                              </span>
                            </td>
                            <td
                              style={{
                                padding: "0.4rem 0.5rem",
                                textAlign: "right",
                              }}
                            >
                              {Math.round(b.avg_7d).toLocaleString()}
                            </td>
                            <td
                              style={{
                                padding: "0.4rem 0.5rem",
                                textAlign: "right",
                              }}
                            >
                              {Math.round(b.avg_30d).toLocaleString()}
                            </td>
                            <td
                              style={{
                                padding: "0.4rem 0.5rem",
                                textAlign: "right",
                                fontWeight: 700,
                                color: "var(--success, #16a34a)",
                              }}
                            >
                              +{Math.round(b.improvement * 100)}%
                            </td>
                            <td style={{ padding: "0.4rem 0.5rem" }}>
                              <span
                                className="muted"
                                title={b.group_names.join(", ")}
                              >
                                {b.group_names.join(", ")}
                              </span>
                            </td>
                            <td style={{ padding: "0.4rem 0.5rem" }}>
                              {renderBookStatus(b)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  ) : (
                    <p className="muted" style={{ marginTop: "0.5rem" }}>
                      No spikes detected yet. This requires 2-3 weeks of daily
                      scans to build a 30-day baseline. Keep scanning regularly
                      -- spikes will appear here when a book's recent activity
                      jumps above its historical average.
                    </p>
                  )}
                </div>
              )}

              {/* Trending Books (cross-group) */}
              {trendingBooks.length > 0 && (
                <div className="card table-scroll">
                  <div className="row-between">
                    <div>
                      <h3>Trending Books (All Groups)</h3>
                      <p className="muted">
                        All-time leaderboard of books mentioned across hashtag
                        groups. Unlike Spiking Books above, this is a cumulative
                        ranking (total views / days since first seen) -- it
                        shows which books have the most TikTok traction overall,
                        not which ones are newly surging. These book mentions
                        also come from caption extraction rather than OCR or
                        audio analysis.
                      </p>
                    </div>
                    <select
                      value={trendingSort}
                      onChange={(e) =>
                        setTrendingSort(
                          e.target.value as "velocity" | "recency",
                        )
                      }
                      disabled={showRefreshingDiscovery}
                      style={{ fontSize: "0.85rem" }}
                    >
                      <option value="velocity">By Velocity</option>
                      <option value="recency">By Recency</option>
                    </select>
                  </div>
                  <table
                    style={{
                      width: "100%",
                      borderCollapse: "collapse",
                      fontSize: "0.9rem",
                      marginTop: "0.5rem",
                    }}
                  >
                    <thead>
                      <tr
                        style={{
                          borderBottom: "1px solid var(--border, #ddd)",
                          textAlign: "left",
                        }}
                      >
                        <th style={{ padding: "0.4rem 0.5rem" }}>Book</th>
                        <th style={{ padding: "0.4rem 0.5rem" }}>Author</th>
                        <th
                          style={{
                            padding: "0.4rem 0.5rem",
                            textAlign: "right",
                          }}
                        >
                          Posts
                        </th>
                        <th
                          style={{
                            padding: "0.4rem 0.5rem",
                            textAlign: "right",
                          }}
                        >
                          Total Views
                        </th>
                        <th
                          style={{
                            padding: "0.4rem 0.5rem",
                            textAlign: "right",
                          }}
                        >
                          Velocity
                        </th>
                        <th style={{ padding: "0.4rem 0.5rem" }}>Groups</th>
                        <th style={{ padding: "0.4rem 0.5rem" }}>Status</th>
                        <th style={{ padding: "0.4rem 0.5rem" }}>First Seen</th>
                        <th style={{ padding: "0.4rem 0.5rem" }}>Last Seen</th>
                      </tr>
                    </thead>
                    <tbody>
                      {trendingBooks.map((b) => (
                        <tr
                          key={b.book_title}
                          ref={(node) => {
                            trendingRowRefs.current[
                              normalizeDiscoveryTitle(b.book_title)
                            ] =
                              node;
                          }}
                          data-discovery-section="trending"
                          data-discovery-highlight={
                            isHighlightedDiscovery("trending", b.book_title)
                              ? "true"
                              : "false"
                          }
                          style={{
                            borderBottom: "1px solid var(--border, #eee)",
                            ...(isHighlightedDiscovery("trending", b.book_title)
                              ? discoveryHighlightStyle
                              : {}),
                          }}
                        >
                          <td style={{ padding: "0.4rem 0.5rem" }}>
                            <button
                              onClick={() => {
                                openBookDetail(
                                  b.book_title,
                                  b.group_ids,
                                  b.group_ids.map((id) => ({
                                    id,
                                    name:
                                      groups.find((group) => group.id === id)
                                        ?.name ?? `Group ${id}`,
                                  })),
                                );
                              }}
                              style={{
                                background: "none",
                                border: "none",
                                padding: 0,
                                cursor: "pointer",
                                fontWeight: 600,
                                fontSize: "inherit",
                                color: "var(--link, #2563eb)",
                                textAlign: "left",
                                textDecoration: "underline",
                              }}
                            >
                              {b.book_title}
                            </button>
                            {renderBookLinks(b.book_title, b.book_author)}
                          </td>
                          <td style={{ padding: "0.4rem 0.5rem" }}>
                            <span className="muted">
                              {b.book_author || "--"}
                            </span>
                          </td>
                          <td
                            style={{
                              padding: "0.4rem 0.5rem",
                              textAlign: "right",
                            }}
                          >
                            {b.post_count.toLocaleString()}
                          </td>
                          <td
                            style={{
                              padding: "0.4rem 0.5rem",
                              textAlign: "right",
                            }}
                          >
                            {b.total_views.toLocaleString()}
                          </td>
                          <td
                            style={{
                              padding: "0.4rem 0.5rem",
                              textAlign: "right",
                            }}
                          >
                            {Math.round(b.velocity).toLocaleString()}/d
                          </td>
                          <td style={{ padding: "0.4rem 0.5rem" }}>
                            <span className="muted">
                              {b.group_names.join(", ")}
                            </span>
                          </td>
                          <td style={{ padding: "0.4rem 0.5rem" }}>
                            {renderBookStatus(b)}
                          </td>
                          <td style={{ padding: "0.4rem 0.5rem" }}>
                            {b.first_seen}
                          </td>
                          <td style={{ padding: "0.4rem 0.5rem" }}>
                            {b.last_seen}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          <div className="grid grid-2 tiktok-operations-grid">
            {hasTrackedGroups && (
              <div className="card">
                <h3>Scan your tracked groups</h3>
                <p className="muted">
                  Run TikTok discovery across all tracked groups or focus on one
                  group when you are investigating a niche.
                </p>
                <div className="form-grid">
                  <label>
                    Scope
                    <select
                      value={scanMode}
                      onChange={(e) =>
                        setScanMode(e.target.value as "all" | "single")
                      }
                    >
                      <option value="all">All tracked groups</option>
                      <option value="single">Single group</option>
                    </select>
                  </label>
                  {scanMode === "single" && (
                    <label>
                      Group
                      <select
                        value={scanGroupId ?? ""}
                        onChange={(e) =>
                          setScanGroupId(Number(e.target.value) || null)
                        }
                      >
                        <option value="">Select group</option>
                        {trackedGroups.map((g) => (
                          <option key={g.id} value={g.id}>
                            {g.name}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  <button
                    className="button"
                    onClick={() => handleScan(false)}
                    disabled={
                      (scanMode === "single" && !scanGroupId) ||
                      isStartingScan ||
                      startingWarmupGroupId != null ||
                      jobId != null
                    }
                  >
                    {isStartingScan
                      ? "Starting scan..."
                      : jobId != null && jobKind === "scan"
                        ? "Scan running..."
                        : "Scan TikTok"}
                  </button>
                  {scanMessage && (
                    <button
                      className="button ghost"
                      onClick={() => handleScan(true)}
                      style={{ fontSize: "0.8rem" }}
                    >
                      Force Re-scan
                    </button>
                  )}
                </div>
                {scanMessage && (
                  <p className="muted" style={{ marginTop: "0.5rem" }}>
                    {scanMessage}. Re-scanning will repeat API calls for no new
                    data.
                  </p>
                )}
              </div>
            )}

            {needsWarmup.length > 0 && (
              <div className="card accent">
                <h3>Groups needing warmup</h3>
                <p className="muted">
                  These groups have less than 14 days of data. Backfill 30 days
                  so the spike detector has enough history to compare against.
                </p>
                {needsWarmup.map((g) => (
                  <div
                    key={g.id}
                    className="row-between"
                    style={{ padding: "0.4rem 0" }}
                  >
                    <span>
                      <strong>{g.name}</strong>
                      <span className="muted" style={{ marginLeft: "0.5rem" }}>
                        {g.days_with_data}d of data
                      </span>
                    </span>
                    <button
                      className="button"
                      onClick={() => handleWarmup(g.id)}
                      disabled={
                        isStartingScan ||
                        startingWarmupGroupId != null ||
                        jobId != null
                      }
                    >
                      {startingWarmupGroupId === g.id
                        ? "Warmup starting..."
                        : jobId != null &&
                            jobKind === "warmup" &&
                            jobWarmupGroupId === g.id
                          ? "Warmup running..."
                          : "Warm up"}
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Groups */}
          <div className="card table-scroll">
            <div className="row-between">
              <div>
                <h3>Manage Your Hashtag Groups</h3>
                <p className="muted">
                  {hasGroups
                    ? `You control the ${groups.length} group${groups.length !== 1 ? "s" : ""} that feed TikTok discovery. Click a group name to inspect its timeline.`
                    : 'A group bundles related TikTok hashtags (e.g., "Romance BookTok" = romancebooks, romancebooktok). Add one to get started.'}
                </p>
              </div>
              <button
                className="button ghost"
                style={{ fontSize: "0.8rem" }}
                onClick={() => setShowPresets((v) => !v)}
              >
                {showPresets ? "Hide presets" : "Quick-add groups"}
              </button>
            </div>

            {showPresets && (
              <div
                style={{
                  marginTop: "0.75rem",
                  padding: "0.75rem",
                  background: "var(--bg-accent, #f0f4ff)",
                  borderRadius: "0.5rem",
                  border: "1px solid var(--border, #ddd)",
                }}
              >
                <div className="row-between" style={{ marginBottom: "0.5rem" }}>
                  <p
                    style={{ margin: 0, fontWeight: 600, fontSize: "0.85rem" }}
                  >
                    Pre-built groups -- click to add
                  </p>
                  <button
                    className="button ghost"
                    style={{ fontSize: "0.8rem", padding: "0.15rem 0.5rem" }}
                    onClick={handleAddAllPresets}
                  >
                    Add all
                  </button>
                </div>
                {Object.entries(GROUP_PRESETS).map(([category, presets]) => (
                  <div key={category} style={{ marginBottom: "0.5rem" }}>
                    <span
                      style={{
                        fontSize: "0.75rem",
                        fontWeight: 600,
                        color: "var(--muted, #666)",
                      }}
                    >
                      {category}
                    </span>
                    <div
                      style={{
                        display: "flex",
                        flexWrap: "wrap",
                        gap: "0.3rem",
                        marginTop: "0.2rem",
                      }}
                    >
                      {presets.map((preset) => {
                        const exists = groups.some(
                          (g) => g.name === preset.name,
                        );
                        return (
                          <button
                            key={preset.name}
                            onClick={() => handleAddPreset(preset)}
                            disabled={exists}
                            style={{
                              background: exists
                                ? "var(--bg-muted, #e8e8e8)"
                                : "var(--bg, white)",
                              border: "1px solid var(--border, #ccc)",
                              borderRadius: "1rem",
                              padding: "0.15rem 0.5rem",
                              fontSize: "0.8rem",
                              cursor: exists ? "default" : "pointer",
                              color: exists ? "var(--muted, #999)" : "inherit",
                              opacity: exists ? 0.6 : 1,
                            }}
                          >
                            {preset.name}
                            <span
                              className="muted"
                              style={{
                                marginLeft: "0.3rem",
                                fontSize: "0.7rem",
                              }}
                            >
                              {exists
                                ? "added"
                                : `${preset.hashtags.length} tags`}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div
              style={{
                display: "flex",
                gap: "0.5rem",
                marginTop: "0.75rem",
                marginBottom: "1rem",
                alignItems: "center",
              }}
            >
              <input
                placeholder="Group name"
                value={newGroupName}
                onChange={(e) => setNewGroupName(e.target.value)}
                style={{ width: "10rem" }}
              />
              <input
                placeholder="Hashtags, comma-separated"
                value={newGroupHashtags}
                onChange={(e) => setNewGroupHashtags(e.target.value)}
                style={{ flex: 1 }}
              />
              <button
                className="button"
                onClick={handleCreateGroup}
                disabled={!newGroupName.trim() || !newGroupHashtags.trim()}
              >
                Add Group
              </button>
            </div>

            {groups.length > 0 && (
              <table style={{ width: "100%", borderCollapse: "collapse" }}>
                <thead>
                  <tr
                    style={{
                      borderBottom: "1px solid var(--border, #ddd)",
                      textAlign: "left",
                    }}
                  >
                    <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600 }}>
                      Name
                    </th>
                    <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600 }}>
                      Hashtags
                    </th>
                    <th
                      style={{
                        padding: "0.4rem 0.5rem",
                        fontWeight: 600,
                        textAlign: "right",
                      }}
                    >
                      Data
                    </th>
                    <th
                      style={{
                        padding: "0.4rem 0.5rem",
                        fontWeight: 600,
                        textAlign: "right",
                      }}
                    >
                      Status
                    </th>
                    <th style={{ padding: "0.4rem 0.5rem" }}></th>
                  </tr>
                </thead>
                <tbody>
                  {groups.map((g) => (
                    <tr
                      key={g.id}
                      style={{
                        borderBottom: "1px solid var(--border, #eee)",
                        background:
                          expandedGroupId === g.id
                            ? "var(--bg-hover, #f8f9fa)"
                            : undefined,
                      }}
                    >
                      {editingId === g.id ? (
                        <td colSpan={5} style={{ padding: "0.5rem" }}>
                          <div
                            style={{
                              display: "flex",
                              gap: "0.5rem",
                              alignItems: "center",
                            }}
                          >
                            <input
                              value={editName}
                              onChange={(e) => setEditName(e.target.value)}
                              style={{ width: "10rem" }}
                            />
                            <input
                              value={editHashtags}
                              onChange={(e) => setEditHashtags(e.target.value)}
                              style={{ flex: 1 }}
                            />
                            <button className="button" onClick={handleSaveEdit}>
                              Save
                            </button>
                            <button
                              className="button ghost"
                              onClick={() => setEditingId(null)}
                            >
                              Cancel
                            </button>
                          </div>
                        </td>
                      ) : (
                        <>
                          <td style={{ padding: "0.5rem" }}>
                            <button
                              onClick={() => toggleExpand(g.id)}
                              style={{
                                background: "none",
                                border: "none",
                                padding: 0,
                                cursor: "pointer",
                                fontWeight: 600,
                                fontSize: "inherit",
                                color: "inherit",
                                textAlign: "left",
                              }}
                            >
                              {expandedGroupId === g.id ? "v " : "> "}
                              {g.name}
                            </button>
                          </td>
                          <td style={{ padding: "0.5rem" }}>
                            <span className="muted">
                              {(g.hashtags || [])
                                .map((h) => `#${h}`)
                                .join(", ")}
                            </span>
                          </td>
                          <td style={{ padding: "0.5rem", textAlign: "right" }}>
                            <span className="muted">
                              {g.days_with_data ?? 0}d
                            </span>
                          </td>
                          <td style={{ padding: "0.5rem", textAlign: "right" }}>
                            <button
                              className="button ghost"
                              style={{
                                fontSize: "0.8rem",
                                padding: "0.15rem 0.5rem",
                                opacity: g.tracked ? 1 : 0.5,
                              }}
                              onClick={() =>
                                handleToggleTracked(g.id, !g.tracked)
                              }
                            >
                              {g.tracked ? "Tracked" : "Paused"}
                            </button>
                          </td>
                          <td
                            style={{
                              padding: "0.5rem",
                              textAlign: "right",
                              whiteSpace: "nowrap",
                            }}
                          >
                            <button
                              className="button ghost"
                              style={{
                                fontSize: "0.8rem",
                                padding: "0.15rem 0.4rem",
                              }}
                              onClick={() => startEdit(g)}
                            >
                              Edit
                            </button>
                            <button
                              className="button ghost"
                              style={{
                                fontSize: "0.8rem",
                                padding: "0.15rem 0.4rem",
                                marginLeft: "0.25rem",
                              }}
                              onClick={() => handleDeleteGroup(g.id)}
                            >
                              Delete
                            </button>
                          </td>
                        </>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {/* Timeline charts for expanded group */}
          {expandedGroupId != null && hasTimelineData && (
            <div className="card">
              <div className="row-between">
                <h3>{expandedGroupName} -- Timeline</h3>
                {hashtags.length > 1 && (
                  <div style={{ display: "flex", gap: "0.25rem" }}>
                    <button
                      className={`button ghost${chartMode === "combined" ? "" : ""}`}
                      style={{
                        fontSize: "0.8rem",
                        padding: "0.2rem 0.6rem",
                        fontWeight: chartMode === "combined" ? 700 : 400,
                        opacity: chartMode === "combined" ? 1 : 0.6,
                      }}
                      onClick={() => setChartMode("combined")}
                    >
                      Combined
                    </button>
                    <button
                      className="button ghost"
                      style={{
                        fontSize: "0.8rem",
                        padding: "0.2rem 0.6rem",
                        fontWeight: chartMode === "per-hashtag" ? 700 : 400,
                        opacity: chartMode === "per-hashtag" ? 1 : 0.6,
                      }}
                      onClick={() => setChartMode("per-hashtag")}
                    >
                      Per Hashtag
                    </button>
                  </div>
                )}
              </div>

              {chartMode === "combined" && (
                <div className="grid grid-2">
                  {renderCombinedChart(
                    "Post Count",
                    (r) => r.post_count,
                    "#e74c3c",
                  )}
                  {renderCombinedChart(
                    "Total Views",
                    (r) => r.total_views,
                    "#3498db",
                  )}
                  {renderCombinedChart(
                    "Avg Views per Post",
                    (r) => r.avg_views,
                    "#9b59b6",
                  )}
                  {renderCombinedChart(
                    "Unique Creators",
                    (r) => r.unique_creators,
                    "#2ecc71",
                  )}
                </div>
              )}

              {chartMode === "per-hashtag" && (
                <div className="grid grid-2">
                  {renderPerHashtagChart("Post Count", (p) => p.post_count)}
                  {renderPerHashtagChart("Total Views", (p) => p.total_views)}
                  {renderPerHashtagChart(
                    "Avg Views per Post",
                    (p) => p.avg_views,
                  )}
                  {renderPerHashtagChart(
                    "Unique Creators",
                    (p) => p.unique_creators,
                  )}
                </div>
              )}
            </div>
          )}

          {expandedGroupId != null && keywordTimeline.length > 1 && (
            <div className="card">
              <h3>{expandedGroupName} -- Keyword Mentions</h3>
              <div className="grid grid-2">
                <div className="card inner">
                  <strong>Post Count (keyword)</strong>
                  <ChartBoundary>
                    <LineChart
                      labels={keywordTimeline.map((r) => r.snapshot_date)}
                      series={[
                        {
                          label: "Posts",
                          data: keywordTimeline.map((r) => r.post_count),
                          borderColor: "#e67e22",
                        },
                      ]}
                      height={200}
                    />
                  </ChartBoundary>
                </div>
                <div className="card inner">
                  <strong>Total Views (keyword)</strong>
                  <ChartBoundary>
                    <LineChart
                      labels={keywordTimeline.map((r) => r.snapshot_date)}
                      series={[
                        {
                          label: "Views",
                          data: keywordTimeline.map((r) => r.total_views),
                          borderColor: "#2980b9",
                        },
                      ]}
                      height={200}
                    />
                  </ChartBoundary>
                </div>
              </div>
            </div>
          )}

          {expandedGroupId != null && bookMentions.length > 0 && (
            <div className="card table-scroll">
              <h3>Trending Books</h3>
              <table
                style={{
                  width: "100%",
                  borderCollapse: "collapse",
                  fontSize: "0.9rem",
                }}
              >
                <thead>
                  <tr
                    style={{
                      borderBottom: "1px solid var(--border, #ddd)",
                      textAlign: "left",
                    }}
                  >
                    <th style={{ padding: "0.4rem 0.5rem" }}>Book</th>
                    <th style={{ padding: "0.4rem 0.5rem" }}>Author</th>
                    <th
                      style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}
                    >
                      Posts
                    </th>
                    <th
                      style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}
                    >
                      Total Views
                    </th>
                    <th style={{ padding: "0.4rem 0.5rem" }}>First Seen</th>
                    <th style={{ padding: "0.4rem 0.5rem" }}>Last Seen</th>
                  </tr>
                </thead>
                <tbody>
                  {bookMentions.map((b) => (
                    <tr
                      key={b.book_title}
                      style={{ borderBottom: "1px solid var(--border, #eee)" }}
                    >
                      <td style={{ padding: "0.4rem 0.5rem", fontWeight: 600 }}>
                        <button
                          onClick={() => {
                            openBookDetail(
                              b.book_title,
                              expandedGroupId != null ? [expandedGroupId] : [],
                            );
                          }}
                          style={{
                            background: "none",
                            border: "none",
                            padding: 0,
                            cursor: "pointer",
                            fontWeight: 600,
                            fontSize: "inherit",
                            color: "var(--link, #2563eb)",
                            textAlign: "left",
                            textDecoration: "underline",
                          }}
                        >
                          {b.book_title}
                        </button>
                        {renderBookLinks(b.book_title, b.book_author)}
                      </td>
                      <td style={{ padding: "0.4rem 0.5rem" }}>
                        <span className="muted">{b.book_author || "--"}</span>
                      </td>
                      <td
                        style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}
                      >
                        {b.post_count.toLocaleString()}
                      </td>
                      <td
                        style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}
                      >
                        {b.total_views.toLocaleString()}
                      </td>
                      <td style={{ padding: "0.4rem 0.5rem" }}>
                        {b.first_seen}
                      </td>
                      <td style={{ padding: "0.4rem 0.5rem" }}>
                        {b.last_seen}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {expandedGroupId != null && <TikTokCreators creators={creators} />}

          {expandedGroupId != null && topPosts.length > 0 && (
            <div className="card table-scroll">
              <h3>Top Posts</h3>
              <table
                style={{
                  width: "100%",
                  borderCollapse: "collapse",
                  fontSize: "0.9rem",
                }}
              >
                <thead>
                  <tr
                    style={{
                      borderBottom: "1px solid var(--border, #ddd)",
                      textAlign: "left",
                    }}
                  >
                    <th style={{ padding: "0.4rem 0.5rem" }}>Author</th>
                    <th style={{ padding: "0.4rem 0.5rem" }}>Description</th>
                    <th style={{ padding: "0.4rem 0.5rem" }}>Book</th>
                    <th
                      style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}
                    >
                      Views
                    </th>
                    <th
                      style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}
                    >
                      Likes
                    </th>
                    <th style={{ padding: "0.4rem 0.5rem" }}>Date</th>
                    <th style={{ padding: "0.4rem 0.5rem" }}>Hashtag</th>
                  </tr>
                </thead>
                <tbody>
                  {topPosts.map((p) => (
                    <tr
                      key={p.tiktok_id}
                      style={{ borderBottom: "1px solid var(--border, #eee)" }}
                    >
                      <td style={{ padding: "0.4rem 0.5rem" }}>
                        {p.author_id ? (
                          <a
                            href={`https://www.tiktok.com/@${p.author_id}`}
                            target="_blank"
                            rel="noopener noreferrer"
                            style={{ fontWeight: 600 }}
                          >
                            @{p.author_id}
                          </a>
                        ) : (
                          <span style={{ fontWeight: 600 }}>
                            @{p.author_name || "unknown"}
                          </span>
                        )}
                      </td>
                      <td
                        style={{
                          padding: "0.4rem 0.5rem",
                          maxWidth: "20rem",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {p.author_id ? (
                          <a
                            href={`https://www.tiktok.com/@${p.author_id}/video/${p.tiktok_id}`}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            {p.description || "(no description)"}
                          </a>
                        ) : (
                          <span>{p.description || "(no description)"}</span>
                        )}
                      </td>
                      <td style={{ padding: "0.4rem 0.5rem" }}>
                        {p.book_title && (
                          <span
                            style={{ fontSize: "0.85rem", fontWeight: 500 }}
                          >
                            {p.book_title}
                          </span>
                        )}
                      </td>
                      <td
                        style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}
                      >
                        {p.play_count?.toLocaleString()}
                      </td>
                      <td
                        style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}
                      >
                        {p.digg_count?.toLocaleString()}
                      </td>
                      <td style={{ padding: "0.4rem 0.5rem" }}>
                        {p.post_date}
                      </td>
                      <td style={{ padding: "0.4rem 0.5rem" }}>
                        <span className="muted">#{p.hashtag}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {expandedGroupId != null && !hasTimelineData && (
            <div className="card">
              <h3>{expandedGroupName} -- Timeline</h3>
              <p className="muted">
                No data yet. Warm up or scan this group first.
              </p>
            </div>
          )}

          {/* How it works */}
          {!hasGroups && (
            <div className="card accent">
              <h3>How this works</h3>
              <p className="muted" style={{ lineHeight: 1.6 }}>
                1. <strong>Create hashtag groups</strong> -- bundle related
                TikTok hashtags (e.g., "Romance BookTok" with romancebooks,
                romancebooktok). Use "Hashtag ideas" for suggestions.
                <br />
                2. <strong>Warm up</strong> -- backfill 30 days of post data so
                the spike detector has a baseline.
                <br />
                3. <strong>Scan</strong> -- fetches recent posts via
                EnsembleData and runs spike detection (7d avg vs 30d avg).
                <br />
                4. <strong>Review</strong> -- check the Alerts page for spikes,
                dismiss noise, and track the winners.
              </p>
            </div>
          )}

          {selectedBook && selectedBook.groupIds.length > 0 && (
            <TikTokBookDetail
              bookTitle={selectedBook.title}
              groupIds={selectedBook.groupIds}
              groupOptions={selectedBook.groupOptions}
              onClose={() => {
                setSelectedBook(null);
              }}
              onTracked={() => {
                setSelectedBook(null);
                if (expandedGroupId != null) {
                  getJson<{ items: TikTokBookMention[] }>(
                    `/api/tiktok/books?group_id=${expandedGroupId}`,
                  )
                    .then((resp) => setBookMentions(resp.items))
                    .catch(() => {});
                }
                getJson<{ items: TikTokTrendingBook[] }>(
                  `/api/tiktok/books/trending?sort=${trendingSort}`,
                )
                  .then((resp) => setTrendingBooks(resp.items))
                  .catch(() => {});
                getJson<{ items: TikTokSpikingBook[] }>(
                  "/api/tiktok/books/spiking",
                )
                  .then((resp) => setSpikingBooks(resp.items))
                  .catch(() => {});
              }}
            />
          )}
        </>
      )}
    </section>
  );
}
