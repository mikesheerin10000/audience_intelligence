import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import { relativeDate } from "../lib/dates";
import type { KindleAlert, KindleCategory, Topic } from "../lib/types";
import AlertCard from "../components/AlertCard";
import ChartBoundary from "../components/ChartBoundary";
import JobConsole from "../components/JobConsole";
import LineChart from "../components/LineChart";

const TABS = [
  { id: "new", label: "New" },
  { id: "investigating", label: "Investigating" },
  { id: "dismissed", label: "Dismissed" },
  { id: "watchlist", label: "Watchlist" },
] as const;

type TabId = (typeof TABS)[number]["id"];
const ALERT_TABS = new Set<TabId>(["new", "investigating", "dismissed"]);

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

export default function DailyBrief() {
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState<TabId>("new");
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
  const [categoryFilter, setCategoryFilter] = useState("");
  const [page, setPage] = useState(1);
  const PAGE_SIZE = 20;

  const [allCategories, setAllCategories] = useState<KindleCategory[]>([]);
  const [catRefreshKey, setCatRefreshKey] = useState(0);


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
    if (!ALERT_TABS.has(activeTab)) return;
    setError(null);
    getJson<{ items: KindleAlert[] }>(
      `/api/kindle/alerts?status=${activeTab}&sort=${sortOrder}${ageParam}&_=${refreshKey}`
    )
      .then((resp) => setAlerts(resp.items))
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load Kindle alerts"));
  }, [activeTab, refreshKey, sortOrder, ageParam]);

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

  useEffect(() => setPage(1), [activeTab, sortOrder, maxAgeDays, categoryFilter, refreshKey]);

  const alertCategories = useMemo(() => {
    const names = new Set(alerts.map((a) => a.category_name).filter((n): n is string => !!n));
    return Array.from(names).sort();
  }, [alerts]);

  const filteredAlerts = useMemo(
    () => (categoryFilter ? alerts.filter((a) => a.category_name === categoryFilter) : alerts),
    [alerts, categoryFilter],
  );

  const totalPages = Math.max(1, Math.ceil(filteredAlerts.length / PAGE_SIZE));
  const paginatedAlerts = filteredAlerts.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  const lastScanDate = counts["_last_scan_date"] as string | null | undefined;
  const isAlertTab = ALERT_TABS.has(activeTab);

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
        {TABS.map((tab) => (
          <button
            key={tab.id}
            className={`tab${activeTab === tab.id ? " is-active" : ""}`}
            onClick={() => setActiveTab(tab.id)}
          >
            {tab.label}
            {tab.id !== "watchlist" && (
              <span className="chip muted">{counts[tab.id] ?? 0}</span>
            )}
            {tab.id === "watchlist" && (
              <span className="chip muted">{watchlist.length}</span>
            )}
          </button>
        ))}
      </div>

      {isAlertTab && (
        <div className="card">
          <div className="row-between">
            <h3>Kindle signals</h3>
            <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <select
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                style={{ fontSize: "0.85rem" }}
              >
                <option value="">All categories</option>
                {alertCategories.map((name) => (
                  <option key={name} value={name}>{name}</option>
                ))}
              </select>
              <button className="button ghost" onClick={() => setRefreshKey((k) => k + 1)}>
                Refresh
              </button>
            </div>
          </div>

          {!filteredAlerts.length && <div className="empty">No {activeTab} Kindle signals.</div>}

          {filteredAlerts.length > 0 && (
            <p className="muted" style={{ fontSize: "0.85rem", margin: "0.25rem 0 0.5rem" }}>
              Showing {(page - 1) * PAGE_SIZE + 1}--{Math.min(page * PAGE_SIZE, filteredAlerts.length)} of {filteredAlerts.length} alerts
              {categoryFilter ? ` in ${categoryFilter}` : ""}
            </p>
          )}

          <div className="alert-list">
            {paginatedAlerts.map((alert) => (
              <AlertCard
                key={alert.id}
                alert={alert}
                actions={
                  <>
                    {alert.topic_id ? (
                      <button className="button" onClick={() => navigate(`/topics/${alert.topic_id}`)}>
                        Open topic
                      </button>
                    ) : (
                      <button className="button" onClick={() => handleTrack(alert.id)}>
                        Track
                      </button>
                    )}
                    {activeTab === "new" && (
                      <button className="button ghost" onClick={() => handleStatus(alert.id, "investigating")}>
                        Investigate
                      </button>
                    )}
                    {activeTab === "dismissed" ? (
                      <button className="button ghost" onClick={() => handleStatus(alert.id, "new")}>
                        Restore
                      </button>
                    ) : (
                      <button className="button ghost" onClick={() => handleStatus(alert.id, "dismissed")}>
                        Dismiss
                      </button>
                    )}
                  </>
                }
              />
            ))}
          </div>

          {totalPages > 1 && (
            <div style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "1rem", marginTop: "1rem" }}>
              <button className="button ghost" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                Prev
              </button>
              <span className="muted">Page {page} of {totalPages}</span>
              <button className="button ghost" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>
                Next
              </button>
            </div>
          )}
        </div>
      )}

      {activeTab === "watchlist" && (
        <div className="card">
          <div className="row-between">
            <h3>Watchlist</h3>
            <button className="button ghost" onClick={() => setRefreshKey((k) => k + 1)}>
              Refresh
            </button>
          </div>
          <p className="muted">Topics you are tracking across sources.</p>
          {!watchlist.length && <div className="empty">No tracked topics yet.</div>}
          <div className="list">
            {watchlist.map((topic) => (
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
        </div>
      )}
    </section>
  );
}

