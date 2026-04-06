import { useEffect, useState } from "react";

import { fmtNum } from "../lib/format";
import ChartBoundary from "./ChartBoundary";
import DeferredLineChart from "./DeferredLineChart";

type TikTokPost = { id: string; author: string; desc: string; views: number; likes: number };
type DayBreakdown = { date: string; post_count: number; total_views: number; top_posts?: TikTokPost[] };

function TikTokPostList({ posts }: { posts: TikTokPost[] }) {
  const valid = posts.filter((p) => p.id && p.author);
  if (valid.length === 0) return null;
  return (
    <div style={{ marginTop: "0.25rem", width: "100%" }}>
      {valid.map((p, i) => (
        <div
          key={p.id || i}
          style={{
            padding: "0.25rem 0",
            borderBottom: "1px solid var(--border, #eee)",
            fontSize: "0.8rem",
          }}
        >
          <a
            href={`https://www.tiktok.com/@${p.author}/video/${p.id}`}
            target="_blank"
            rel="noopener noreferrer"
            style={{ fontWeight: 600 }}
          >
            @{p.author}
          </a>
          <span className="muted" style={{ marginLeft: "0.5rem" }}>{fmtNum(p.views)} views</span>
          <span className="muted" style={{ marginLeft: "0.5rem" }}>{fmtNum(p.likes)} likes</span>
          {p.desc && <p style={{ margin: "0.1rem 0 0", opacity: 0.8 }}>{p.desc}</p>}
        </div>
      ))}
    </div>
  );
}

export function TikTokCorroborationDetails({ data }: { data: Record<string, unknown> }) {
  const [selectedDay, setSelectedDay] = useState<string | null>(null);
  const breakdown = Array.isArray(data.daily_breakdown) ? (data.daily_breakdown as DayBreakdown[]) : [];
  const topPosts = Array.isArray(data.top_posts) ? (data.top_posts as TikTokPost[]) : [];
  const dates = breakdown.map((d) => d.date);

  useEffect(() => {
    if (selectedDay && !dates.includes(selectedDay)) setSelectedDay(null);
  }, [dates.join(","), selectedDay]);

  const selectedDayData = breakdown.find((d) => d.date === selectedDay);
  const selectedDayPosts = selectedDayData?.top_posts ?? [];

  return (
    <>
      {data.recent_posts != null && <span>Posts (7d): <strong>{fmtNum(Number(data.recent_posts))}</strong></span>}
      {data.total_views != null && <span>Views: <strong>{fmtNum(Number(data.total_views))}</strong></span>}
      {data.unique_creators != null && <span>Creators: <strong>{fmtNum(Number(data.unique_creators))}</strong></span>}
      {breakdown.length > 0 && (
        <div style={{ width: "100%", marginTop: "0.3rem" }}>
          <ChartBoundary>
            <DeferredLineChart
              labels={breakdown.map((d) => d.date)}
              series={[{ label: "Posts", data: breakdown.map((d) => d.post_count), borderColor: "#e74c3c" }]}
              height={160}
            />
          </ChartBoundary>
          <div style={{ display: "flex", gap: "0.25rem", marginTop: "0.3rem", flexWrap: "wrap" }}>
            {breakdown.map((d) => (
              <button
                key={d.date}
                className={`button ghost${selectedDay === d.date ? " active" : ""}`}
                style={{
                  fontSize: "0.7rem",
                  padding: "0.15rem 0.4rem",
                  opacity: d.post_count === 0 ? 0.4 : 1,
                  fontWeight: selectedDay === d.date ? 700 : 400,
                  borderBottom: selectedDay === d.date ? "2px solid var(--accent, #2563eb)" : "2px solid transparent",
                }}
                disabled={d.post_count === 0}
                onClick={() => setSelectedDay(selectedDay === d.date ? null : d.date)}
              >
                {d.date.slice(5)} ({d.post_count})
              </button>
            ))}
          </div>
          {selectedDay && selectedDayPosts.length > 0 && (
            <div style={{ width: "100%", marginTop: "0.25rem" }}>
              <strong style={{ fontSize: "0.8rem" }}>Top posts on {selectedDay}</strong>
              <TikTokPostList posts={selectedDayPosts} />
            </div>
          )}
          {selectedDay && selectedDayPosts.length === 0 && (
            <div className="muted" style={{ fontSize: "0.8rem", marginTop: "0.25rem" }}>
              No post details available for {selectedDay}
            </div>
          )}
        </div>
      )}
      {!selectedDay && topPosts.length > 0 && (
        <div style={{ width: "100%", marginTop: "0.3rem" }}>
          <strong style={{ fontSize: "0.8rem" }}>Top Posts (7d)</strong>
          <TikTokPostList posts={topPosts} />
        </div>
      )}
    </>
  );
}

