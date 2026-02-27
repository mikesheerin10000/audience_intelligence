import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import type { BsrTimelinePoint, KindleAlert, KindleCategory, Topic } from "../lib/types";
import ChartBoundary from "../components/ChartBoundary";
import JobConsole from "../components/JobConsole";
import LineChart from "../components/LineChart";

const STATUS_TABS = [
  { id: "new", label: "New" },
  { id: "investigating", label: "Investigating" },
] as const;

const AGE_OPTIONS = [
  { value: 7, label: "Last 7 days" },
  { value: 30, label: "Last 30 days" },
  { value: 90, label: "Last 90 days" },
  { value: 0, label: "All time" },
] as const;

const SORT_OPTIONS = [
  { value: "detected_date_desc", label: "Newest first" },
  { value: "bsr_improvement_desc", label: "Biggest spike" },
] as const;

function catLabel(cat: KindleCategory): string {
  const path = cat.category_path?.replace(/^Kindle Store\s*>\s*/, "");
  if (path && path !== cat.category_name) return path;
  return cat.category_name;
}

function relativeDate(dateStr: string | null | undefined): string {
  if (!dateStr) return "";
  const now = new Date();
  const d = new Date(dateStr + "T00:00:00");
  const diffMs = now.getTime() - d.getTime();
  const days = Math.floor(diffMs / 86400000);
  if (days < 0) return dateStr;
  if (days === 0) return "today";
  if (days === 1) return "1d ago";
  if (days < 30) return `${days}d ago`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months}mo ago`;
  const years = Math.floor(months / 12);
  return `${years}y ago`;
}

export default function DailyBrief() {
  const navigate = useNavigate();
  const [status, setStatus] = useState<(typeof STATUS_TABS)[number]["id"]>("new");
  const [alerts, setAlerts] = useState<KindleAlert[]>([]);
  const [counts, setCounts] = useState<Record<string, number | string>>({});
  const [watchlist, setWatchlist] = useState<Topic[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const [scanOpen, setScanOpen] = useState(false);
  const [topN, setTopN] = useState(50);
  const [selectedCategoryId, setSelectedCategoryId] = useState<number | null>(null);
  const [isScanning, setIsScanning] = useState(false);

  const [maxAgeDays, setMaxAgeDays] = useState(30);
  const [sortOrder, setSortOrder] = useState("detected_date_desc");

  const [allCategories, setAllCategories] = useState<KindleCategory[]>([]);
  const [catRefreshKey, setCatRefreshKey] = useState(0);

  const [showFullWatchlist, setShowFullWatchlist] = useState(false);

  const trackedCategories = useMemo(() => allCategories.filter((c) => c.tracked), [allCategories]);
  const untrackedCategories = useMemo(() => allCategories.filter((c) => !c.tracked), [allCategories]);

  useEffect(() => {
    getJson<{ items: KindleCategory[] }>("/api/kindle/categories")
      .then((resp) => setAllCategories(resp.items))
      .catch(() => null);
  }, [catRefreshKey]);

  const ageParam = maxAgeDays > 0 ? `&max_age_days=${maxAgeDays}` : "";

  useEffect(() => {
    getJson<Record<string, number | string>>(`/api/kindle/alerts/counts?_=${refreshKey}${ageParam}`)
      .then((resp) => setCounts(resp))
      .catch(() => null);
  }, [refreshKey, ageParam]);

  useEffect(() => {
    setError(null);
    getJson<{ items: KindleAlert[] }>(
      `/api/kindle/alerts?status=${status}&sort=${sortOrder}${ageParam}&_=${refreshKey}`
    )
      .then((resp) => setAlerts(resp.items))
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load Kindle alerts"));
  }, [status, refreshKey, sortOrder, ageParam]);

  useEffect(() => {
    getJson<{ items: Topic[] }>("/api/watchlist/topics?kindle_only=false")
      .then((resp) => setWatchlist(resp.items))
      .catch(() => setWatchlist([]));
  }, [refreshKey]);

  const handleScan = async () => {
    if (trackedCategories.length === 0) return;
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

  const handleScanDone = useCallback(() => {
    setRefreshKey((k) => k + 1);
  }, []);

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

  const handleTrackCategory = async (categoryId: number) => {
    await postJson("/api/kindle/categories/set-tracked", { track_ids: [categoryId], untrack_ids: [] });
    setCatRefreshKey((k) => k + 1);
  };

  const handleUntrackCategory = async (categoryId: number) => {
    await postJson("/api/kindle/categories/set-tracked", { track_ids: [], untrack_ids: [categoryId] });
    setCatRefreshKey((k) => k + 1);
  };

  const watchlistPreview = useMemo(() => watchlist.slice(0, 8), [watchlist]);
  const displayedWatchlist = showFullWatchlist ? watchlist : watchlistPreview;
  const lastScanDate = counts["_last_scan_date"] as string | null | undefined;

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
          {lastScanDate && (
            <span className="chip muted">Last scan: {relativeDate(lastScanDate)}</span>
          )}
          <button className="button ghost" onClick={() => setScanOpen((v) => !v)}>
            {scanOpen ? "Hide settings" : "Scan settings"}
          </button>
          <button
            className="button"
            onClick={handleScan}
            disabled={isScanning || trackedCategories.length === 0}
          >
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
                min={1}
                max={500}
                value={topN}
                onChange={(e) => setTopN(Math.max(1, Math.min(500, Number(e.target.value))))}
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
                {trackedCategories.map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {catLabel(cat)}
                  </option>
                ))}
              </select>
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
              <span className="muted">Show alerts from</span>
              <select
                value={maxAgeDays}
                onChange={(e) => setMaxAgeDays(Number(e.target.value))}
              >
                {AGE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
              <span className="muted">Sort by</span>
              <select
                value={sortOrder}
                onChange={(e) => setSortOrder(e.target.value)}
              >
                {SORT_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
            </label>
          </div>

          <details style={{ marginTop: "1rem" }}>
            <summary className="muted" style={{ cursor: "pointer" }}>
              Manage tracked categories ({trackedCategories.length} tracked)
            </summary>
            <div style={{ marginTop: "0.5rem" }}>
              {trackedCategories.length === 0 && (
                <p className="muted">No categories tracked yet.</p>
              )}
              <div style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                {trackedCategories.map((cat) => (
                  <div key={cat.id} style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <span>{catLabel(cat)}</span>
                    <button
                      className="button ghost"
                      style={{ fontSize: "0.75rem", padding: "0 0.4rem" }}
                      onClick={() => handleUntrackCategory(cat.id)}
                    >
                      x
                    </button>
                  </div>
                ))}
              </div>
              {untrackedCategories.length > 0 && (
                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginTop: "0.5rem" }}>
                  <select id="add-category-select" defaultValue="">
                    <option value="" disabled>Add a category...</option>
                    {untrackedCategories.map((cat) => (
                      <option key={cat.id} value={cat.id}>{catLabel(cat)}</option>
                    ))}
                  </select>
                  <button
                    className="button ghost"
                    style={{ fontSize: "0.85rem" }}
                    onClick={() => {
                      const el = document.getElementById("add-category-select") as HTMLSelectElement;
                      if (el?.value) {
                        handleTrackCategory(Number(el.value));
                        el.value = "";
                      }
                    }}
                  >
                    Track
                  </button>
                </div>
              )}
            </div>
          </details>
        </div>
      )}

      {trackedCategories.length === 0 && (
        <div className="callout" style={{ marginBottom: "1rem" }}>
          <strong>No categories tracked.</strong>
          <span> Add at least one Kindle category to start scanning.</span>
          {!scanOpen && (
            <button className="button ghost" style={{ marginLeft: "0.5rem", fontSize: "0.85rem" }} onClick={() => setScanOpen(true)}>
              Open settings
            </button>
          )}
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
          {!displayedWatchlist.length && <div className="empty">No tracked topics yet.</div>}
          <div className="list">
            {displayedWatchlist.map((topic) => (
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
          {watchlist.length > 8 && !showFullWatchlist && (
            <button
              className="button ghost"
              style={{ marginTop: "0.5rem", fontSize: "0.85rem" }}
              onClick={() => setShowFullWatchlist(true)}
            >
              View all {watchlist.length} topics
            </button>
          )}
          {showFullWatchlist && watchlist.length > 8 && (
            <button
              className="button ghost"
              style={{ marginTop: "0.5rem", fontSize: "0.85rem" }}
              onClick={() => setShowFullWatchlist(false)}
            >
              Show less
            </button>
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
            {alert.category_name ?? "Uncategorized"} · {relativeDate(alert.detected_date)}{" "}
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
