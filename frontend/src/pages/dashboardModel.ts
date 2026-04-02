import type { AgentFinding } from "../lib/types";

export type TrackedTopic = {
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

export type WhatsNewItem = {
  topic_id: number | null;
  display_name: string;
  headline: string;
  source: string;
  category?: string | null;
  asin?: string | null;
  group_ids?: number[] | null;
  book_title?: string | null;
  signal_level?: string;
  current_val?: number;
  prior_val?: number;
  ratio?: number;
};

export type DashboardData = {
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

export type TopicSortKey = "score" | "momentum" | "updated" | "sources" | "alphabetical";
export type ArchivedTopicSortKey = "default" | "az" | "za";
export type FindingSortKey = "score" | "newest" | "oldest" | "category";
export type DiscoverySortKey = "default" | "category";

export type ArchivedTopic = {
  id: number;
  display_name: string;
  category: string | null;
};

export const DEFAULT_TOPIC_SORT: TopicSortKey = "score";
export const RECENTLY_UPDATED_DAYS = 7;
export const ADVANCED_TRACKED_FILTERS_ID = "tracked-topics-advanced-filters";
export const ARCHIVED_FETCH_DELAY_MS = 250;
export const FINDINGS_PAGE_SIZE = 10;

export function normalizeDashboardData(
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

export function discoveryHref(item: WhatsNewItem): string | null {
  if (item.topic_id) return `/topics/${item.topic_id}`;
  if (item.asin) return `/book/${item.asin}`;
  if (item.source === "tiktok_book") {
    const title = item.book_title || item.display_name;
    if (!title) return null;
    const params = new URLSearchParams();
    params.set("book_title", title);
    params.set("source", "inbox");
    params.set("view", "discoveries");
    (item.group_ids ?? []).forEach((groupId) => {
      params.append("group_id", String(groupId));
    });
    return `/tiktok?${params.toString()}`;
  }
  return null;
}

export function categoryLabel(topic: TrackedTopic): string {
  return topic.category || topic.subcategory || "Uncategorized";
}

export function topicSearchText(topic: TrackedTopic): string {
  return [topic.display_name, topic.category, topic.subcategory]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

export function parseTopicDate(value: string | null): Date | null {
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

export function toTimestamp(value: string | null): number {
  const parsed = parseTopicDate(value);
  return parsed ? parsed.getTime() : Number.NEGATIVE_INFINITY;
}

export function compareNumbersDesc(a: number | null | undefined, b: number | null | undefined): number {
  const left = a ?? Number.NEGATIVE_INFINITY;
  const right = b ?? Number.NEGATIVE_INFINITY;
  return right - left;
}

function compareCategoryLabels(a: string | null | undefined, b: string | null | undefined): number {
  const left = (a ?? "").trim().toLowerCase();
  const right = (b ?? "").trim().toLowerCase();
  if (!left && !right) return 0;
  if (!left) return 1;
  if (!right) return -1;
  return left.localeCompare(right);
}

export function compareTopics(a: TrackedTopic, b: TrackedTopic, sortKey: TopicSortKey): number {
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

export function wasUpdatedRecently(value: string | null): boolean {
  const parsed = parseTopicDate(value);
  if (!parsed) return false;
  const cutoff = new Date();
  cutoff.setDate(cutoff.getDate() - RECENTLY_UPDATED_DAYS);
  cutoff.setHours(0, 0, 0, 0);
  return parsed.getTime() >= cutoff.getTime();
}

export function topicCountLabel(visibleCount: number, totalCount: number, filtered: boolean): string {
  const suffix = totalCount === 1 ? "IP" : "IPs";
  if (!filtered) return `${totalCount} ${suffix}`;
  return `${visibleCount} of ${totalCount} ${suffix}`;
}

export function archivedSearchText(topic: ArchivedTopic): string {
  return [topic.display_name, topic.category]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

export function compareArchivedTopics(
  a: ArchivedTopic,
  b: ArchivedTopic,
  sortKey: ArchivedTopicSortKey,
): number {
  if (sortKey === "az") {
    return a.display_name.localeCompare(b.display_name);
  }

  if (sortKey === "za") {
    return b.display_name.localeCompare(a.display_name);
  }

  return 0;
}

export function archivedCountLabel(visibleCount: number, totalCount: number, filtered: boolean): string {
  const suffix = totalCount === 1 ? "archived IP" : "archived IPs";
  if (!filtered) return `${totalCount} ${suffix}`;
  return `${visibleCount} of ${totalCount} ${suffix}`;
}

export function compareFindings(a: AgentFinding, b: AgentFinding, sortKey: FindingSortKey): number {
  if (sortKey === "category") {
    return (
      compareCategoryLabels(a.category, b.category) ||
      a.subject_title.localeCompare(b.subject_title) ||
      compareNumbersDesc(toTimestamp(a.detected_date), toTimestamp(b.detected_date))
    );
  }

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

export function compareDiscoveries(a: WhatsNewItem, b: WhatsNewItem, sortKey: DiscoverySortKey): number {
  if (sortKey === "category") {
    return (
      compareCategoryLabels(a.category, b.category) ||
      a.display_name.localeCompare(b.display_name)
    );
  }
  return 0;
}

export function signalClass(level?: string): string {
  if (level === "Breakout signal") return "breakout";
  if (level === "Early but rising") return "";
  return "new_platform";
}

export function portfolioTooltip(level?: string): string {
  if (level === "Breakout signal") return "5x+ vs. prior week";
  if (level === "Early but rising") return "2.5x to under 5x vs. prior week";
  if (level === "Worth watching") return "2x to under 2.5x vs. prior week";
  return "";
}

export function discoveryTooltip(level?: string): string {
  if (level === "Breakout signal") return "+200%+ over baseline";
  if (level === "Early but rising") return "+50% to under +200% over baseline";
  if (level === "New signal") return "low or no improvement data";
  return "";
}
