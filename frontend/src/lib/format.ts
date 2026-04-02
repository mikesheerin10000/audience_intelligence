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

export function extractAiBriefSummary(
  corroboration: Record<string, unknown> | null | undefined,
): string | null {
  if (!corroboration) return null;
  const digest = corroboration.ai_digest;
  if (!digest || typeof digest !== "object" || Array.isArray(digest)) return null;
  const summary = (digest as Record<string, unknown>).summary;
  return normalizeAiBriefText(typeof summary === "string" ? summary : null);
}
