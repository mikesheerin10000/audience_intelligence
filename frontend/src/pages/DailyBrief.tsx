import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import type { BsrTimelinePoint, KindleAlert, Topic } from "../lib/types";
import ChartBoundary from "../components/ChartBoundary";
import JobConsole from "../components/JobConsole";
import LineChart from "../components/LineChart";

type TrackedCategory = { id: number; category_name: string; amazon_node_id: string };

const STATUS_TABS = [
  { id: "new", label: "New" },
  { id: "investigating", label: "Investigating" },
] as const;

export default function DailyBrief() {
  const navigate = useNavigate();
  const [status, setStatus] = useState<(typeof STATUS_TABS)[number]["id"]>("new");
  const [alerts, setAlerts] = useState<KindleAlert[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [watchlist, setWatchlist] = useState<Topic[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const [scanOpen, setScanOpen] = useState(false);
  const [topN, setTopN] = useState(50);
  const [categories, setCategories] = useState<TrackedCategory[]>([]);
  const [selectedCategoryId, setSelectedCategoryId] = useState<number | null>(null);
  const [isScanning, setIsScanning] = useState(false);

  useEffect(() => {
    getJson<{ items: TrackedCategory[] }>("/api/kindle/categories/tracked")
      .then((resp) => setCategories(resp.items))
      .catch(() => null);
  }, []);

  useEffect(() => {
    getJson<Record<string, number>>("/api/kindle/alerts/counts")
      .then((resp) => setCounts(resp))
      .catch(() => null);
  }, [refreshKey, jobId]);

  useEffect(() => {
    setError(null);
    getJson<{ items: KindleAlert[] }>(`/api/kindle/alerts?status=${status}`)
      .then((resp) => setAlerts(resp.items))
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load Kindle alerts"));
  }, [status, refreshKey, jobId]);

  useEffect(() => {
    getJson<{ items: Topic[] }>("/api/watchlist/topics?kindle_only=false")
      .then((resp) => setWatchlist(resp.items))
      .catch(() => setWatchlist([]));
  }, [refreshKey]);

  const handleScan = async () => {
    try {
      setIsScanning(true);
      const payload: { category_id?: number; top_n: number } = { top_n: topN };
      if (selectedCategoryId !== null) {
        payload.category_id = selectedCategoryId;
      }
      const resp = await postJson<{ job_id: string }>("/api/operations/kindle/scan", payload);
      setJobId(resp.job_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start scan");
    } finally {
      setIsScanning(false);
    }
  };

  const handleScanDone = () => {
    setRefreshKey((k) => k + 1);
  };

  const handleTrack = async (alertId: number) => {
    const resp = await postJson<{ topic_id: number; job_id: string | null }>(
      `/api/kindle/alerts/${alertId}/track`,
      { auto_setup: true },
    );
    const params = resp.job_id ? `?job_id=${resp.job_id}` : "";
    navigate(`/topics/${resp.topic_id}${params}`);
  };

  const handleStatus = async (alertId: number, nextStatus: string) => {
    await postJson(`/api/kindle/alerts/${alertId}/status`, { status: nextStatus });
    setRefreshKey((k) => k + 1);
  };

  const watchlistPreview = useMemo(() => watchlist.slice(0, 8), [watchlist]);

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Scan</p>
          <h1>Kindle signals first</h1>
          <p className="subtitle">
            Start with fresh Kindle spikes, then open a topic to corroborate with other sources.
          </p>
        </div>
        <div className="button-row">
          <button className="button ghost" onClick={() => setScanOpen((v) => !v)}>
            {scanOpen ? "Hide settings" : "Scan settings"}
          </button>
          <button className="button" onClick={handleScan} disabled={isScanning}>
            {isScanning ? "Scanning..." : "Run Kindle scan"}
          </button>
        </div>
      </header>

      {scanOpen && (
        <div className="card" style={{ marginBottom: "1rem" }}>
          <p className="muted" style={{ marginBottom: "0.75rem" }}>
            Fetches top N bestsellers from tracked Kindle categories via Keepa, stores BSR history, then detects organic spikes.
          </p>
          <div style={{ display: "flex", gap: "1rem", alignItems: "flex-end", flexWrap: "wrap" }}>
            <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
              <span className="muted">Top N</span>
              <input
                type="number"
                min={10}
                max={500}
                value={topN}
                onChange={(e) => setTopN(Math.max(10, Math.min(500, Number(e.target.value))))}
                style={{ width: "5rem" }}
              />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
              <span className="muted">Category</span>
              <select
                value={selectedCategoryId ?? ""}
                onChange={(e) => setSelectedCategoryId(e.target.value ? Number(e.target.value) : null)}
              >
                <option value="">All tracked categories</option>
                {categories.map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {cat.category_name}
                  </option>
                ))}
              </select>
            </label>
            <button className="button ghost" onClick={() => navigate("/operations?tab=admin")} style={{ fontSize: "0.85rem" }}>
              Manage categories
            </button>
          </div>
        </div>
      )}

      {error && (
        <div className="callout error">
          <strong>Backend unavailable.</strong>
          <span>{error}</span>
        </div>
      )}

      <JobConsole jobId={jobId} onDone={handleScanDone} />

      <div className="tabs">
        {STATUS_TABS.map((tab) => (
          <button
            key={tab.id}
            className={`tab${status === tab.id ? " is-active" : ""}`}
            onClick={() => setStatus(tab.id)}
          >
            {tab.label}
            <span className="chip muted">{counts[tab.id] ?? 0}</span>
          </button>
        ))}
      </div>

      <div className="grid grid-3">
        <div className="card span-2">
          <div className="row-between">
            <h3>Kindle signals</h3>
            <button className="button ghost" onClick={() => setRefreshKey((k) => k + 1)}>
              Refresh
            </button>
          </div>

          {!alerts.length && <div className="empty">No {status} Kindle signals.</div>}

          <div className="alert-list">
            {alerts.map((alert) => (
              <AlertRow
                key={alert.id}
                alert={alert}
                status={status}
                onOpen={() => navigate(`/topics/${alert.topic_id}`)}
                onTrack={() => handleTrack(alert.id)}
                onInvestigate={() => handleStatus(alert.id, "investigating")}
                onDismiss={() => handleStatus(alert.id, "dismissed")}
              />
            ))}
          </div>
        </div>

        <div className="card">
          <h3>Watchlist</h3>
          <p className="muted">Quick access to topics you care about.</p>
          {!watchlistPreview.length && <div className="empty">No tracked topics yet.</div>}
          <div className="list">
            {watchlistPreview.map((topic) => (
              <button
                key={topic.id}
                className="list-item"
                onClick={() => navigate(`/topics/${topic.id}`)}
              >
                <div>
                  <div className="list-title">{topic.display_name}</div>
                  <div className="list-subtitle">{topic.category ?? "Uncategorized"}</div>
                </div>
                <span className={topic.has_signals ? "chip" : "chip muted"}>
                  {topic.has_signals ? "Signals" : "Quiet"}
                </span>
              </button>
            ))}
          </div>
          {watchlist.length > watchlistPreview.length && (
            <p className="muted">Showing {watchlistPreview.length} of {watchlist.length} topics.</p>
          )}
        </div>
      </div>
    </section>
  );
}

function AlertRow({
  alert,
  status,
  onOpen,
  onTrack,
  onInvestigate,
  onDismiss,
}: {
  alert: KindleAlert;
  status: "new" | "investigating";
  onOpen: () => void;
  onTrack: () => void;
  onInvestigate: () => void;
  onDismiss: () => void;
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
            {alert.category_name ?? "Uncategorized"} · detected {alert.detected_date}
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
        {alert.topic_id ? (
          <button className="button" onClick={onOpen}>
            Open topic
          </button>
        ) : (
          <button className="button" onClick={onTrack}>
            Track
          </button>
        )}
        {status === "new" && (
          <button className="button ghost" onClick={onInvestigate}>
            Investigate
          </button>
        )}
        <button className="button ghost" onClick={onDismiss}>
          Dismiss
        </button>
        <button className="button ghost" onClick={() => setExpanded((v) => !v)}>
          {expanded ? "Hide spike" : "View spike"}
        </button>
      </div>

      {expanded && (
        <div className="details-block">
          {timeline.length ? (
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
          ) : (
            <p className="muted">No BSR timeline data for this alert.</p>
          )}
        </div>
      )}
    </div>
  );
}
