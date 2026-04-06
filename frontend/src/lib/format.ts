import { isRenderableCorroborationSource } from "./sources";

export function fmtNum(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return n.toLocaleString();
}

export const CORR_SOURCE_LABELS: Record<string, string> = {
  google_trends: "Google Trends",
  serpapi_news: "Google News",
  serpapi_organic: "Google Search",
  wikipedia: "Wikipedia",
  reddit: "Reddit",
  goodreads: "Goodreads",
  tiktok: "TikTok",
  instagram: "Instagram",
  kindle: "Kindle BSR",
  web_intel: "Web Intelligence",
  ai_digest: "AI Brief",
};

export function triageConfidenceLabel(status: string | null | undefined): string {
  switch (status) {
    case "high":
      return "High confidence";
    case "medium":
      return "Review queue";
    case "noise":
      return "Low confidence";
    default:
      return "Pending review";
  }
}

export function triageScoreText(score: number | null | undefined): string | null {
  if (score == null) return null;
  return `Internal rank ${score}`;
}

export function triageScoreTitle(
  score: number | null | undefined,
  reasons: string[] | null | undefined,
): string | undefined {
  if (score == null) return undefined;
  const lines = [
    `Internal ranking index: ${score}`,
    "Higher ranks reflect stronger corroboration across supporting sources.",
    "This is an internal ranking signal, not a probability.",
  ];
  if (reasons && reasons.length > 0) {
    lines.push(...reasons);
  }
  return lines.join("\n");
}

export function normalizeAiBriefText(text: string | null | undefined): string | null {
  if (!text) return null;

  const normalized = text
    .replace(/^\s*(?:\*\*)?\s*(?:executive (?:briefing|summary)|ai brief)\s*:\s*(?:\*\*)?\s*/i, "")
    .replace(/\*\*/g, "")
    .replace(/\*/g, "")
    .replace(/`/g, "")
    .replace(/\s+/g, " ")
    .trim();

  return normalized.length > 0 ? normalized : null;
}

type CorroborationRecord = Record<string, unknown>;

const CORROBORATION_META_KEYS = new Set(["ai_digest", "spiking_categories"]);

function extractAiDigestRaw(aiDigest: unknown): string | null {
  if (typeof aiDigest === "string") {
    const trimmed = aiDigest.trim();
    if (!trimmed) return null;
    if (trimmed.startsWith("{")) {
      try {
        const parsed = JSON.parse(trimmed) as Record<string, unknown>;
        if (typeof parsed.summary === "string" && parsed.summary.trim()) {
          return parsed.summary;
        }
      } catch {
        // Fall through to the raw string below.
      }
    }
    return trimmed;
  }
  if (aiDigest && typeof aiDigest === "object") {
    const summary = (aiDigest as CorroborationRecord).summary;
    return typeof summary === "string" ? summary : null;
  }
  return null;
}

function summarizeVisibleSource(key: string, value: unknown): string | null {
  const data = (value ?? {}) as CorroborationRecord;
  switch (key) {
    case "google_trends":
      return data.recent_avg != null
        ? `Google Trends is averaging ${String(data.recent_avg)}/100 interest.`
        : null;
    case "serpapi_news":
      return data.matched_results != null
        ? `Google News found ${String(data.matched_results)} matched articles across ${String(data.unique_sources ?? 0)} outlets.`
        : null;
    case "serpapi_organic":
      return data.matched_results != null
        ? `Google Search found ${String(data.matched_results)} matched pages across ${String(data.unique_domains ?? 0)} domains.`
        : null;
    case "wikipedia":
      return data.avg_daily_views != null
        ? `Wikipedia is averaging ${Number(data.avg_daily_views).toLocaleString()} daily views.`
        : null;
    case "reddit":
      return data.recent_posts != null
        ? `Reddit shows ${String(data.recent_posts)} posts across ${String(data.unique_subreddits ?? 0)} subreddits.`
        : null;
    case "goodreads":
      return data.total_reviews != null || data.total_ratings != null
        ? `Goodreads shows ${Number(data.total_reviews ?? 0).toLocaleString()} reviews and ${Number(data.total_ratings ?? 0).toLocaleString()} ratings.`
        : null;
    case "tiktok":
      return data.recent_posts != null
        ? `TikTok shows ${String(data.recent_posts)} posts and ${Number(data.total_views ?? 0).toLocaleString()} views.`
        : null;
    case "instagram": {
      const summary = (data.summary ?? {}) as CorroborationRecord;
      return summary.sample_post_count != null
        ? `Instagram shows ${String(summary.sample_post_count)} posts and ${Number(summary.total_likes ?? 0).toLocaleString()} likes.`
        : null;
    }
    case "web_intel":
      return typeof data.buzz_summary === "string"
        ? normalizeAiBriefText(data.buzz_summary)
        : null;
    default:
      return null;
  }
}

function aiBriefMentionsHiddenSource(text: string, visibleKeys: Set<string>): boolean {
  const lowered = text.toLowerCase();
  for (const [key, label] of Object.entries(CORR_SOURCE_LABELS)) {
    if (visibleKeys.has(key) || key === "ai_digest") continue;
    if (label.toLowerCase() !== "ai brief" && lowered.includes(label.toLowerCase())) {
      return true;
    }
  }
  return false;
}

export function visibleCorroborationEntries(
  corroboration: CorroborationRecord | null | undefined,
  hiddenSources: string[] = [],
): Array<[string, unknown]> {
  if (!corroboration) return [];
  const hidden = new Set(hiddenSources);
  return Object.entries(corroboration).filter(
    ([key, value]) =>
      !CORROBORATION_META_KEYS.has(key) &&
      !hidden.has(key) &&
      isRenderableCorroborationSource(key, value),
  );
}

export function renderableAiBrief({
  aiDigest,
  corroboration,
  hiddenSources = [],
}: {
  aiDigest?: unknown;
  corroboration?: CorroborationRecord | null;
  hiddenSources?: string[];
}): { text: string | null; sourceCount: number } {
  const visibleEntries = visibleCorroborationEntries(corroboration, hiddenSources);
  const sourceCount = visibleEntries.length;
  const visibleKeys = new Set(visibleEntries.map(([key]) => key));
  const nestedAiDigest = corroboration ? (corroboration.ai_digest as unknown) : null;
  const extracted = normalizeAiBriefText(
    extractAiDigestRaw(aiDigest) ?? extractAiDigestRaw(nestedAiDigest),
  );

  if (extracted && !aiBriefMentionsHiddenSource(extracted, visibleKeys)) {
    return { text: extracted, sourceCount };
  }

  const fallback = visibleEntries
    .map(([key, value]) => summarizeVisibleSource(key, value))
    .filter((value): value is string => Boolean(value))
    .slice(0, 2)
    .join(" ");

  return {
    text: fallback || null,
    sourceCount,
  };
}

export function extractAiBriefSummary(
  corroboration: Record<string, unknown> | null | undefined,
): string | null {
  if (!corroboration) return null;
  const digest = corroboration.ai_digest;
  return normalizeAiBriefText(extractAiDigestRaw(digest));
}
