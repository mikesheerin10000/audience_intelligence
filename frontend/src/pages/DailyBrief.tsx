import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import { relativeDate } from "../lib/dates";
import type { Topic, UnifiedAlert } from "../lib/types";
import UnifiedAlertCard from "../components/UnifiedAlertCard";
import BookSearchBar from "../components/BookSearchBar";
import JobConsole from "../components/JobConsole";

const TABS = [
  { id: "new", label: "New" },
  { id: "investigating", label: "Investigating" },
  { id: "promoted", label: "Promoted" },
  { id: "dismissed", label: "Dismissed" },
  { id: "watchlist", label: "Watchlist" },
] as const;

type TabId = (typeof TABS)[number]["id"];
const ALERT_TABS = new Set<TabId>(["new", "investigating", "promoted", "dismissed"]);

const SOURCE_OPTIONS = [
  { value: "", label: "All sources" },
  { value: "kindle", label: "Kindle BSR" },
  { value: "tiktok_group", label: "TikTok Group" },
  { value: "tiktok_book", label: "TikTok Book" },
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

export default function DailyBrief() {
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState<TabId>("new");
  const [alerts, setAlerts] = useState<UnifiedAlert[]>([]);
  const [counts, setCounts] = useState<Record<string, number | string>>({});
  const [watchlist, setWatchlist] = useState<Topic[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const [sourceFilter, setSourceFilter] = useState("");
  const [subjectFilter, setSubjectFilter] = useState("");
  const [maxAgeDays, setMaxAgeDays] = useState(30);
  const [sortOrder, setSortOrder] = useState("newest");
  const [page, setPage] = useState(1);
  const PAGE_SIZE = 20;

  const ageParam = maxAgeDays > 0 ? `&max_age_days=${maxAgeDays}` : "";
  const sourceParam = sourceFilter ? `&source=${sourceFilter}` : "";
  const subjectParam = subjectFilter ? `&subject_type=${subjectFilter}` : "";

  useEffect(() => {
    getJson<Record<string, number | string>>(`/api/alerts/counts?_=${refreshKey}${ageParam}${sourceParam}`)
      .then((resp) => setCounts(resp))
      .catch(() => null);
  }, [refreshKey, ageParam, sourceParam]);

  useEffect(() => {
    if (!ALERT_TABS.has(activeTab)) return;
    setError(null);
    getJson<{ items: UnifiedAlert[] }>(
      `/api/alerts?status=${activeTab}&sort=${sortOrder}${ageParam}${sourceParam}${subjectParam}&_=${refreshKey}`
    )
      .then((resp) => setAlerts(resp.items))
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load alerts"));
  }, [activeTab, refreshKey, sortOrder, ageParam, sourceParam, subjectParam]);

  useEffect(() => {
    getJson<{ items: Topic[] }>("/api/watchlist/topics?kindle_only=false")
      .then((resp) => setWatchlist(resp.items))
      .catch(() => setWatchlist([]));
  }, [refreshKey]);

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
    await postJson(`/api/alerts/${alertId}/status`, { status: nextStatus });
    setRefreshKey((k) => k + 1);
  };

  useEffect(() => setPage(1), [activeTab, sortOrder, maxAgeDays, sourceFilter, subjectFilter, refreshKey]);

  const totalPages = Math.max(1, Math.ceil(alerts.length / PAGE_SIZE));
  const paginatedAlerts = alerts.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  const lastScanDate = counts["_last_scan_date"] as string | null | undefined;
  const isAlertTab = ALERT_TABS.has(activeTab);

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Alerts</p>
          <h1>Discovery alerts</h1>
          <p className="subtitle">
            Spikes detected across Kindle BSR, TikTok, and other sources. Promote winners to topics.
          </p>
        </div>
        <div className="button-row">
          {lastScanDate && (
            <span className="chip muted">Last alert: {relativeDate(lastScanDate)}</span>
          )}
          <button className="button ghost" onClick={() => setRefreshKey((k) => k + 1)}>
            Refresh
          </button>
        </div>
      </header>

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
            </div>
          </div>

          {!alerts.length && <div className="empty">No {activeTab} alerts.</div>}

          {alerts.length > 0 && (
            <p className="muted" style={{ fontSize: "0.85rem", margin: "0.25rem 0 0.5rem" }}>
              Showing {(page - 1) * PAGE_SIZE + 1}--{Math.min(page * PAGE_SIZE, alerts.length)} of {alerts.length} alerts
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
                        Promote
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
