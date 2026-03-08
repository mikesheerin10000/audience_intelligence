import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import { relativeDate } from "../lib/dates";
import type { KindleCategory, Topic, UnifiedAlert } from "../lib/types";
import UnifiedAlertCard from "../components/UnifiedAlertCard";
import BookSearchBar from "../components/BookSearchBar";
import JobConsole from "../components/JobConsole";

const TABS = [
  { id: "new", label: "New" },
  { id: "investigating", label: "Reviewing" },
  { id: "dismissed", label: "Dismissed" },
  { id: "watchlist", label: "Tracked" },
  { id: "archived", label: "Archived" },
] as const;

type TabId = (typeof TABS)[number]["id"];
const ALERT_TABS = new Set<TabId>(["new", "investigating", "dismissed"]);

const SOURCE_OPTIONS = [
  { value: "", label: "All sources" },
  { value: "kindle", label: "Kindle BSR" },
  { value: "tiktok_group", label: "TikTok Group" },
  { value: "tiktok_book", label: "TikTok Book" },
  { value: "instagram_group", label: "Instagram" },
] as const;

const SUBJECT_OPTIONS = [
  { value: "", label: "All types" },
  { value: "book", label: "Books" },
  { value: "hashtag_group", label: "Hashtag Groups" },
  { value: "concept", label: "Concepts" },
] as const;

const AGE_OPTIONS = [
  { value: 7, label: "Last 7 days" },
  { value: 30, label: "Last 30 days" },
  { value: 90, label: "Last 90 days" },
  { value: 0, label: "All time" },
] as const;

const SORT_OPTIONS = [
  { value: "newest", label: "Newest first" },
  { value: "biggest", label: "Biggest spike" },
] as const;

function catLabel(cat: KindleCategory): string {
  const path = cat.category_path?.replace(/^Kindle Store\s*>\s*/, "");
  if (path && path !== cat.category_name) return path;
  return cat.category_name;
}

