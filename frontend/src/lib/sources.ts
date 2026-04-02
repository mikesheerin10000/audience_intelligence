export type SourceDef = {
  id: string;
  label: string;
  color: string;
  darkColor?: string;
  prefs: readonly string[];
};

type SourceConfigValue = unknown;
type MetricRowLike = {
  metric_name: string;
  metric_value: number | null;
};

export const SOURCES: SourceDef[] = [
  { id: "kindle", label: "Kindle", color: "#FF9900", prefs: ["bsr", "top10_churn_rate", "rising_author_count", "ku_percentage_top20"] },
  { id: "tiktok", label: "TikTok", color: "#010101", darkColor: "#e2e4e8", prefs: ["posts_per_day", "avg_views", "unique_creators"] },
  { id: "reddit", label: "Reddit", color: "#FF4500", prefs: ["posts_per_day_avg", "dedicated_posts_per_day", "subscriber_count", "comments_per_post_avg"] },
  { id: "google_trends", label: "Google Trends", color: "#4285F4", prefs: ["interest_over_time"] },
  { id: "wikipedia", label: "Wikipedia", color: "#636466", darkColor: "#9ca0a6", prefs: ["page_views", "author_page_views"] },
  { id: "ao3", label: "AO3", color: "#990000", prefs: ["new_works"] },
  { id: "goodreads", label: "Goodreads", color: "#553B08", darkColor: "#c9a84c", prefs: ["new_reviews_sampled", "total_reviews", "total_ratings", "avg_rating", "review_count"] },
  { id: "tumblr", label: "Tumblr", color: "#35465C", darkColor: "#7b99b8", prefs: ["posts_per_day"] },
  { id: "amazon_reviews", label: "Amazon Reviews", color: "#FF9900", prefs: ["review_count"] },
  { id: "bluesky", label: "Bluesky", color: "#0085FF", prefs: ["posts_per_day", "total_likes", "total_reposts"] },
  { id: "openlibrary", label: "Open Library", color: "#3E7E3E", prefs: ["want_to_read_count", "currently_reading_count", "already_read_count"] },
  { id: "tmdb", label: "TMDB", color: "#01B4E4", prefs: ["popularity", "vote_count", "vote_avg"] },
  { id: "google_books", label: "Google Books", color: "#4285F4", prefs: ["ratings_count", "average_rating"] },
  { id: "arctic_shift", label: "Arctic Shift", color: "#FF6B35", prefs: ["posts_per_day", "mention_posts_per_day", "comments_per_post_avg"] },
  { id: "instagram", label: "Instagram", color: "#E1306C", prefs: ["media_count", "posts_per_day", "avg_likes", "avg_comments", "unique_creators"] },
  { id: "threads", label: "Threads", color: "#000000", darkColor: "#e2e4e8", prefs: ["posts_per_day", "total_likes", "total_replies", "total_reposts", "unique_creators"] },
];

// UI mapping: source_config keys to the source cards users should see.
// This intentionally differs from the backend snapshot mapping, which maps
// config keys to persisted signal sources rather than visible UI panels.
export const SOURCE_CONFIG_VISIBILITY_MAP: Record<string, string[]> = {
  keepa: ["kindle"],
  kindle: ["kindle"],
  reddit: ["reddit"],
  google_trends: ["google_trends"],
  wikipedia: ["wikipedia"],
  ao3: ["ao3"],
  goodreads: ["goodreads"],
  tumblr: ["tumblr"],
  amazon_reviews: ["amazon_reviews"],
  bluesky: ["bluesky"],
  openlibrary: ["openlibrary"],
  tmdb: ["tmdb"],
  google_books: ["google_books"],
  arctic_shift: ["arctic_shift"],
  instagram: ["instagram"],
  threads: ["threads"],
  tiktok: ["tiktok"],
};

