import { Link } from "react-router-dom";

import { relativeDate } from "../lib/dates";
import {
  normalizeAiBriefText,
  triageConfidenceLabel,
  triageScoreText,
  triageScoreTitle,
} from "../lib/format";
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

export default function AgentFindingsCard({
  finding,
  webIntelLoading = false,
}: {
  finding: AgentFinding;
  webIntelLoading?: boolean;
}) {
  const sourceLabel = SOURCE_LABELS[finding.source] || finding.source;
  const improvementPct =
    finding.improvement != null ? `+${(finding.improvement * 100).toFixed(0)}%` : null;
  const displayTitle = finding.subject_author
    ? `${finding.subject_title} -- ${finding.subject_author}`
    : finding.subject_title;
  const confidenceLabel = triageConfidenceLabel(finding.triage_status);
  const scoreText = triageScoreText(finding.corroboration_score);
  const scoreTitle = triageScoreTitle(finding.corroboration_score, finding.triage_reasons);
  const aiBrief = normalizeAiBriefText(finding.ai_digest);
  const scoreChipStyle =
    finding.triage_status === "medium"
      ? {
          background: "var(--warning-bg, #fef3c7)",
          color: "var(--warning, #b45309)",
        }
      : {
          background: "var(--success-bg, #dcfce7)",
          color: "var(--success, #16a34a)",
        };
  let destination =
    (SOURCE_FALLBACK_PATHS[finding.source] ?? "/kindle") +
    `?triage_status=${finding.triage_status || "high"}`;

  if (finding.topic_id) {
    destination = `/topics/${finding.topic_id}`;
  } else if (finding.asin) {
    destination = `/book/${finding.asin}`;
  } else if (finding.source === "tiktok_book" && finding.book_title) {
    // TikTok book discoveries can be reviewed directly from the discovery
    // workflow, including medium-confidence candidates that should not default
    // to the broader high-confidence dashboard filter.
    const params = new URLSearchParams();
    params.set("book_title", finding.book_title);
    params.set("source", "dashboard");
    params.set("view", "discoveries");
    params.set("triage_status", finding.triage_status || "medium");
    (finding.group_ids ?? []).forEach((groupId) => {
      params.append("group_id", String(groupId));
    });
    destination = `/tiktok?${params.toString()}`;
  }

  return (
    <div className="agent-finding-card">
      <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
        <span className="chip muted" style={{ fontSize: "0.65rem", flexShrink: 0 }}>
          {sourceLabel.toUpperCase()}
        </span>
        {finding.triage_status && finding.triage_status !== "pending" && (
          <span
            className="chip"
            style={{
              fontSize: "0.65rem",
              fontWeight: 600,
              ...scoreChipStyle,
            }}
          >
            {confidenceLabel}
          </span>
        )}
        {scoreText && (
          <span className="muted" style={{ fontSize: "0.75rem" }} title={scoreTitle}>
            {scoreText}
          </span>
        )}
        <Link
          to={destination}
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
      {aiBrief && (
        <p style={{ margin: "0.35rem 0 0", fontSize: "0.85rem", lineHeight: 1.5, opacity: 0.9 }}>
          <strong>AI Brief:</strong> {aiBrief}
        </p>
      )}
      {finding.web_intel_summary && (
        <p className="muted" style={{ margin: "0.3rem 0 0", fontSize: "0.8rem", lineHeight: 1.45 }}>
          <strong>Web Intelligence:</strong> {finding.web_intel_summary}
        </p>
      )}
      {!finding.web_intel_summary && webIntelLoading && (
        <p className="muted" style={{ margin: "0.3rem 0 0", fontSize: "0.8rem" }}>
          Web Intelligence loading...
        </p>
      )}
      {!aiBrief && !finding.web_intel_summary && !webIntelLoading && finding.triage_reasons && finding.triage_reasons.length > 0 && (
        <p className="muted" style={{ margin: "0.3rem 0 0", fontSize: "0.8rem" }}>
          {finding.triage_reasons.slice(0, 3).join(" / ")}
        </p>
      )}
    </div>
  );
}
