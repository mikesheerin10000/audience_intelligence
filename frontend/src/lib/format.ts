export function fmtNum(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return n.toLocaleString();
}

export const CORR_SOURCE_LABELS: Record<string, string> = {
  google_trends: "Google Trends",
  wikipedia: "Wikipedia",
  reddit: "Reddit",
  tiktok: "TikTok",
  instagram: "Instagram",
  kindle: "Kindle BSR",
  youtube: "YouTube",
  web_intel: "Web Intelligence",
  ai_digest: "AI Brief",
};