export function InstagramCorroborationDetails({ data }: { data: Record<string, unknown> }) {
  const status = typeof data.status === "string" ? data.status : null;
  const generatedHashtags = Array.isArray(data.generated_hashtags)
    ? data.generated_hashtags.filter((item): item is string => typeof item === "string")
    : [];
  const summary =
    data.summary && typeof data.summary === "object" && !Array.isArray(data.summary)
      ? (data.summary as Record<string, unknown>)
      : null;
  const topPosts = Array.isArray(data.top_posts)
    ? data.top_posts.filter(
        (item): item is Record<string, unknown> =>
          !!item && typeof item === "object" && !Array.isArray(item),
      )
    : [];

  if (status === "unavailable") {
    return <span className="muted">Instagram corroboration unavailable</span>;
  }
  if (status === "empty") {
    return <span className="muted">No meaningful Instagram signal found</span>;
  }
  if (status === "error") {
    return <span className="muted">Instagram corroboration failed</span>;
  }

  return (
    <>
      {generatedHashtags.length > 0 && (
        <span style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem", flexWrap: "wrap" }}>
          <strong>Generated hashtags</strong>
          {generatedHashtags.map((tag) => (
            <span key={tag} className="chip muted" style={{ fontSize: "0.75rem" }}>#{tag}</span>
          ))}
        </span>
      )}
      {summary?.sample_post_count != null && (
        <span>Sample posts: <strong>{String(summary.sample_post_count)}</strong></span>
      )}
      {summary?.unique_creators != null && (
        <span>Creators: <strong>{String(summary.unique_creators)}</strong></span>
      )}
      {summary?.total_likes != null && (
        <span>Total likes: <strong>{Number(summary.total_likes).toLocaleString()}</strong></span>
      )}
      {topPosts.length > 0 && (
        <span className="muted">
          Top creators:{" "}
          {topPosts
            .map((post) => String(post.author || "").trim())
            .filter((name) => name.length > 0)
            .join(", ")}
        </span>
      )}
    </>
  );
}

