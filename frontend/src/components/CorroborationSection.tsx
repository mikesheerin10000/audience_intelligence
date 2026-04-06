import type { CSSProperties } from "react";

import {
  CORR_SOURCE_LABELS,
  renderableAiBrief,
  visibleCorroborationEntries,
} from "../lib/format";
import {
  InstagramCorroborationDetails,
  SerpapiNewsDetails,
  SerpapiOrganicDetails,
  TikTokCorroborationDetails,
  WebIntelDetails,
} from "./CorroborationDetails";

type Props = {
  corroboration?: Record<string, unknown> | null;
  hiddenSources?: string[];
  style?: CSSProperties;
};

export function getVisibleCorroborationSources(
  corroboration: Record<string, unknown> | null | undefined,
  hiddenSources: string[] = [],
): Array<[string, unknown]> {
  return visibleCorroborationEntries(corroboration, hiddenSources);
}

export function hasVisibleCorroborationSources(
  corroboration: Record<string, unknown> | null | undefined,
  hiddenSources: string[] = [],
): boolean {
  return getVisibleCorroborationSources(corroboration, hiddenSources).length > 0;
}

export function AiBriefCard({
  summary,
  sourceCount,
  style,
}: {
  summary: string | null;
  sourceCount?: number;
  style?: CSSProperties;
}) {
  if (!summary) return null;

  return (
    <div
      className="card"
      style={{
        marginBottom: "1rem",
        padding: "0.9rem 1rem",
        background: "var(--bg-highlight, rgba(37, 99, 235, 0.04))",
        borderLeft: "3px solid var(--accent, #2563eb)",
        ...style,
      }}
    >
      <strong style={{ color: "var(--accent, #2563eb)" }}>AI Brief</strong>
      {sourceCount && sourceCount > 0 && (
        <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.8rem" }}>
          Based on {sourceCount} corroboration source{sourceCount === 1 ? "" : "s"}.
        </p>
      )}
      <p style={{ margin: "0.4rem 0 0", lineHeight: 1.5 }}>{summary}</p>
    </div>
  );
}

function renderSourceDetails(key: string, data: Record<string, unknown>) {
  if (key === "google_trends") {
    return (
      <>
        {data.recent_avg != null && (
          <span>
            Recent avg: <strong>{Number(data.recent_avg).toFixed(0)}</strong>
          </span>
        )}
        {data.data_points != null && (
          <span className="muted">{String(data.data_points)} data points</span>
        )}
      </>
    );
  }

  if (key === "wikipedia") {
    return (
      <>
        {data.avg_daily_views != null && (
          <span>
            Avg daily views:{" "}
            <strong>{Number(data.avg_daily_views).toLocaleString()}</strong>
          </span>
        )}
        {data.total_views != null && (
          <span>
            Total (30d): <strong>{Number(data.total_views).toLocaleString()}</strong>
          </span>
        )}
      </>
    );
  }

  if (key === "serpapi_news") {
    return <SerpapiNewsDetails data={data} />;
  }

  if (key === "serpapi_organic") {
    return <SerpapiOrganicDetails data={data} />;
  }

  if (key === "reddit") {
    return (
      <>
        {data.recent_posts != null && (
          <span>
            Recent posts: <strong>{String(data.recent_posts)}</strong>
          </span>
        )}
        {data.unique_subreddits != null && (
          <span>
            Subreddits: <strong>{String(data.unique_subreddits)}</strong>
          </span>
        )}
      </>
    );
  }

  if (key === "goodreads") {
    return (
      <>
        {data.total_reviews != null && (
          <span>
            Reviews: <strong>{Number(data.total_reviews).toLocaleString()}</strong>
          </span>
        )}
        {data.total_ratings != null && (
          <span>
            Ratings: <strong>{Number(data.total_ratings).toLocaleString()}</strong>
          </span>
        )}
        {data.avg_rating != null && (
          <span>
            Avg rating: <strong>{Number(data.avg_rating).toFixed(2)}</strong>
          </span>
        )}
      </>
    );
  }

  if (key === "tiktok") {
    return <TikTokCorroborationDetails data={data} />;
  }

  if (key === "instagram") {
    return <InstagramCorroborationDetails data={data} />;
  }

  if (key === "kindle") {
    return (
      <>
        {data.bsr_current != null && (
          <span>
            BSR: <strong>{Number(data.bsr_current).toLocaleString()}</strong>
          </span>
        )}
        {data.bsr_7d_avg != null && (
          <span>
            7d avg: <strong>{Number(data.bsr_7d_avg).toLocaleString()}</strong>
          </span>
        )}
        {data.bsr_30d_avg != null && (
          <span>
            30d avg: <strong>{Number(data.bsr_30d_avg).toLocaleString()}</strong>
          </span>
        )}
        {data.trend != null && (
          <span>
            Trend: <strong>{String(data.trend)}</strong>
          </span>
        )}
        {data.matched_title != null && (
          <span className="muted">{String(data.matched_title)}</span>
        )}
      </>
    );
  }

  if (key === "web_intel") {
    return <WebIntelDetails data={data} />;
  }

  return (
    <pre style={{ fontSize: "0.75rem", whiteSpace: "pre-wrap", margin: 0 }}>
      {JSON.stringify(data, null, 2)}
    </pre>
  );
}

export default function CorroborationSection({
  corroboration,
  hiddenSources = [],
  style,
}: Props) {
  const sources = getVisibleCorroborationSources(corroboration, hiddenSources);
  if (sources.length === 0) return null;

  return (
    <details style={style}>
      <summary style={{ cursor: "pointer", fontWeight: 600, marginBottom: "0.5rem" }}>
        Corroboration ({sources.length} {sources.length === 1 ? "source" : "sources"})
      </summary>
      <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
        {sources.map(([key, value]) => {
          const data =
            value && typeof value === "object" && !Array.isArray(value)
              ? (value as Record<string, unknown>)
              : {};
          const label = CORR_SOURCE_LABELS[key] || key;

          return (
            <div key={key} className="card" style={{ padding: "0.5rem 0.75rem" }}>
              <strong style={{ fontSize: "0.85rem" }}>{label}</strong>
              <div
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  gap: "0.5rem",
                  marginTop: "0.2rem",
                  fontSize: "0.85rem",
                }}
              >
                {renderSourceDetails(key, data)}
              </div>
            </div>
          );
        })}
      </div>
    </details>
  );
}

export function aiBriefSummaryFromCorroboration(
  corroboration: Record<string, unknown> | null | undefined,
  hiddenSources: string[] = [],
): string | null {
  return renderableAiBrief({ corroboration, hiddenSources }).text;
}
