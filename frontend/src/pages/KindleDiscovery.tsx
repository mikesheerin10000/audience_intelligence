import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import type { BsrTimelinePoint, KindleAlert, KindleCategory, KindleCategoryHistory } from "../lib/types";
import LineChart from "../components/LineChart";
import JobConsole from "../components/JobConsole";

const CATEGORY_OPTIONS = [
  "Fantasy/Romance",
  "Contemporary Romance",
  "Historical Romance",
  "Historical Fiction",
  "Science Fiction",
  "Fantasy",
  "Thriller/Mystery",
  "Horror",
  "Literary Fiction",
  "Food/Cooking",
  "Home/Organization",
  "Gaming",
  "Drama",
  "Other",
];

export default function KindleDiscovery() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const initialStatus = searchParams.get("status") ?? "new";
  const [statusFilter, setStatusFilter] = useState(initialStatus);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [alerts, setAlerts] = useState<KindleAlert[]>([]);
  const [search, setSearch] = useState("");
  const [categories, setCategories] = useState<KindleCategory[]>([]);
  const [categorySelection, setCategorySelection] = useState<number[]>([]);
  const [categorySearch, setCategorySearch] = useState("");
  const [trackedSearch, setTrackedSearch] = useState("");
  const [groupFilter, setGroupFilter] = useState("All");
  const [selectedAvailable, setSelectedAvailable] = useState<number[]>([]);
  const [selectedTracked, setSelectedTracked] = useState<number[]>([]);
  const [categoryHistory, setCategoryHistory] = useState<KindleCategoryHistory[]>([]);
  const [jobId, setJobId] = useState<string | null>(null);
  const [newTitle, setNewTitle] = useState("");
  const [newCategory, setNewCategory] = useState(CATEGORY_OPTIONS[0]);
  const [otherDiscoveries, setOtherDiscoveries] = useState<any>(null);

  useEffect(() => {
    getJson<Record<string, number>>("/api/kindle/alerts/counts").then(setCounts).catch(() => null);
  }, [jobId]);

  useEffect(() => {
    getJson<{ items: KindleAlert[] }>(`/api/kindle/alerts?status=${statusFilter}`)
      .then((resp) => setAlerts(resp.items))
      .catch(() => setAlerts([]));
  }, [statusFilter, jobId]);

  useEffect(() => {
    getJson<{ items: KindleCategory[] }>("/api/kindle/categories").then((resp) => {
      setCategories(resp.items);
      setCategorySelection(resp.items.filter((c) => c.tracked).map((c) => c.id));
    });
    getJson<{ items: KindleCategoryHistory[] }>("/api/kindle/categories/history")
      .then((resp) => setCategoryHistory(resp.items))
      .catch(() => null);
  }, [jobId]);

  useEffect(() => {
    getJson("/api/daily-brief/inbox").then(setOtherDiscoveries).catch(() => null);
  }, [jobId]);

  const filteredAlerts = useMemo(() => {
    if (!search.trim()) return alerts;
    const term = search.trim().toLowerCase();
    return alerts.filter((alert) => {
      return (
        alert.title?.toLowerCase().includes(term) ||
        (alert.author ?? "").toLowerCase().includes(term) ||
        (alert.asin ?? "").toLowerCase().includes(term)
      );
    });
  }, [alerts, search]);

  const trackedIds = new Set(categories.filter((c) => c.tracked).map((c) => c.id));

  const needsWarmup = categoryHistory.filter((c) => Number(c.days_with_data ?? 0) < 30);

  const groupOptions = useMemo(() => {
    const groups = new Set<string>();
    categories.forEach((cat) => {
      const path = cat.category_path || cat.parent_path || "Other";
      const group = path.split(" > ")[0].split(" / ")[0].trim() || "Other";
      groups.add(group);
    });
    return ["All", ...Array.from(groups).sort()];
  }, [categories]);

  const availableCategories = useMemo(() => {
    const term = categorySearch.trim().toLowerCase();
    return categories.filter((cat) => {
      if (categorySelection.includes(cat.id)) return false;
      if (groupFilter !== "All") {
        const path = cat.category_path || cat.parent_path || "Other";
        const group = path.split(" > ")[0].split(" / ")[0].trim() || "Other";
        if (group !== groupFilter) return false;
      }
      if (!term) return true;
      const haystack = `${cat.category_name} ${cat.category_path ?? ""} ${cat.parent_path ?? ""}`.toLowerCase();
      return haystack.includes(term);
    });
  }, [categories, categorySelection, categorySearch, groupFilter]);

  const trackedCategories = useMemo(() => {
    const term = trackedSearch.trim().toLowerCase();
    return categories.filter((cat) => {
      if (!categorySelection.includes(cat.id)) return false;
      if (!term) return true;
      const haystack = `${cat.category_name} ${cat.category_path ?? ""} ${cat.parent_path ?? ""}`.toLowerCase();
      return haystack.includes(term);
    });
  }, [categories, categorySelection, trackedSearch]);

  const handleSaveCategories = async () => {
    const toTrack = categorySelection.filter((id) => !trackedIds.has(id));
    const toUntrack = Array.from(trackedIds).filter((id) => !categorySelection.includes(id));
    await postJson("/api/kindle/categories/set-tracked", { track_ids: toTrack, untrack_ids: toUntrack });
    const refreshed = await getJson<{ items: KindleCategory[] }>("/api/kindle/categories");
    setCategories(refreshed.items);
    setCategorySelection(refreshed.items.filter((c) => c.tracked).map((c) => c.id));
  };

  const addSelected = () => {
    if (!selectedAvailable.length) return;
    setCategorySelection((prev) => Array.from(new Set([...prev, ...selectedAvailable])));
    setSelectedAvailable([]);
  };

  const removeSelected = () => {
    if (!selectedTracked.length) return;
    setCategorySelection((prev) => prev.filter((id) => !selectedTracked.includes(id)));
    setSelectedTracked([]);
  };

  const addAllFiltered = () => {
    const ids = availableCategories.map((c) => c.id);
    setCategorySelection((prev) => Array.from(new Set([...prev, ...ids])));
  };

  const removeAllFiltered = () => {
    const ids = new Set(trackedCategories.map((c) => c.id));
    setCategorySelection((prev) => prev.filter((id) => !ids.has(id)));
  };

  const handleWarmup = async (ids: number[], topN: number) => {
    const resp = await postJson<{ job_id: string }>("/api/operations/kindle/warmup", {
      category_ids: ids,
      top_n: topN,
    });
    setJobId(resp.job_id);
  };

  const handleScan = async () => {
    const resp = await postJson<{ job_id: string }>("/api/operations/kindle/scan", {});
    setJobId(resp.job_id);
  };

  const handleCreateTopic = async () => {
    if (!newTitle.trim()) return;
    const resp = await postJson<{ topic_id: number }>("/api/topics", {
      title: newTitle.trim(),
      category: newCategory,
    });
    setNewTitle("");
    navigate(`/topics/${resp.topic_id}`);
  };

  const handleUpdateStatus = async (alertId: number, status: string) => {
    await postJson(`/api/kindle/alerts/${alertId}/status`, { status });
    setJobId(null);
  };

  const handleTrack = async (alertId: number, autoSetup: boolean) => {
    const resp = await postJson<{ topic_id: number; job_id?: string | null }>(
      `/api/kindle/alerts/${alertId}/track`,
      { auto_setup: autoSetup }
    );
    if (resp.job_id) {
      setJobId(resp.job_id);
    }
    navigate(`/topics/${resp.topic_id}`);
  };

  const handleAutoSetup = async (topicId: number) => {
    const resp = await postJson<{ job_id: string }>(`/api/topics/${topicId}/setup`);
    setJobId(resp.job_id);
  };

  const trackDiscovery = async (type: "google-trends" | "youtube", title: string) => {
    const resp = await postJson<{ topic_id: number }>(`/api/discoveries/${type}/track`, { title });
    navigate(`/topics/${resp.topic_id}`);
  };

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Kindle Discovery</p>
          <h1>Detect organic BSR spikes and promote winners</h1>
          <p className="subtitle">Triaging spikes is the fastest way to expand your watchlist.</p>
        </div>
        <button className="button" onClick={handleScan}>
          Scan Kindle categories
        </button>
      </header>

      {jobId && <JobConsole jobId={jobId} />}

      <div className="grid grid-4">
        <div className="card">
          <h3>New Alerts</h3>
          <p className="metric">{counts.new ?? 0}</p>
        </div>
        <div className="card">
          <h3>Later</h3>
          <p className="metric">{counts.investigating ?? 0}</p>
        </div>
        <div className="card">
          <h3>Tracked</h3>
          <p className="metric">{counts.promoted ?? 0}</p>
        </div>
        <div className="card">
          <h3>Dismissed</h3>
          <p className="metric">{counts.dismissed ?? 0}</p>
        </div>
      </div>

      <div className="grid grid-2">
        <div className="card">
          <h3>Track a book/IP manually</h3>
          <p className="muted">Use this when a title didn’t come from a Kindle spike alert.</p>
          <div className="form-grid">
            <input
              placeholder="Title (book or IP)"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
            />
            <select value={newCategory} onChange={(e) => setNewCategory(e.target.value)}>
              {CATEGORY_OPTIONS.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
            <button className="button" onClick={handleCreateTopic}>
              Create Topic
            </button>
          </div>
        </div>
        <div className="card accent">
          <h3>How this works</h3>
          <p className="muted">
            Keepa Kindle Scan → kindle_ranking → spike detector → kindle_bsr_alert → Track → Topic Detail → Daily Brief
          </p>
        </div>
      </div>

      <div className="card">
        <h3>Choose Kindle categories</h3>
        <p className="muted">Pick the specific Kindle bestseller categories you want to track.</p>
        <div className="category-transfer">
          <div className="transfer-panel">
            <div className="transfer-header">
              <strong>Available</strong>
              <span className="muted">{availableCategories.length} items</span>
            </div>
            <input
              placeholder="Search available"
              value={categorySearch}
              onChange={(e) => setCategorySearch(e.target.value)}
            />
            <label className="transfer-filter">
              Group
              <select value={groupFilter} onChange={(e) => setGroupFilter(e.target.value)}>
                {groupOptions.map((group) => (
                  <option key={group} value={group}>
                    {group}
                  </option>
                ))}
              </select>
            </label>
            <div className="transfer-list">
              {availableCategories.map((cat) => (
                <label key={cat.id} className="category-item">
                  <input
                    type="checkbox"
                    checked={selectedAvailable.includes(cat.id)}
                    onChange={() =>
                      setSelectedAvailable((prev) =>
                        prev.includes(cat.id) ? prev.filter((id) => id !== cat.id) : [...prev, cat.id]
                      )
                    }
                  />
                  <span>
                    {cat.category_path ?? `${cat.parent_path ?? "Other"} · ${cat.category_name}`}
                  </span>
                  <span className="muted">{cat.amazon_node_id}</span>
                </label>
              ))}
              {!availableCategories.length && <p className="muted">No matches.</p>}
            </div>
            <div className="button-row">
              <button className="button ghost" onClick={addAllFiltered}>
                Add all filtered
              </button>
            </div>
          </div>

          <div className="transfer-actions">
            <button className="button" onClick={addSelected} disabled={!selectedAvailable.length}>
              Add →
            </button>
            <button className="button ghost" onClick={removeSelected} disabled={!selectedTracked.length}>
              ← Remove
            </button>
          </div>

          <div className="transfer-panel">
            <div className="transfer-header">
              <strong>Tracked</strong>
              <span className="muted">{trackedCategories.length} items</span>
            </div>
            <input
              placeholder="Search tracked"
              value={trackedSearch}
              onChange={(e) => setTrackedSearch(e.target.value)}
            />
            <div className="transfer-list">
              {trackedCategories.map((cat) => (
                <label key={cat.id} className="category-item">
                  <input
                    type="checkbox"
                    checked={selectedTracked.includes(cat.id)}
                    onChange={() =>
                      setSelectedTracked((prev) =>
                        prev.includes(cat.id) ? prev.filter((id) => id !== cat.id) : [...prev, cat.id]
                      )
                    }
                  />
                  <span>
                    {cat.category_path ?? `${cat.parent_path ?? "Other"} · ${cat.category_name}`}
                  </span>
                  <span className="muted">{cat.amazon_node_id}</span>
                </label>
              ))}
              {!trackedCategories.length && <p className="muted">No tracked categories.</p>}
            </div>
            <div className="button-row">
              <button className="button ghost" onClick={removeAllFiltered}>
                Remove all filtered
              </button>
            </div>
          </div>
        </div>

        <div className="button-row">
          <button className="button" onClick={handleSaveCategories}>
            Save categories
          </button>
        </div>
      </div>

      <div className="card">
        <h3>Warm up Kindle history</h3>
        <p className="muted">Backfill 30+ days of history for tracked categories that need it.</p>
        {needsWarmup.length ? (
          <WarmupPanel categories={needsWarmup} onRun={handleWarmup} />
        ) : (
          <p className="muted">All tracked categories already have 30+ days of history.</p>
        )}
      </div>

      <div className="card">
        <div className="row-between">
          <div>
            <h3>Inbox</h3>
            <p className="muted">Keep Kindle as the entry point: Track → Topic Detail.</p>
          </div>
          <div>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="new">New</option>
              <option value="investigating">Later</option>
              <option value="promoted">Tracked</option>
              <option value="dismissed">Dismissed</option>
            </select>
          </div>
        </div>
        <input
          placeholder="Filter by title/author/ASIN"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />

        {filteredAlerts.length ? (
          <div className="alert-list">
            {filteredAlerts.map((alert) => (
              <AlertCard
                key={alert.id}
                alert={alert}
                onDismiss={() => handleUpdateStatus(alert.id, "dismissed")}
                onLater={() => handleUpdateStatus(alert.id, "investigating")}
                onTrack={() => handleTrack(alert.id, false)}
                onTrackSetup={() => handleTrack(alert.id, true)}
                onOpen={() => alert.topic_id && navigate(`/topics/${alert.topic_id}`)}
                onAutoSetup={() => alert.topic_id && handleAutoSetup(alert.topic_id)}
              />
            ))}
          </div>
        ) : (
          <p className="muted">No alerts in this queue.</p>
        )}
      </div>

      <div className="card">
        <h3>Other discoveries (optional)</h3>
        {otherDiscoveries?.google_trends?.length ? (
          <div className="list-block">
            <strong>Google Trends</strong>
            {otherDiscoveries.google_trends.map((item: any, idx: number) => (
              <div key={`gt-${idx}`} className="row-between">
                <span>
                  {item.growth_label ? `${item.growth_label} ` : ""}
                  {item.topic_title} ({item.query_category})
                </span>
                <button className="button ghost" onClick={() => trackDiscovery("google-trends", item.topic_title)}>
                  Track
                </button>
              </div>
            ))}
          </div>
        ) : null}

        {otherDiscoveries?.youtube?.length ? (
          <div className="list-block">
            <strong>YouTube</strong>
            {otherDiscoveries.youtube.map((item: any, idx: number) => (
              <div key={`yt-${idx}`} className="row-between">
                <span>
                  {item.topic_title} ({item.query_category})
                </span>
                <button className="button ghost" onClick={() => trackDiscovery("youtube", item.topic_title)}>
                  Track
                </button>
              </div>
            ))}
          </div>
        ) : null}

        {!otherDiscoveries?.google_trends?.length && !otherDiscoveries?.youtube?.length && (
          <p className="muted">No unresolved discoveries. Run the pipeline to detect new trends.</p>
        )}
      </div>
    </section>
  );
}

