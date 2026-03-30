import { useEffect, useState, type ReactNode } from "react";

import { getJson } from "../lib/api";
import { relativeDate } from "../lib/dates";
import { fmtNum, CORR_SOURCE_LABELS } from "../lib/format";
import type { BsrTimelinePoint, InstagramTimelinePoint, TikTokTimelinePoint, UnifiedAlert } from "../lib/types";
import { bookSearchUrls } from "../lib/bookLinks";
import ChartBoundary from "./ChartBoundary";
import LineChart from "./LineChart";

const METRIC_LABELS: Record<string, string> = {
  bsr: "BSR",
  media_count: "Media Count",
  post_count: "Post Count",
  avg_views: "Avg Views",
  avg_likes: "Avg Likes",
  total_views: "Total Views",
};

const SOURCE_LABELS: Record<string, string> = {
  kindle: "Kindle BSR",
  tiktok_group: "TikTok Group",
  tiktok_book: "TikTok Book",
  instagram_group: "Instagram",
  google_trends: "Google Trends",
  reddit: "Reddit",
};

type CategoryWithTimeline = {
  category_id: number;
  category_name: string;
  data_points: number;
  timeline: BsrTimelinePoint[];
  note?: string | null;
  source_category_ids?: number[];
};

function KindleDetails({
  alert,
}: {
  alert: UnifiedAlert;
}) {
  const [timeline, setTimeline] = useState<BsrTimelinePoint[]>([]);
  const [expanded, setExpanded] = useState(false);
  const [selectedCatId, setSelectedCatId] = useState<number | null>(null);
  const [otherCats, setOtherCats] = useState<CategoryWithTimeline[]>([]);
  const [categoryNote, setCategoryNote] = useState<string | null>(null);
  const [otherError, setOtherError] = useState<string | null>(null);
  const [resolvedNames, setResolvedNames] = useState<Record<number, string>>({});
  const [timelineByCategoryId, setTimelineByCategoryId] = useState<Record<number, BsrTimelinePoint[]>>({});
  const [otherLoading, setOtherLoading] = useState(false);
  const ref = alert.source_ref;
  const details = alert.details || {};

  const spikingCategories = (details.spiking_categories || []) as Array<{
    category: string; category_id?: number; improvement: string; bsr: number; type: string;
  }>;

  const spikingCatIds = new Set(spikingCategories.map(c => c.category_id).filter(Boolean));

  function loadOtherCategories() {
    if (otherCats.length > 0 || !ref.book_id) return;
    setOtherLoading(true);
    setOtherError(null);
    getJson<{ items: CategoryWithTimeline[]; category_note?: string | null }>(
      `/api/kindle/book/${ref.book_id}/all-categories`
    )
      .then((resp) => {
        if (resp.category_note) setCategoryNote(resp.category_note);
        const allCats = resp.items;
        setTimelineByCategoryId((prev) => {
          const next = { ...prev };
          for (const cat of allCats) {
            next[cat.category_id] = cat.timeline || [];
          }
          return next;
        });
        const names: Record<number, string> = {};
        for (const cat of allCats) {
          if (cat.source_category_ids) {
            for (const srcId of cat.source_category_ids) {
              names[srcId] = cat.category_name;
            }
          }
        }
        setResolvedNames(names);
        setOtherCats(allCats.filter((c) => {
          if (spikingCatIds.has(c.category_id)) return false;
          if (c.source_category_ids) {
            for (const srcId of c.source_category_ids) {
              if (spikingCatIds.has(srcId)) return false;
            }
          }
          return true;
        }));
      })
      .catch(() => setOtherError("Failed to load other categories."))
      .finally(() => setOtherLoading(false));
  }

  const chartCatId = selectedCatId ?? ref.category_id;
  const cachedTimeline = chartCatId != null ? timelineByCategoryId[Number(chartCatId)] : undefined;
  const chartCatName = (chartCatId != null && typeof chartCatId === "number" && resolvedNames[chartCatId])
    || spikingCategories.find((c) => c.category_id === chartCatId)?.category
    || otherCats.find((c) => c.category_id === chartCatId)?.category_name
    || String(details.category_name || "Selected category");

  useEffect(() => {
    if (!expanded || !ref.book_id || !chartCatId) return;
    if (cachedTimeline && cachedTimeline.length > 0) {
      setTimeline(cachedTimeline);
      return;
    }
    getJson<{ items: BsrTimelinePoint[] }>(
      `/api/kindle/bsr-timeline?book_id=${ref.book_id}&category_id=${chartCatId}`
    )
      .then((resp) => {
        setTimeline(resp.items);
        setTimelineByCategoryId((prev) => ({ ...prev, [Number(chartCatId)]: resp.items }));
      })
      .catch(() => setTimeline([]));
  }, [expanded, ref.book_id, chartCatId, cachedTimeline]);

  const hasOnlyPositive = timeline.length > 0 && timeline.every((r) => r.bsr > 0);

  return (
    <>
      <div className="pill-row" style={{ marginTop: "0.25rem" }}>
        {details.spike_type != null && <span className="chip">{String(details.spike_type)}</span>}
        {details.price_current != null && (
          <span className="chip muted">${Number(details.price_current).toFixed(2)}</span>
        )}
      </div>
      {spikingCategories.length > 0 && (
        <div className="table-scroll">
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.8rem", marginTop: "0.4rem" }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--border, #ddd)", textAlign: "left" }}>
              <th style={{ padding: "0.2rem 0.4rem" }}>Category</th>
              <th style={{ padding: "0.2rem 0.4rem", textAlign: "right" }}>BSR</th>
              <th style={{ padding: "0.2rem 0.4rem", textAlign: "right" }}>Improvement</th>
              <th style={{ padding: "0.2rem 0.4rem" }}>Type</th>
            </tr>
          </thead>
          <tbody>
            {spikingCategories.map((cat) => (
              <tr
                key={cat.category_id ?? cat.category}
                style={{
                  borderBottom: "1px solid var(--border, #eee)",
                  cursor: cat.category_id ? "pointer" : undefined,
                  background: cat.category_id === chartCatId ? "var(--bg-highlight, rgba(37, 99, 235, 0.06))" : undefined,
                }}
                onClick={() => {
                  if (cat.category_id) {
                    setSelectedCatId(cat.category_id);
                    setExpanded(true);
                  }
                }}
              >
                <td style={{ padding: "0.2rem 0.4rem" }}>
                  {(cat.category_id && resolvedNames[cat.category_id]) || cat.category}
                </td>
                <td style={{ padding: "0.2rem 0.4rem", textAlign: "right" }}>#{cat.bsr.toLocaleString()}</td>
                <td style={{ padding: "0.2rem 0.4rem", textAlign: "right", fontWeight: 600, color: "var(--success, #16a34a)" }}>{cat.improvement}</td>
                <td style={{ padding: "0.2rem 0.4rem" }}><span className="chip" style={{ fontSize: "0.7rem" }}>{cat.type}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      )}
      {spikingCategories.length === 0 && details.category_name != null && (
        <div className="pill-row" style={{ marginTop: "0.25rem" }}>
          <span className="chip muted">{String(details.category_name)}</span>
        </div>
      )}
      {ref.book_id && (
        <details
          style={{ marginTop: "0.25rem" }}
          onToggle={(e) => {
            if ((e.target as HTMLDetailsElement).open) loadOtherCategories();
          }}
        >
          <summary className="muted" style={{ cursor: "pointer", fontSize: "0.8rem" }}>
            Other categories {otherLoading ? "(loading...)" : otherCats.length > 0 ? `(${otherCats.length})` : ""}
          </summary>
          {categoryNote && (
            <p className="muted" style={{ fontSize: "0.75rem", margin: "0.25rem 0 0" }}>{categoryNote}</p>
          )}
          {otherError && (
            <p className="muted" style={{ fontSize: "0.75rem", margin: "0.25rem 0 0", color: "var(--danger, #b91c1c)" }}>
              {otherError}
            </p>
          )}
          {otherCats.length > 0 && (
            <div className="table-scroll">
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.8rem", marginTop: "0.25rem" }}>
              <thead>
                <tr style={{ borderBottom: "1px solid var(--border, #ddd)", textAlign: "left" }}>
                  <th style={{ padding: "0.2rem 0.4rem" }}>Category</th>
                  <th style={{ padding: "0.2rem 0.4rem", textAlign: "right" }}>Data pts</th>
                </tr>
              </thead>
              <tbody>
                {otherCats.map((cat) => (
                  <tr
                    key={cat.category_id}
                    style={{
                      borderBottom: "1px solid var(--border, #eee)",
                      cursor: "pointer",
                      background: cat.category_id === chartCatId ? "var(--bg-highlight, rgba(37, 99, 235, 0.06))" : undefined,
                    }}
                    onClick={() => { setSelectedCatId(cat.category_id); setExpanded(true); }}
                  >
                    <td style={{ padding: "0.2rem 0.4rem" }}>
                      {cat.category_name}
                      {cat.note && (
                        <span className="muted" style={{ display: "block", fontSize: "0.7rem", fontStyle: "italic" }}>
                          {cat.note}
                        </span>
                      )}
                    </td>
                    <td style={{ padding: "0.2rem 0.4rem", textAlign: "right" }} className="muted">{cat.data_points}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          )}
        </details>
      )}
      <button className="button ghost" onClick={() => setExpanded((v) => !v)} style={{ fontSize: "0.8rem", marginTop: "0.25rem" }}>
        {expanded ? "Hide chart" : "BSR chart"}
      </button>
      {expanded && timeline.length > 1 && (
        <div className="card inner" style={{ marginTop: "0.5rem" }}>
          <div style={{ fontSize: "0.8rem", fontWeight: 600, marginBottom: "0.25rem" }}>
            {chartCatName}
          </div>
          <ChartBoundary>
            <LineChart
              labels={timeline.map((r) => r.snapshot_date)}
              series={[{
                label: `BSR - ${chartCatName}`,
                data: timeline.map((r) => (r.bsr > 0 ? r.bsr : null)),
                borderColor: "#FF9900",
              }]}
              height={200}
              yReverse
              yLog={hasOnlyPositive}
            />
          </ChartBoundary>
        </div>
      )}
    </>
  );
}

function TikTokGroupDetails({ alert }: { alert: UnifiedAlert }) {
  const [timeline, setTimeline] = useState<TikTokTimelinePoint[]>([]);
  const [expanded, setExpanded] = useState(false);
  const ref = alert.source_ref;
  const details = alert.details || {};
  const topPosts = (details.top_posts || []) as Array<{
    id?: string; author?: string; desc?: string;
    views?: number; likes?: number; hashtag?: string; book_title?: string;
  }>;

  useEffect(() => {
    if (!expanded || !ref.group_id) return;
    getJson<{ items: TikTokTimelinePoint[] }>(
      `/api/tiktok/timeline?group_id=${ref.group_id}`
    )
      .then((resp) => setTimeline(resp.items))
      .catch(() => setTimeline([]));
  }, [expanded, ref.group_id]);

  return (
    <>
      <button className="button ghost" onClick={() => setExpanded((v) => !v)} style={{ fontSize: "0.8rem", marginTop: "0.25rem" }}>
        {expanded ? "Hide details" : "Details"}
      </button>
      {expanded && (
        <div style={{ marginTop: "0.5rem" }}>
          {timeline.length > 1 && (
            <div className="grid grid-2">
              <div className="card inner">
                <strong>Post Count</strong>
                <ChartBoundary>
                  <LineChart
                    labels={timeline.map((r) => r.snapshot_date)}
                    series={[{ label: "Posts", data: timeline.map((r) => r.post_count), borderColor: "#e74c3c" }]}
                    height={180}
                  />
                </ChartBoundary>
              </div>
              <div className="card inner">
                <strong>Avg Views</strong>
                <ChartBoundary>
                  <LineChart
                    labels={timeline.map((r) => r.snapshot_date)}
                    series={[{ label: "Avg Views", data: timeline.map((r) => r.avg_views), borderColor: "#3498db" }]}
                    height={180}
                  />
                </ChartBoundary>
              </div>
            </div>
          )}
          {topPosts.length > 0 && (
            <div className="card inner" style={{ marginTop: "0.5rem" }}>
              <strong>Top Posts</strong>
              <div style={{ marginTop: "0.5rem" }}>
                {topPosts.map((p, i) => (
                  <div key={p.id || i} style={{ padding: "0.3rem 0", borderBottom: "1px solid var(--border, #eee)", fontSize: "0.9rem" }}>
                    <a
                      href={`https://www.tiktok.com/@${p.author}/video/${p.id}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      style={{ fontWeight: 600 }}
                    >
                      @{p.author}
                    </a>
                    <span className="muted" style={{ marginLeft: "0.5rem" }}>
                      {p.views != null ? `${Number(p.views).toLocaleString()} views` : ""}
                    </span>
                    {p.book_title && (
                      <span style={{ marginLeft: "0.5rem", fontWeight: 500, color: "var(--accent, #2563eb)" }}>
                        {p.book_title}
                      </span>
                    )}
                    <p style={{ margin: "0.15rem 0 0", opacity: 0.8 }}>{p.desc || ""}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </>
  );
}

function InstagramGroupDetails({ alert }: { alert: UnifiedAlert }) {
  const [timeline, setTimeline] = useState<InstagramTimelinePoint[]>([]);
  const [expanded, setExpanded] = useState(false);
  const ref = alert.source_ref;
  const details = alert.details || {};
  const topPosts = (details.top_posts || []) as Array<{
    id?: string; author?: string; caption?: string;
    likes?: number; comments?: number;
  }>;

  useEffect(() => {
    if (!expanded || !ref.group_id) return;
    getJson<{ items: InstagramTimelinePoint[] }>(
      `/api/instagram/timeline?group_id=${ref.group_id}`
    )
      .then((resp) => setTimeline(resp.items))
      .catch(() => setTimeline([]));
  }, [expanded, ref.group_id]);

  return (
    <>
      <button className="button ghost" onClick={() => setExpanded((v) => !v)} style={{ fontSize: "0.8rem", marginTop: "0.25rem" }}>
        {expanded ? "Hide details" : "Details"}
      </button>
      {expanded && (
        <div style={{ marginTop: "0.5rem" }}>
          {timeline.length > 1 && (
            <div className="grid grid-2">
              <div className="card inner">
                <strong>Media Count</strong>
                <ChartBoundary>
                  <LineChart
                    labels={timeline.map((r) => r.snapshot_date)}
                    series={[{ label: "Media Count", data: timeline.map((r) => r.media_count), borderColor: "#e1306c" }]}
                    height={180}
                  />
                </ChartBoundary>
              </div>
              <div className="card inner">
                <strong>Avg Likes</strong>
                <ChartBoundary>
                  <LineChart
                    labels={timeline.map((r) => r.snapshot_date)}
                    series={[{ label: "Avg Likes", data: timeline.map((r) => r.avg_likes), borderColor: "#833ab4" }]}
                    height={180}
                  />
                </ChartBoundary>
              </div>
            </div>
          )}
          {topPosts.length > 0 && (
            <div className="card inner" style={{ marginTop: "0.5rem" }}>
              <strong>Top Posts</strong>
              <div style={{ marginTop: "0.5rem" }}>
                {topPosts.map((p, i) => (
                  <div key={p.id || i} style={{ padding: "0.3rem 0", borderBottom: "1px solid var(--border, #eee)", fontSize: "0.9rem" }}>
                    <span style={{ fontWeight: 600 }}>@{p.author}</span>
                    <span className="muted" style={{ marginLeft: "0.5rem" }}>
                      {p.likes != null ? `${Number(p.likes).toLocaleString()} likes` : ""}
                    </span>
                    <p style={{ margin: "0.15rem 0 0", opacity: 0.8 }}>{p.caption || ""}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </>
  );
}

function TikTokBookDetails({ alert }: { alert: UnifiedAlert }) {
  const details = alert.details || {};
  const groupNames = (details.group_names || []) as string[];

  return (
    <div className="pill-row" style={{ marginTop: "0.25rem" }}>
      {groupNames.map((name) => (
        <span key={name} className="chip muted">{name}</span>
      ))}
      {details.velocity_ratio != null && (
        <span className="chip">velocity: {Number(details.velocity_ratio).toFixed(1)}x</span>
      )}
    </div>
  );
}

type TikTokPost = { id: string; author: string; desc: string; views: number; likes: number };
type DayBreakdown = { date: string; post_count: number; total_views: number; top_posts?: TikTokPost[] };

function TikTokPostList({ posts }: { posts: TikTokPost[] }) {
  const valid = posts.filter((p) => p.id && p.author);
  if (valid.length === 0) return null;
  return (
    <div style={{ marginTop: "0.25rem" }}>
      {valid.map((p, i) => (
        <div key={p.id || i} style={{ padding: "0.25rem 0", borderBottom: "1px solid var(--border, #eee)", fontSize: "0.8rem" }}>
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

function TikTokCorroborationDetails({ data }: { data: Record<string, unknown> }) {
  const [selectedDay, setSelectedDay] = useState<string | null>(null);
  const breakdown = Array.isArray(data.daily_breakdown) ? (data.daily_breakdown as DayBreakdown[]) : [];
  const topPosts = Array.isArray(data.top_posts) ? (data.top_posts as TikTokPost[]) : [];
  const dates = breakdown.map((d) => d.date);
  useEffect(() => {
    if (selectedDay && !dates.includes(selectedDay)) setSelectedDay(null);
  }, [dates.join(",")]);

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
            <LineChart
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

function AiDigestSection({ corroboration }: { corroboration?: Record<string, unknown> | null }) {
  if (!corroboration) return null;
  const digest = corroboration.ai_digest as Record<string, unknown> | undefined;
  if (!digest?.summary) return null;

  return (
    <div
      className="card inner"
      style={{
        marginTop: "0.5rem",
        padding: "0.6rem 0.8rem",
        background: "var(--bg-highlight, rgba(37, 99, 235, 0.04))",
        borderLeft: "3px solid var(--accent, #2563eb)",
      }}
    >
      <strong style={{ fontSize: "0.8rem", color: "var(--accent, #2563eb)" }}>AI Brief</strong>
      <p style={{ margin: "0.25rem 0 0", fontSize: "0.85rem", lineHeight: 1.5 }}>
        {String(digest.summary)}
      </p>
    </div>
  );
}

function WebIntelDetails({ data }: { data: Record<string, unknown> }) {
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

function CorroborationSection({
  corroboration,
  hiddenSources = [],
}: {
  corroboration?: Record<string, unknown> | null;
  hiddenSources?: string[];
}) {
  if (!corroboration) return null;
  const hiddenSourceSet = new Set(hiddenSources);
  // Filter out spiking_categories (shown in KindleDetails) and ai_digest (shown separately)
  const sources = Object.entries(corroboration).filter(
    ([key]) =>
      key !== "spiking_categories" &&
      key !== "ai_digest" &&
      !hiddenSourceSet.has(key)
  );
  if (sources.length === 0) return null;

  return (
    <details style={{ marginTop: "0.5rem" }}>
      <summary className="muted" style={{ cursor: "pointer", fontSize: "0.85rem" }}>
        Corroboration ({sources.length} {sources.length === 1 ? "source" : "sources"})
      </summary>
      <div style={{ marginTop: "0.4rem", display: "flex", flexDirection: "column", gap: "0.4rem" }}>
        {sources.map(([key, val]) => {
          const label = CORR_SOURCE_LABELS[key] || key;
          const data = val as Record<string, unknown>;
          return (
            <div key={key} className="card inner" style={{ padding: "0.4rem 0.6rem" }}>
              <strong style={{ fontSize: "0.8rem" }}>{label}</strong>
              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginTop: "0.2rem", fontSize: "0.8rem" }}>
                {key === "google_trends" && (
                  <>
                    {data.recent_avg != null && <span>Recent avg: <strong>{Number(data.recent_avg).toFixed(0)}</strong></span>}
                    {data.data_points != null && <span className="muted">{String(data.data_points)} data points</span>}
                  </>
                )}
                {key === "wikipedia" && (
                  <>
                    {data.avg_daily_views != null && <span>Avg daily views: <strong>{Number(data.avg_daily_views).toLocaleString()}</strong></span>}
                    {data.total_views != null && <span>Total (30d): <strong>{Number(data.total_views).toLocaleString()}</strong></span>}
                  </>
                )}
                {key === "reddit" && (
                  <>
                    {data.recent_posts != null && <span>Recent posts: <strong>{String(data.recent_posts)}</strong></span>}
                    {data.unique_subreddits != null && <span>Subreddits: <strong>{String(data.unique_subreddits)}</strong></span>}
                    {data.total_score != null && <span>Total score: <strong>{Number(data.total_score).toLocaleString()}</strong></span>}
                    {Array.isArray(data.subreddits) && data.subreddits.length > 0 && (
                      <span className="muted">r/{(data.subreddits as string[]).slice(0, 5).join(", r/")}</span>
                    )}
                  </>
                )}
                {key === "tiktok" && (
                  <TikTokCorroborationDetails data={data} />
                )}
                {key === "instagram" && (
                  <InstagramCorroborationDetails data={data} />
                )}
                {key === "kindle" && (
                  <>
                    {data.bsr_current != null && <span>BSR: <strong>{Number(data.bsr_current).toLocaleString()}</strong></span>}
                    {data.bsr_7d_avg != null && <span>7d avg: <strong>{Number(data.bsr_7d_avg).toLocaleString()}</strong></span>}
                    {data.bsr_30d_avg != null && <span>30d avg: <strong>{Number(data.bsr_30d_avg).toLocaleString()}</strong></span>}
                    {data.trend != null && <span>Trend: <strong>{String(data.trend)}</strong></span>}
                    {data.matched_title != null && <span className="muted">{String(data.matched_title)}</span>}
                  </>
                )}
                {key === "youtube" && (
                  <>
                    {data.video_count != null && <span>Videos: <strong>{String(data.video_count)}</strong></span>}
                    {data.total_views != null && <span>Total views: <strong>{Number(data.total_views).toLocaleString()}</strong></span>}
                    {data.unique_creators != null && <span>Creators: <strong>{String(data.unique_creators)}</strong></span>}
                  </>
                )}
                {key === "web_intel" && (
                  <WebIntelDetails data={data} />
                )}
                {key === "ai_digest" && typeof data.summary === "string" && (
                  <p style={{ margin: 0, fontSize: "0.8rem", lineHeight: 1.4 }}>{data.summary}</p>
                )}
                {!["google_trends", "wikipedia", "reddit", "tiktok", "instagram", "kindle", "youtube", "web_intel", "ai_digest"].includes(key) && (
                  <pre style={{ fontSize: "0.75rem", whiteSpace: "pre-wrap", margin: 0 }}>
                    {JSON.stringify(data, null, 2)}
                  </pre>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </details>
  );
}

function InstagramCorroborationDetails({ data }: { data: Record<string, unknown> }) {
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

export default function UnifiedAlertCard({
  alert,
  actions,
  headerControl,
  hiddenCorroborationSources = [],
}: {
  alert: UnifiedAlert;
  actions: ReactNode;
  headerControl?: ReactNode;
  hiddenCorroborationSources?: string[];
}) {
  const sourceLabel = SOURCE_LABELS[alert.source] || alert.source;
  const metricLabel = alert.spike_metric ? (METRIC_LABELS[alert.spike_metric] || alert.spike_metric) : "";
  const improvementPct = alert.improvement != null ? `${(alert.improvement * 100).toFixed(0)}%` : null;
  const signalLabel = alert.improvement != null
    ? (alert.improvement >= 2.0 ? "Breakout signal" : alert.improvement >= 0.5 ? "Early but rising" : "New signal")
    : "New signal";
  const displayTitle = alert.subject_author
    ? `${alert.subject_title} -- ${alert.subject_author}`
    : alert.subject_title;

  const showBookLinks = ["kindle", "tiktok_book"].includes(alert.source);
  const asin = typeof alert.source_ref?.asin === "string" ? alert.source_ref.asin : null;
  const links = showBookLinks
    ? bookSearchUrls(alert.subject_title, alert.subject_author, asin)
    : null;

  return (
    <div className="alert-card-block">
      <div className="row-between">
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
            {headerControl}
            <span className="chip" style={{ fontSize: "0.7rem" }}>{sourceLabel}</span>
            {alert.triage_status && alert.triage_status !== "pending" && (
              <span
                className="chip"
                title={
                  alert.corroboration_score != null
                    ? `Score: ${alert.corroboration_score}/100${
                        alert.triage_reasons ? "\n" + (alert.triage_reasons as string[]).join("\n") : ""
                      }`
                    : undefined
                }
                style={{
                  fontSize: "0.65rem",
                  fontWeight: 600,
                  background:
                    alert.triage_status === "high"
                      ? "var(--success-bg, #dcfce7)"
                      : alert.triage_status === "medium"
                        ? "var(--warning-bg, #fef9c3)"
                        : "var(--muted-bg, #f3f4f6)",
                  color:
                    alert.triage_status === "high"
                      ? "var(--success, #16a34a)"
                      : alert.triage_status === "medium"
                        ? "var(--warning, #a16207)"
                        : "var(--muted, #6b7280)",
                }}
              >
                {alert.triage_status === "high"
                  ? `HIGH ${alert.corroboration_score ?? ""}`
                  : alert.triage_status === "medium"
                    ? `MED ${alert.corroboration_score ?? ""}`
                    : `NOISE ${alert.corroboration_score ?? ""}`}
              </span>
            )}
            <h4 style={{ margin: 0 }}>{displayTitle}</h4>
            {links && (
              <span style={{ display: "inline-flex", gap: "0.3rem", marginLeft: "0.2rem" }}>
                <a href={links.google} target="_blank" rel="noopener noreferrer"
                  aria-label={`Google search for ${alert.subject_title}`}
                  style={{ fontSize: "0.75rem", color: "var(--muted, #666)" }}>Google</a>
                <a href={links.amazon} target="_blank" rel="noopener noreferrer"
                  aria-label={links.amazonLabel}
                  style={{ fontSize: "0.75rem", color: "var(--muted, #666)" }}>Amazon</a>
                <a href={links.goodreads} target="_blank" rel="noopener noreferrer"
                  aria-label={`Goodreads search for ${alert.subject_title}`}
                  style={{ fontSize: "0.75rem", color: "var(--muted, #666)" }}>GR</a>
              </span>
            )}
          </div>
          <p className="muted">
            <strong>{signalLabel}</strong>
            {metricLabel && ` -- ${metricLabel}`}
            {improvementPct && ` (+${improvementPct})`}
            {" -- "}
            {relativeDate(alert.detected_date)}{" "}
            <span style={{ opacity: 0.6 }}>({alert.detected_date})</span>
          </p>
        </div>
        <div className="metrics-inline">
          {alert.current_value != null && (
            <div>
              <span>Current</span>
              <strong>{alert.source === "kindle"
                ? `#${Math.round(alert.current_value).toLocaleString()}`
                : Math.round(alert.current_value).toLocaleString()}</strong>
            </div>
          )}
          {alert.avg_7d != null && (
            <div>
              <span>7d avg</span>
              <strong>{alert.source === "kindle"
                ? `#${Math.round(alert.avg_7d).toLocaleString()}`
                : Math.round(alert.avg_7d).toLocaleString()}</strong>
            </div>
          )}
          {alert.avg_30d != null && (
            <div>
              <span>30d avg</span>
              <strong>{alert.source === "kindle"
                ? `#${Math.round(alert.avg_30d).toLocaleString()}`
                : Math.round(alert.avg_30d).toLocaleString()}</strong>
            </div>
          )}
        </div>
      </div>

      {alert.source === "kindle" && <KindleDetails alert={alert} />}
      {alert.source === "tiktok_group" && <TikTokGroupDetails alert={alert} />}
      {alert.source === "tiktok_book" && <TikTokBookDetails alert={alert} />}
      {alert.source === "instagram_group" && <InstagramGroupDetails alert={alert} />}

      <AiDigestSection corroboration={alert.corroboration} />

      <div className="button-row" style={{ marginTop: "0.5rem" }}>
        {actions}
      </div>

      <CorroborationSection
        corroboration={alert.corroboration}
        hiddenSources={hiddenCorroborationSources}
      />
    </div>
  );
}