function hasMeaningfulConfigValue(value: SourceConfigValue): boolean {
  if (value == null) return false;
  if (typeof value === "string") return value.trim().length > 0;
  if (typeof value === "number") return Number.isFinite(value);
  if (typeof value === "boolean") return value;
  if (Array.isArray(value)) return value.some((item) => hasMeaningfulConfigValue(item));
  if (typeof value === "object") {
    return Object.values(value as Record<string, unknown>).some((item) =>
      hasMeaningfulConfigValue(item),
    );
  }
  return false;
}

export function displaySourceConfig(
  sourceConfig: Record<string, unknown> | null | undefined,
): Record<string, unknown> {
  if (!sourceConfig || typeof sourceConfig !== "object") return {};
  return Object.fromEntries(
    Object.entries(sourceConfig).filter(([, value]) => hasMeaningfulConfigValue(value)),
  );
}

export function configuredSourceIds(
  sourceConfig: Record<string, unknown> | null | undefined,
): Set<string> {
  const configured = new Set<string>();
  const visibleConfig = displaySourceConfig(sourceConfig);

  for (const key of Object.keys(visibleConfig)) {
    const mappedSources = SOURCE_CONFIG_VISIBILITY_MAP[key] ?? [key];
    mappedSources.forEach((sourceId) => configured.add(sourceId));
  }
  return configured;
}

export function hasRenderableMetricRows(
  source: string,
  rows: MetricRowLike[],
): boolean {
  if (source === "amazon_reviews") {
    return rows.some((row) => row.metric_name.startsWith("review_count_"));
  }
  if (source === "google_trends") {
    return rows.some((row) => Number(row.metric_value ?? 0) > 0);
  }
  return rows.length > 0;
}

export function isRenderableCorroborationSource(
  source: string,
  value: unknown,
): boolean {
  if (value == null) return false;
  if (source === "google_trends" && typeof value === "object") {
    const payload = value as Record<string, unknown>;
    return Number(payload.recent_avg ?? 0) > 0;
  }
  return true;
}

export const FRIENDLY_LABELS: Record<string, Record<string, string>> = {
  google_trends: {
    interest_over_time: "relative interest",
    interest_7d_avg: "7-day avg interest",
    related_rising_count: "rising queries",
    breakout_flag: "breakout detected",
  },
  wikipedia: { page_views: "daily views", top_1000_flag: "top 1000 hit" },
  ao3: { new_works: "new fan works" },
  goodreads: {
    new_reviews_sampled: "new reviews",
    total_reviews: "total reviews",
    total_ratings: "total ratings",
    avg_rating: "avg rating",
    review_count: "total reviews",
  },
  bluesky: { posts_per_day: "posts/day", total_likes: "total likes", total_reposts: "total reposts" },
  openlibrary: {
    want_to_read_count: "want to read",
    currently_reading_count: "currently reading",
    already_read_count: "already read",
  },
  tmdb: { popularity: "popularity score", vote_count: "vote count", vote_avg: "avg rating" },
  google_books: { ratings_count: "total ratings", average_rating: "avg rating" },
  arctic_shift: {
    posts_per_day: "posts/day",
    mention_posts_per_day: "mention posts/day",
    comments_per_post_avg: "comments/post",
  },
  tumblr: { posts_per_day: "posts/day" },
  tiktok: { posts_per_day: "posts/day", avg_views: "avg views", unique_creators: "unique creators" },
  instagram: { media_count: "media count", posts_per_day: "posts/day", avg_likes: "avg likes", avg_comments: "avg comments", unique_creators: "unique creators" },
  threads: { posts_per_day: "posts/day", total_likes: "total likes", total_replies: "total replies", total_reposts: "total reposts", unique_creators: "unique creators" },
};

