import { useEffect, useState, type ReactNode } from "react";

import { getJson } from "../lib/api";
import { relativeDate } from "../lib/dates";
import type { BsrTimelinePoint, KindleAlert } from "../lib/types";
import ChartBoundary from "./ChartBoundary";
import LineChart from "./LineChart";

export default function AlertCard({
  alert,
  actions,
  showPrice,
}: {
  alert: KindleAlert;
  actions: ReactNode;
  showPrice?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [timeline, setTimeline] = useState<BsrTimelinePoint[]>([]);

  useEffect(() => {
    if (!expanded || !alert.book_id || !alert.category_id) return;
    getJson<{ items: BsrTimelinePoint[] }>(
      `/api/kindle/bsr-timeline?book_id=${alert.book_id}&category_id=${alert.category_id}`
    ).then((resp) => setTimeline(resp.items));
  }, [expanded, alert.book_id, alert.category_id]);

  const labels = timeline.map((row) => row.snapshot_date);
  const rawSeries = timeline.map((row) => row.bsr);
  const hasOnlyPositive = rawSeries.every((val) => typeof val === "number" && val > 0);
  const bsrSeries = rawSeries.map((val) => (typeof val === "number" && val > 0 ? val : null));
  const validPoints = bsrSeries.filter((val) => val !== null);
  const title = alert.author ? `${alert.title} \u2014 ${alert.author}` : alert.title;

  return (
    <div className="alert-card-block">
      <div className="row-between">
        <div>
          <h4>{title}</h4>
          <p className="muted">
            {alert.category_name ?? "Uncategorized"} ·{" "}
            {alert.spike_type ? `${alert.spike_type} · ` : ""}
            {relativeDate(alert.detected_date)}{" "}
            <span style={{ opacity: 0.6 }}>({alert.detected_date})</span>
          </p>
        </div>
        <div className="metrics-inline">
          <div>
            <span>BSR now</span>
            <strong>{alert.bsr_current ? `#${Math.round(alert.bsr_current).toLocaleString()}` : "\u2014"}</strong>
          </div>
          <div>
            <span>30d avg</span>
            <strong>{alert.bsr_30d_avg ? `#${Math.round(alert.bsr_30d_avg).toLocaleString()}` : "\u2014"}</strong>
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
          {timeline.length ? (
            showPrice ? (
              <div className="grid grid-2">
                <div className="card inner">
                  <strong>BSR</strong>
                  <LineChart
                    labels={labels}
                    series={[{ label: "BSR", data: bsrSeries, borderColor: "#FF9900" }]}
                    height={220}
                    yReverse
                    yLog
                  />
                </div>
                <div className="card inner">
                  <strong>Price</strong>
                  <LineChart
                    labels={labels}
                    series={[{
                      label: "Price",
                      data: timeline.map((row) => (row.price === null ? null : Number(row.price))),
                      borderColor: "#2ecc71",
                    }]}
                    height={220}
                  />
                </div>
              </div>
            ) : (
              <div className="card inner">
                <strong>BSR spike</strong>
                {validPoints.length > 1 ? (
                  <ChartBoundary>
                    <LineChart
                      labels={labels}
                      series={[{ label: "BSR", data: bsrSeries, borderColor: "#FF9900" }]}
                      height={220}
                      yReverse
                      yLog={hasOnlyPositive}
                    />
                  </ChartBoundary>
                ) : (
                  <p className="muted">Not enough valid BSR points to chart.</p>
                )}
              </div>
            )
          ) : (
            <p className="muted">No BSR timeline data for this alert.</p>
          )}
          {alert.corroboration && (
            <div className="card inner">
              <strong>Corroboration</strong>
              <pre>{JSON.stringify(alert.corroboration, null, 2)}</pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
