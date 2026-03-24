import { Link } from "react-router-dom";

import { relativeDate } from "../lib/dates";
import type { AgentFinding } from "../lib/types";

const SOURCE_LABELS: Record<string, string> = {
  kindle: "Kindle",
  tiktok_group: "TikTok",
  tiktok_book: "TikTok",
  instagram_group: "Instagram",
};

const SOURCE_FALLBACK_PATHS: Record<string, string> = {
  kindle: "/kindle",
  tiktok_group: "/tiktok",
  tiktok_book: "/tiktok",
  instagram_group: "/instagram",
};

export default function AgentFindingsCard({ finding }: { finding: AgentFinding }) {
  const sourceLabel = SOURCE_LABELS[finding.source] || finding.source;
  const improvementPct =
    finding.improvement != null ? `+${(finding.improvement * 100).toFixed(0)}%` : null;
  const displayTitle = finding.subject_author
    ? `${finding.subject_title} -- ${finding.subject_author}`
    : finding.subject_title;

  return (
    <div className="agent-finding-card">
      <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
        <span className="chip muted" style={{ fontSize: "0.65rem", flexShrink: 0 }}>
          {sourceLabel.toUpperCase()}
        </span>
        {finding.corroboration_score != null && (
          <span
            className="chip"
            style={{
              fontSize: "0.65rem",
              fontWeight: 600,
              background: "var(--success-bg, #dcfce7)",
              color: "var(--success, #16a34a)",
            }}
          >
            Score {finding.corroboration_score}
          </span>
        )}
        <Link
          to={
            finding.topic_id
              ? `/topics/${finding.topic_id}`
              : finding.asin
                ? `/book/${finding.asin}`
                : (SOURCE_FALLBACK_PATHS[finding.source] ?? "/kindle") + "?triage_status=high"
          }
          style={{ color: "inherit", textDecoration: "none", fontWeight: 600, fontSize: "0.95rem" }}
        >
          {displayTitle}
        </Link>
        {improvementPct && (
          <span style={{ color: "var(--success, #16a34a)", fontWeight: 600, fontSize: "0.8rem" }}>
            {improvementPct}
          </span>
        )}
        <span className="muted" style={{ fontSize: "0.75rem" }}>
          {relativeDate(finding.detected_date)}
        </span>
      </div>
      {finding.ai_digest && (
        <p style={{ margin: "0.35rem 0 0", fontSize: "0.85rem", lineHeight: 1.5, opacity: 0.9 }}>
          {finding.ai_digest}
        </p>
      )}
      {!finding.ai_digest && finding.triage_reasons && finding.triage_reasons.length > 0 && (
        <p className="muted" style={{ margin: "0.3rem 0 0", fontSize: "0.8rem" }}>
          {finding.triage_reasons.slice(0, 3).join(" / ")}
        </p>
      )}
    </div>
  );
}