export const Y_LABELS: Record<string, Record<string, string>> = {
  google_trends: { interest_over_time: "Relative Interest", interest_7d_avg: "7-day Avg Interest", related_rising_count: "Rising Queries" },
  wikipedia: { page_views: "Daily Page Views" },
  ao3: { new_works: "New Works" },
  goodreads: {
    new_reviews_sampled: "Reviews",
    total_reviews: "Total Reviews",
    total_ratings: "Total Ratings",
    avg_rating: "Avg Rating",
    review_count: "Total Reviews",
  },
  tumblr: { posts_per_day: "Posts per Day" },
  bluesky: { posts_per_day: "Posts per Day", total_likes: "Likes", total_reposts: "Reposts" },
  openlibrary: { want_to_read_count: "Want to Read", currently_reading_count: "Currently Reading", already_read_count: "Already Read" },
  tmdb: { popularity: "TMDB Popularity", vote_count: "Vote Count", vote_avg: "Avg Rating (0\u201310)" },
  google_books: { ratings_count: "Total Ratings", average_rating: "Avg Rating (0\u20135)" },
  arctic_shift: { posts_per_day: "Posts per Day", mention_posts_per_day: "Mention Posts per Day", comments_per_post_avg: "Comments per Post" },
  tiktok: { posts_per_day: "Posts per Day", avg_views: "Avg Views per Post", unique_creators: "Unique Creators" },
  instagram: { media_count: "Total Media", posts_per_day: "Posts per Day", avg_likes: "Avg Likes", avg_comments: "Avg Comments", unique_creators: "Unique Creators" },
  threads: { posts_per_day: "Posts per Day", total_likes: "Total Likes", total_replies: "Total Replies", total_reposts: "Total Reposts", unique_creators: "Unique Creators" },
  reddit: { posts_per_day_avg: "Posts per Day", dedicated_posts_per_day: "Posts per Day", subscriber_count: "Subscribers", comments_per_post_avg: "Comments per Post" },
  kindle: { top10_churn_rate: "Churn Rate", ku_percentage_top20: "KU %", rising_author_count: "Authors", review_velocity: "Review Velocity" },
};

export const CHART_SUBTITLES: Record<string, Record<string, string>> = {
  google_trends: {
    interest_over_time: "Google\u2019s 0\u2013100 index: 100 = peak popularity in the time range, scaled relative to itself",
  },
  tmdb: {
    popularity: "Composite score based on views, votes, and watchlist adds across TMDB",
  },
  kindle: {
    top10_churn_rate: "Fraction of top-10 books that are new today (0 = no change, 1 = fully rotated)",
  },
};

export type ChartMeta = { yLabel: string; subtitle?: string };

export function getChartMeta(source: string, metricName: string): ChartMeta {
  const yLabel = Y_LABELS[source]?.[metricName] ?? "";
  const subtitle = CHART_SUBTITLES[source]?.[metricName];

  if (source === "kindle" && metricName.startsWith("bsr"))
    return { yLabel: "Amazon Rank", subtitle: "Lower rank = more sales. Scale is logarithmic." };
  if (source === "kindle" && metricName.startsWith("review_count"))
    return { yLabel: "Reviews" };
  if (source === "kindle" && metricName.startsWith("rating"))
    return { yLabel: "Star Rating" };

  if (yLabel) return { yLabel, subtitle };

  if (metricName.includes("count") || metricName.includes("views")) return { yLabel: "Count" };
  return { yLabel: "" };
}

export function resolveSourceColor(source: SourceDef, isDark?: boolean): string {
  if (!source.darkColor) return source.color;
  const dark = isDark ?? (typeof document !== "undefined" &&
    document.documentElement.getAttribute("data-theme") === "dark");
  return dark ? source.darkColor : source.color;
}

export function friendlyMetricLabel(source: string, name: string): string {
  const sourceLabels = FRIENDLY_LABELS[source];
  if (sourceLabels?.[name]) return sourceLabels[name];
  if (name.startsWith("bsr")) return "BSR rank";
  if (name.startsWith("review_count_")) return "review count";
  if (name.startsWith("rating_")) return "rating";
  return name.replace(/_/g, " ");
}