function WarmupPanel({
  categories,
  onRun,
}: {
  categories: KindleCategoryHistory[];
  onRun: (ids: number[], topN: number) => void;
}) {
  const [selected, setSelected] = useState<number[]>(categories.map((c) => c.id));
  const [topN, setTopN] = useState(50);

  return (
    <div className="warmup">
      <select
        multiple
        value={selected.map(String)}
        onChange={(e) => {
          const values = Array.from(e.target.selectedOptions).map((opt) => Number(opt.value));
          setSelected(values);
        }}
      >
        {categories.map((cat) => (
          <option key={cat.id} value={cat.id}>
            {cat.category_name} ({cat.amazon_node_id})
          </option>
        ))}
      </select>
      <div className="warmup-actions">
        <label>
          Top N
          <input type="number" min={10} max={200} value={topN} onChange={(e) => setTopN(Number(e.target.value))} />
        </label>
        <button className="button" disabled={!selected.length} onClick={() => onRun(selected, topN)}>
          Warm up selected
        </button>
      </div>
    </div>
  );
}

function AlertCard({
  alert,
  onDismiss,
  onLater,
  onTrack,
  onTrackSetup,
  onOpen,
  onAutoSetup,
}: {
  alert: KindleAlert;
  onDismiss: () => void;
  onLater: () => void;
  onTrack: () => void;
  onTrackSetup: () => void;
  onOpen: () => void;
  onAutoSetup: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [timeline, setTimeline] = useState<BsrTimelinePoint[]>([]);

  useEffect(() => {
    if (!expanded || !alert.book_id || !alert.category_id) return;
    getJson<{ items: BsrTimelinePoint[] }>(
      `/api/kindle/bsr-timeline?book_id=${alert.book_id}&category_id=${alert.category_id}`
    ).then((resp) => setTimeline(resp.items));
  }, [expanded, alert.book_id, alert.category_id]);

  const title = alert.author ? `${alert.title} — ${alert.author}` : alert.title;
  const labels = timeline.map((row) => row.snapshot_date);
  const bsrSeries = timeline.map((row) => row.bsr);
  const priceSeries = timeline.map((row) => (row.price === null ? null : Number(row.price)));

  return (
    <div className="alert-card-block">
      <div className="row-between">
        <div>
          <h4>{title}</h4>
          <p className="muted">
            {alert.category_name ?? ""} · {alert.spike_type ?? ""} · detected {alert.detected_date}
          </p>
        </div>
        <div className="metrics-inline">
          <div>
            <span>BSR now</span>
            <strong>{alert.bsr_current ? `#${Math.round(alert.bsr_current).toLocaleString()}` : "—"}</strong>
          </div>
          <div>
            <span>30d avg</span>
            <strong>{alert.bsr_30d_avg ? `#${Math.round(alert.bsr_30d_avg).toLocaleString()}` : "—"}</strong>
          </div>
        </div>
      </div>

      <div className="button-row">
        <button className="button ghost" onClick={onDismiss}>
          Dismiss
        </button>
        <button className="button ghost" onClick={onLater}>
          Later
        </button>
        {alert.topic_id ? (
          <>
            <button className="button" onClick={onOpen}>
              Open Topic
            </button>
            <button className="button ghost" onClick={onAutoSetup}>
              Auto-Setup
            </button>
          </>
        ) : (
          <>
            <button className="button" onClick={onTrack}>
              Track
            </button>
            <button className="button ghost" onClick={onTrackSetup}>
              Track + Auto-Setup
            </button>
          </>
        )}
        <button className="button ghost" onClick={() => setExpanded((v) => !v)}>
          {expanded ? "Hide" : "Details"}
        </button>
      </div>

      {expanded && (
        <div className="details-block">
          {timeline.length ? (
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
                  series={[{ label: "Price", data: priceSeries, borderColor: "#2ecc71" }]}
                  height={220}
                />
              </div>
            </div>
          ) : (
            <p className="muted">No BSR timeline data for this book.</p>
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