export default function DailyBrief() {
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState<TabId>("new");
  const [alerts, setAlerts] = useState<UnifiedAlert[]>([]);
  const [counts, setCounts] = useState<Record<string, number | string>>({});
  const [watchlist, setWatchlist] = useState<Topic[]>([]);
  const [archived, setArchived] = useState<Topic[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  // Kindle scan settings
  const [scanOpen, setScanOpen] = useState(false);
  const [topN, setTopN] = useState(50);
  const [selectedCategoryId, setSelectedCategoryId] = useState<number | null>(null);
  const [isScanning, setIsScanning] = useState(false);
  const [allCategories, setAllCategories] = useState<KindleCategory[]>([]);
  const [catRefreshKey, setCatRefreshKey] = useState(0);

  // Alert filters
  const [sourceFilter, setSourceFilter] = useState("");
  const [subjectFilter, setSubjectFilter] = useState("");
  const [maxAgeDays, setMaxAgeDays] = useState(30);
  const [sortOrder, setSortOrder] = useState("newest");
  const [page, setPage] = useState(1);
  const PAGE_SIZE = 20;

  const trackedCategories = useMemo(() => allCategories.filter((c) => c.tracked), [allCategories]);
  const untrackedCategories = useMemo(() => allCategories.filter((c) => !c.tracked), [allCategories]);

  useEffect(() => {
    getJson<{ items: KindleCategory[] }>("/api/kindle/categories")
      .then((resp) => setAllCategories(resp.items))
      .catch(() => null);
  }, [catRefreshKey]);

  const ageParam = maxAgeDays > 0 ? `&max_age_days=${maxAgeDays}` : "";
  const sourceParam = sourceFilter ? `&source=${sourceFilter}` : "";
  const subjectParam = subjectFilter ? `&subject_type=${subjectFilter}` : "";

  useEffect(() => {
    getJson<Record<string, number | string>>(`/api/alerts/counts?_=${refreshKey}${ageParam}${sourceParam}`)
      .then((resp) => setCounts(resp))
      .catch(() => null);
  }, [refreshKey, ageParam, sourceParam]);

  const [alertTotal, setAlertTotal] = useState(0);

  useEffect(() => {
    if (!ALERT_TABS.has(activeTab)) return;
    setError(null);
    const offsetParam = `&offset=${(page - 1) * PAGE_SIZE}&limit=${PAGE_SIZE}`;
    getJson<{ items: UnifiedAlert[]; total: number }>(
      `/api/alerts?status=${activeTab}&sort=${sortOrder}${ageParam}${sourceParam}${subjectParam}${offsetParam}&_=${refreshKey}`
    )
      .then((resp) => {
        setAlerts(resp.items);
        setAlertTotal(resp.total);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load alerts"));
  }, [activeTab, refreshKey, sortOrder, ageParam, sourceParam, subjectParam, page]);

  useEffect(() => {
    getJson<{ items: Topic[] }>("/api/watchlist/topics?kindle_only=false")
      .then((resp) => setWatchlist(resp.items))
      .catch(() => setWatchlist([]));
  }, [refreshKey]);

  useEffect(() => {
    getJson<{ items: Topic[] }>("/api/watchlist/archived")
      .then((resp) => setArchived(resp.items))
      .catch(() => setArchived([]));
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

  const handlePromote = async (alertId: number) => {
    const resp = await postJson<{ topic_id: number; job_id: string | null }>(
      `/api/alerts/${alertId}/promote`,
      { auto_setup: true },
    );
    const params = resp.job_id ? `?job_id=${resp.job_id}` : "";
    navigate(`/topics/${resp.topic_id}${params}`);
  };

  const handleStatus = async (alertId: number, nextStatus: string) => {
    try {
      await postJson(`/api/alerts/${alertId}/status`, { status: nextStatus });
    } catch (err) {
      if (!(err instanceof Error && err.message.includes("404"))) throw err;
    }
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

  useEffect(() => setPage(1), [activeTab, sortOrder, maxAgeDays, sourceFilter, subjectFilter, refreshKey]);

  const totalPages = Math.max(1, Math.ceil(alertTotal / PAGE_SIZE));
  const paginatedAlerts = alerts;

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

      <BookSearchBar onNavigate={(topicId) => navigate(`/topics/${topicId}`)} />

      <div className="tabs">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            className={`tab${activeTab === tab.id ? " is-active" : ""}`}
            onClick={() => setActiveTab(tab.id)}
          >
            {tab.label}
            {tab.id !== "watchlist" && tab.id !== "archived" && (
              <span className="chip muted">{counts[tab.id] ?? 0}</span>
            )}
            {tab.id === "watchlist" && (
              <span className="chip muted">{watchlist.length}</span>
            )}
            {tab.id === "archived" && (
              <span className="chip muted">{archived.length}</span>
            )}
          </button>
        ))}
      </div>

      {isAlertTab && (
        <div className="card">
          <div className="row-between">
            <h3>Signals</h3>
            <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
              <select
                value={sourceFilter}
                onChange={(e) => setSourceFilter(e.target.value)}
                style={{ fontSize: "0.85rem" }}
              >
                {SOURCE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
              <select
                value={subjectFilter}
                onChange={(e) => setSubjectFilter(e.target.value)}
                style={{ fontSize: "0.85rem" }}
              >
                {SUBJECT_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
              <select
                value={maxAgeDays}
                onChange={(e) => setMaxAgeDays(Number(e.target.value))}
                style={{ fontSize: "0.85rem" }}
              >
                {AGE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
              <select
                value={sortOrder}
                onChange={(e) => setSortOrder(e.target.value)}
                style={{ fontSize: "0.85rem" }}
              >
                {SORT_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
              <button className="button ghost" onClick={() => setRefreshKey((k) => k + 1)}>
                Refresh
              </button>
            </div>
          </div>

          {!alerts.length && <div className="empty">No {activeTab} alerts.</div>}

          {alertTotal > 0 && (
            <p className="muted" style={{ fontSize: "0.85rem", margin: "0.25rem 0 0.5rem" }}>
              Showing {(page - 1) * PAGE_SIZE + 1}--{Math.min(page * PAGE_SIZE, alertTotal)} of {alertTotal} alerts
            </p>
          )}

          <div className="alert-list">
            {paginatedAlerts.map((alert) => (
              <UnifiedAlertCard
                key={alert.id}
                alert={alert}
                actions={
                  <>
                    {alert.topic_id ? (
                      <button className="button" onClick={() => navigate(`/topics/${alert.topic_id}`)}>
                        Open topic
                      </button>
                    ) : (
                      <button className="button" onClick={() => handlePromote(alert.id)}>
                        Track
                      </button>
                    )}
                    {activeTab === "new" && (
                      <button className="button ghost" onClick={() => handleStatus(alert.id, "investigating")}>
                        Review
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
            <h3>Tracked IPs</h3>
            <button className="button ghost" onClick={() => setRefreshKey((k) => k + 1)}>
              Refresh
            </button>
          </div>
          <p className="muted">IPs you are tracking across sources.</p>
          {!watchlist.length && <div className="empty">No tracked IPs yet. Track an alert to start monitoring it.</div>}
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

      {activeTab === "archived" && (
        <div className="card">
          <div className="row-between">
            <h3>Archived IPs</h3>
            <button className="button ghost" onClick={() => setRefreshKey((k) => k + 1)}>
              Refresh
            </button>
          </div>
          <p className="muted">Previously tracked IPs. Re-watch to start monitoring again.</p>
          {!archived.length && <div className="empty">No archived IPs.</div>}
          <div className="list">
            {archived.map((topic) => (
              <div key={topic.id} className="list-item" style={{ cursor: "default" }}>
                <div>
                  <div className="list-title">{topic.display_name}</div>
                  <div className="list-subtitle">{topic.category ?? "Uncategorized"}</div>
                </div>
                <div className="button-row">
                  <button
                    className="button ghost"
                    onClick={() => navigate(`/topics/${topic.id}`)}
                  >
                    View
                  </button>
                  <button
                    className="button"
                    onClick={async () => {
                      await postJson(`/api/topics/${topic.id}/watchlist`, { active: true });
                      setRefreshKey((k) => k + 1);
                    }}
                  >
                    Re-watch
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
