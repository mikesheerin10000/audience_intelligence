import { useEffect, useState, type ReactNode } from "react";

import { getJson } from "../lib/api";
import { relativeDate } from "../lib/dates";
import type { TikTokAlert, TikTokTimelinePoint } from "../lib/types";
import ChartBoundary from "./ChartBoundary";
import LineChart from "./LineChart";

const METRIC_LABELS: Record<string, string> = {
  post_count: "Post Count",
  avg_views: "Avg Views",
  avg_likes: "Avg Likes",
};

export default function TikTokAlertCard({
  alert,
  actions,
}: {
  alert: TikTokAlert;
  actions: ReactNode;
}) {
  const [expanded, setExpanded] = useState(false);
  const [timeline, setTimeline] = useState<TikTokTimelinePoint[]>([]);

  useEffect(() => {
    if (!expanded || !alert.group_id) return;
    getJson<{ items: TikTokTimelinePoint[] }>(
      `/api/tiktok/timeline?group_id=${alert.group_id}`
    ).then((resp) => setTimeline(resp.items));
  }, [expanded, alert.group_id]);

  const metricLabel = METRIC_LABELS[alert.spike_metric] || alert.spike_metric;
  const improvementPct = alert.improvement != null ? `${(alert.improvement * 100).toFixed(0)}%` : "--";

  return (
    <div className="alert-card-block">
      <div className="row-between">
        <div>
          <h4>{alert.group_name || `Group #${alert.group_id}`}</h4>
          <p className="muted">
            {metricLabel} spike ({improvementPct} improvement) ·{" "}
            {alert.hashtags_display ? `#${alert.hashtags_display.split(", ")[0]}` : ""} ·{" "}
            {relativeDate(alert.detected_date)}{" "}
            <span style={{ opacity: 0.6 }}>({alert.detected_date})</span>
          </p>
        </div>
        <div className="metrics-inline">
          <div>
            <span>Current</span>
            <strong>{alert.current_value != null ? Math.round(alert.current_value).toLocaleString() : "--"}</strong>
          </div>
          <div>
            <span>7d avg</span>
            <strong>{alert.avg_7d != null ? Math.round(alert.avg_7d).toLocaleString() : "--"}</strong>
          </div>
          <div>
            <span>30d avg</span>
            <strong>{alert.avg_30d != null ? Math.round(alert.avg_30d).toLocaleString() : "--"}</strong>
          </div>
        </div>
      </div>

      <div className="button-row">
        {actions}
        <button className="button ghost" onClick={() => setExpanded((v) => !v)}>
          {expanded ? "Hide" : "Details"}
        </button>
      </div>

      {expanded && (
        <div className="details-block">
          {timeline.length > 1 ? (
            <div className="grid grid-2">
              <div className="card inner">
                <strong>Post Count</strong>
                <ChartBoundary>
                  <LineChart
                    labels={timeline.map((r) => r.snapshot_date)}
                    series={[{
                      label: "Posts",
                      data: timeline.map((r) => r.post_count),
                      borderColor: "#e74c3c",
                    }]}
                    height={200}
                  />
                </ChartBoundary>
              </div>
              <div className="card inner">
                <strong>Avg Views</strong>
                <ChartBoundary>
                  <LineChart
                    labels={timeline.map((r) => r.snapshot_date)}
                    series={[{
                      label: "Avg Views",
                      data: timeline.map((r) => r.avg_views),
                      borderColor: "#3498db",
                    }]}
                    height={200}
                  />
                </ChartBoundary>
              </div>
            </div>
          ) : (
            <p className="muted">Not enough timeline data to chart.</p>
          )}
          {alert.top_posts && alert.top_posts.length > 0 && (
            <div className="card inner">
              <strong>Top Posts</strong>
              <pre>{JSON.stringify(alert.top_posts, null, 2)}</pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
