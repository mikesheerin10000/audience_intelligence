import { useEffect, useState, type ReactNode } from "react";

import { getJson } from "../lib/api";
import { relativeDate } from "../lib/dates";
import type { BsrTimelinePoint, TikTokTimelinePoint, UnifiedAlert } from "../lib/types";
import ChartBoundary from "./ChartBoundary";
import LineChart from "./LineChart";

const METRIC_LABELS: Record<string, string> = {
  bsr: "BSR",
  post_count: "Post Count",
  avg_views: "Avg Views",
  avg_likes: "Avg Likes",
  total_views: "Total Views",
};

const SOURCE_LABELS: Record<string, string> = {
  kindle: "Kindle BSR",
  tiktok_group: "TikTok Group",
  tiktok_book: "TikTok Book",
  google_trends: "Google Trends",
  reddit: "Reddit",
};

function KindleDetails({ alert }: { alert: UnifiedAlert }) {
  const [timeline, setTimeline] = useState<BsrTimelinePoint[]>([]);
  const [expanded, setExpanded] = useState(false);
  const ref = alert.source_ref;
  const details = alert.details || {};

  useEffect(() => {
    if (!expanded || !ref.book_id || !ref.category_id) return;
    getJson<{ items: BsrTimelinePoint[] }>(
      `/api/kindle/bsr-timeline?book_id=${ref.book_id}&category_id=${ref.category_id}`
    ).then((resp) => setTimeline(resp.items));
  }, [expanded, ref.book_id, ref.category_id]);

  const spikingCategories = (details.spiking_categories || []) as Array<{
    category: string; improvement: string; bsr: number; type: string;
  }>;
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
              <tr key={cat.category} style={{ borderBottom: "1px solid var(--border, #eee)" }}>
                <td style={{ padding: "0.2rem 0.4rem" }}>{cat.category}</td>
                <td style={{ padding: "0.2rem 0.4rem", textAlign: "right" }}>#{cat.bsr.toLocaleString()}</td>
                <td style={{ padding: "0.2rem 0.4rem", textAlign: "right", fontWeight: 600, color: "var(--success, #16a34a)" }}>{cat.improvement}</td>
                <td style={{ padding: "0.2rem 0.4rem" }}><span className="chip" style={{ fontSize: "0.7rem" }}>{cat.type}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {spikingCategories.length === 0 && details.category_name != null && (
        <div className="pill-row" style={{ marginTop: "0.25rem" }}>
          <span className="chip muted">{String(details.category_name)}</span>
        </div>
      )}
      <button className="button ghost" onClick={() => setExpanded((v) => !v)} style={{ fontSize: "0.8rem", marginTop: "0.25rem" }}>
        {expanded ? "Hide chart" : "BSR chart"}
      </button>
      {expanded && timeline.length > 1 && (
        <div className="card inner" style={{ marginTop: "0.5rem" }}>
          <ChartBoundary>
            <LineChart
              labels={timeline.map((r) => r.snapshot_date)}
              series={[{
                label: "BSR",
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
    ).then((resp) => setTimeline(resp.items));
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

export default function UnifiedAlertCard({
  alert,
  actions,
}: {
  alert: UnifiedAlert;
  actions: ReactNode;
}) {
  const sourceLabel = SOURCE_LABELS[alert.source] || alert.source;
  const metricLabel = alert.spike_metric ? (METRIC_LABELS[alert.spike_metric] || alert.spike_metric) : "";
  const improvementPct = alert.improvement != null ? `${(alert.improvement * 100).toFixed(0)}%` : null;
  const displayTitle = alert.subject_author
    ? `${alert.subject_title} -- ${alert.subject_author}`
    : alert.subject_title;

  return (
    <div className="alert-card-block">
      <div className="row-between">
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <span className="chip" style={{ fontSize: "0.7rem" }}>{sourceLabel}</span>
            <h4 style={{ margin: 0 }}>{displayTitle}</h4>
          </div>
          <p className="muted">
            {metricLabel && `${metricLabel} spike`}
            {improvementPct && ` (${improvementPct} improvement)`}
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

      <div className="button-row" style={{ marginTop: "0.5rem" }}>
        {actions}
      </div>

      {alert.corroboration && Object.keys(alert.corroboration).length > 0 && (
        <details style={{ marginTop: "0.5rem" }}>
          <summary className="muted" style={{ cursor: "pointer", fontSize: "0.85rem" }}>
            Corroboration ({Object.keys(alert.corroboration).length} sources)
          </summary>
          <pre style={{ fontSize: "0.75rem", whiteSpace: "pre-wrap", marginTop: "0.25rem" }}>
            {JSON.stringify(alert.corroboration, null, 2)}
          </pre>
        </details>
      )}
    </div>
  );
}