export function WebIntelDetails({ data }: { data: Record<string, unknown> }) {
  if (data.parse_failed) {
    return <span className="muted">Web intelligence data unavailable</span>;
  }
  const mentions = Array.isArray(data.web_mentions) ? data.web_mentions as Array<Record<string, unknown>> : [];
  const buzzSummary = typeof data.buzz_summary === "string" ? data.buzz_summary : null;
  const adaptationStatus = typeof data.adaptation_status === "string" ? data.adaptation_status : null;
  const signalStrength = typeof data.signal_strength === "string" ? data.signal_strength : null;

  return (
    <>
      {signalStrength && signalStrength !== "none" && (
        <span>Signal: <strong>{signalStrength}</strong></span>
      )}
      {adaptationStatus && adaptationStatus !== "none" && (
        <span>Adaptation: <strong>{adaptationStatus}</strong></span>
      )}
      {buzzSummary && (
        <p style={{ margin: "0.2rem 0 0", fontSize: "0.8rem", lineHeight: 1.4, width: "100%" }}>
          {buzzSummary}
        </p>
      )}
      {mentions.length > 0 && (
        <div style={{ width: "100%", marginTop: "0.3rem" }}>
          {mentions.slice(0, 5).map((m, i) => {
            const src = String(m.source || "");
            const dt = m.date ? String(m.date) : null;
            const url = typeof m.url === "string" && m.url.startsWith("http") ? m.url : null;
            const title = m.title ? String(m.title) : null;
            const summary = m.summary ? String(m.summary) : null;
            return (
              <div key={i} style={{ padding: "0.2rem 0", borderBottom: "1px solid var(--border, #eee)", fontSize: "0.78rem" }}>
                <strong>{src}</strong>
                {dt && <span className="muted" style={{ marginLeft: "0.3rem" }}>{dt}</span>}
                {url ? (
                  <a href={url} target="_blank" rel="noopener noreferrer" style={{ marginLeft: "0.3rem" }}>
                    {title || "Link"}
                  </a>
                ) : (
                  title && <span style={{ marginLeft: "0.3rem" }}>{title}</span>
                )}
                {summary && <p style={{ margin: "0.1rem 0 0", opacity: 0.8 }}>{summary}</p>}
              </div>
            );
          })}
        </div>
      )}
    </>
  );
}

type SearchResultItem = {
  title?: string;
  source?: string;
  domain?: string;
  snippet?: string;
  link?: string;
  date?: string;
  position?: number;
};

function SearchResultList({
  items,
  sourceLabel,
}: {
  items: SearchResultItem[];
  sourceLabel: "source" | "domain";
}) {
  if (items.length === 0) return null;
  return (
    <div style={{ width: "100%", marginTop: "0.3rem" }}>
      {items.slice(0, 5).map((item, index) => {
        const label = sourceLabel === "source" ? item.source : item.domain;
        const href = typeof item.link === "string" && item.link.startsWith("http") ? item.link : null;
        return (
          <div
            key={`${item.title ?? "result"}-${index}`}
            style={{ padding: "0.2rem 0", borderBottom: "1px solid var(--border, #eee)", fontSize: "0.78rem" }}
          >
            {label && <strong>{label}</strong>}
            {item.date && <span className="muted" style={{ marginLeft: "0.3rem" }}>{item.date}</span>}
            {typeof item.position === "number" && item.position > 0 && (
              <span className="muted" style={{ marginLeft: "0.3rem" }}>#{item.position}</span>
            )}
            {href ? (
              <a href={href} target="_blank" rel="noopener noreferrer" style={{ marginLeft: "0.3rem" }}>
                {item.title || "Link"}
              </a>
            ) : (
              item.title && <span style={{ marginLeft: "0.3rem" }}>{item.title}</span>
            )}
            {item.snippet && <p style={{ margin: "0.1rem 0 0", opacity: 0.8 }}>{item.snippet}</p>}
          </div>
        );
      })}
    </div>
  );
}

export function SerpapiNewsDetails({ data }: { data: Record<string, unknown> }) {
  const items = Array.isArray(data.items) ? (data.items as SearchResultItem[]) : [];
  return (
    <>
      {data.matched_results != null && (
        <span>Matched articles: <strong>{String(data.matched_results)}</strong></span>
      )}
      {data.unique_sources != null && (
        <span>Outlets: <strong>{String(data.unique_sources)}</strong></span>
      )}
      <SearchResultList items={items} sourceLabel="source" />
    </>
  );
}

export function SerpapiOrganicDetails({ data }: { data: Record<string, unknown> }) {
  const items = Array.isArray(data.items) ? (data.items as SearchResultItem[]) : [];
  return (
    <>
      {data.matched_results != null && (
        <span>Matched pages: <strong>{String(data.matched_results)}</strong></span>
      )}
      {data.unique_domains != null && (
        <span>Domains: <strong>{String(data.unique_domains)}</strong></span>
      )}
      {data.best_position != null && (
        <span>Best rank: <strong>#{String(data.best_position)}</strong></span>
      )}
      <SearchResultList items={items} sourceLabel="domain" />
    </>
  );
}
