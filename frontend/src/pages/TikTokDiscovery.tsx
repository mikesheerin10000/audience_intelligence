import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { getJson, postJson, putJson, deleteJson } from "../lib/api";
import type { TikTokAlert, TikTokHashtagGroup, TikTokGroupStats } from "../lib/types";
import TikTokAlertCard from "../components/TikTokAlertCard";
import JobConsole from "../components/JobConsole";

export default function TikTokDiscovery() {
  const navigate = useNavigate();
  const [statusFilter, setStatusFilter] = useState("new");
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [alerts, setAlerts] = useState<TikTokAlert[]>([]);
  const [groups, setGroups] = useState<TikTokHashtagGroup[]>([]);
  const [groupStats, setGroupStats] = useState<TikTokGroupStats[]>([]);
  const [jobId, setJobId] = useState<string | null>(null);

  // Group creation form
  const [newGroupName, setNewGroupName] = useState("");
  const [newGroupHashtags, setNewGroupHashtags] = useState("");

  // Editing
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editName, setEditName] = useState("");
  const [editHashtags, setEditHashtags] = useState("");

  const refreshKey = jobId;

  useEffect(() => {
    getJson<Record<string, number>>("/api/tiktok/alerts/counts").then(setCounts).catch(() => null);
  }, [refreshKey]);

  useEffect(() => {
    getJson<{ items: TikTokAlert[] }>(`/api/tiktok/alerts?status=${statusFilter}`)
      .then((resp) => setAlerts(resp.items))
      .catch(() => setAlerts([]));
  }, [statusFilter, refreshKey]);

  useEffect(() => {
    getJson<{ items: TikTokHashtagGroup[] }>("/api/tiktok/groups")
      .then((resp) => setGroups(resp.items))
      .catch(() => null);
    getJson<{ items: TikTokGroupStats[] }>("/api/tiktok/groups/stats")
      .then((resp) => setGroupStats(resp.items))
      .catch(() => null);
  }, [refreshKey]);

  const needsWarmup = useMemo(
    () => groupStats.filter((g) => g.tracked && (g.days_with_data ?? 0) < 14),
    [groupStats]
  );

  const handleScan = async () => {
    const resp = await postJson<{ job_id: string }>("/api/operations/tiktok/scan", {});
    setJobId(resp.job_id);
  };

  const handleCreateGroup = async () => {
    if (!newGroupName.trim() || !newGroupHashtags.trim()) return;
    const hashtags = newGroupHashtags.split(",").map((h) => h.trim()).filter(Boolean);
    await postJson("/api/tiktok/groups", { name: newGroupName.trim(), hashtags });
    setNewGroupName("");
    setNewGroupHashtags("");
    const refreshed = await getJson<{ items: TikTokHashtagGroup[] }>("/api/tiktok/groups");
    setGroups(refreshed.items);
  };

  const handleDeleteGroup = async (groupId: number) => {
    await deleteJson(`/api/tiktok/groups/${groupId}`);
    setGroups((prev) => prev.filter((g) => g.id !== groupId));
  };

  const handleToggleTracked = async (groupId: number, tracked: boolean) => {
    await putJson(`/api/tiktok/groups/${groupId}`, { tracked });
    setGroups((prev) => prev.map((g) => (g.id === groupId ? { ...g, tracked } : g)));
  };

  const startEdit = (g: TikTokHashtagGroup) => {
    setEditingId(g.id);
    setEditName(g.name);
    setEditHashtags((g.hashtags || []).join(", "));
  };

  const handleSaveEdit = async () => {
    if (editingId == null) return;
    const hashtags = editHashtags.split(",").map((h) => h.trim()).filter(Boolean);
    await putJson(`/api/tiktok/groups/${editingId}`, { name: editName.trim(), hashtags });
    setEditingId(null);
    const refreshed = await getJson<{ items: TikTokHashtagGroup[] }>("/api/tiktok/groups");
    setGroups(refreshed.items);
  };

  const handleWarmup = async (groupId: number) => {
    const resp = await postJson<{ job_id: string }>("/api/operations/tiktok/warmup", {
      group_id: groupId,
    });
    setJobId(resp.job_id);
  };

  const handleUpdateStatus = async (alertId: number, status: string) => {
    await postJson(`/api/tiktok/alerts/${alertId}/status`, { status });
    setAlerts((prev) => prev.filter((a) => a.id !== alertId));
    const newCounts = await getJson<Record<string, number>>("/api/tiktok/alerts/counts");
    setCounts(newCounts);
  };

  const handleTrack = async (alertId: number, autoSetup: boolean) => {
    const resp = await postJson<{ topic_id: number; job_id?: string | null }>(
      `/api/tiktok/alerts/${alertId}/track`,
      { auto_setup: autoSetup }
    );
    if (resp.job_id) setJobId(resp.job_id);
    navigate(`/topics/${resp.topic_id}`);
  };

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">TikTok Discovery</p>
          <h1>Detect hashtag engagement spikes and promote winners</h1>
          <p className="subtitle">Monitor hashtag groups for sudden spikes in post volume and engagement.</p>
        </div>
        <button className="button" onClick={handleScan}>
          Scan TikTok
        </button>
      </header>

      {jobId && <JobConsole jobId={jobId} />}

      {/* Status counts */}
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

      {/* Group management */}
      <div className="card">
        <h3>Hashtag Groups</h3>
        <p className="muted">Define groups of related hashtags to monitor (e.g., "BookTok" = booktok, booktokrecommendations, romancebooktok).</p>

        <div className="form-grid" style={{ marginBottom: "1rem" }}>
          <input
            placeholder="Group name (e.g., BookTok)"
            value={newGroupName}
            onChange={(e) => setNewGroupName(e.target.value)}
          />
          <input
            placeholder="Hashtags (comma-separated, e.g., booktok, booktokrecommendations)"
            value={newGroupHashtags}
            onChange={(e) => setNewGroupHashtags(e.target.value)}
            style={{ flex: 2 }}
          />
          <button className="button" onClick={handleCreateGroup}>
            Add Group
          </button>
        </div>

        {groups.length > 0 ? (
          <div className="list-block">
            {groups.map((g) => (
              <div key={g.id} className="row-between" style={{ padding: "0.5rem 0", borderBottom: "1px solid var(--border, #eee)" }}>
                {editingId === g.id ? (
                  <div className="form-grid" style={{ flex: 1 }}>
                    <input value={editName} onChange={(e) => setEditName(e.target.value)} />
                    <input value={editHashtags} onChange={(e) => setEditHashtags(e.target.value)} style={{ flex: 2 }} />
                    <button className="button" onClick={handleSaveEdit}>Save</button>
                    <button className="button ghost" onClick={() => setEditingId(null)}>Cancel</button>
                  </div>
                ) : (
                  <>
                    <div>
                      <strong>{g.name}</strong>
                      <span className="muted" style={{ marginLeft: "0.5rem" }}>
                        #{(g.hashtags || []).join(", #")}
                      </span>
                      {g.days_with_data != null && (
                        <span className="muted" style={{ marginLeft: "0.5rem" }}>
                          ({g.days_with_data}d data)
                        </span>
                      )}
                    </div>
                    <div className="button-row">
                      <button
                        className={`button ghost${g.tracked ? "" : " muted"}`}
                        onClick={() => handleToggleTracked(g.id, !g.tracked)}
                      >
                        {g.tracked ? "Tracked" : "Paused"}
                      </button>
                      <button className="button ghost" onClick={() => startEdit(g)}>Edit</button>
                      <button className="button ghost" onClick={() => handleDeleteGroup(g.id)}>Delete</button>
                    </div>
                  </>
                )}
              </div>
            ))}
          </div>
        ) : (
          <p className="muted">No hashtag groups yet. Add one above to start monitoring.</p>
        )}
      </div>

      {/* Warmup panel */}
      {needsWarmup.length > 0 && (
        <div className="card">
          <h3>Warm up history</h3>
          <p className="muted">These groups have less than 14 days of data. Backfill 30 days to enable spike detection.</p>
          {needsWarmup.map((g) => (
            <div key={g.id} className="row-between" style={{ padding: "0.4rem 0" }}>
              <span>
                {g.name} ({g.days_with_data}d)
              </span>
              <button className="button ghost" onClick={() => handleWarmup(g.id)}>
                Warm up
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Alert inbox */}
      <div className="card">
        <div className="row-between">
          <div>
            <h3>Inbox</h3>
            <p className="muted">Review engagement spikes and promote to topics.</p>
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

        {alerts.length ? (
          <div className="alert-list">
            {alerts.map((alert) => (
              <TikTokAlertCard
                key={alert.id}
                alert={alert}
                actions={
                  <>
                    <button className="button ghost" onClick={() => handleUpdateStatus(alert.id, "dismissed")}>
                      Dismiss
                    </button>
                    <button className="button ghost" onClick={() => handleUpdateStatus(alert.id, "investigating")}>
                      Later
                    </button>
                    {alert.topic_id ? (
                      <button className="button" onClick={() => navigate(`/topics/${alert.topic_id}`)}>
                        Open Topic
                      </button>
                    ) : (
                      <>
                        <button className="button" onClick={() => handleTrack(alert.id, false)}>
                          Track
                        </button>
                        <button className="button ghost" onClick={() => handleTrack(alert.id, true)}>
                          Track + Auto-Setup
                        </button>
                      </>
                    )}
                  </>
                }
              />
            ))}
          </div>
        ) : (
          <p className="muted">No alerts in this queue.</p>
        )}
      </div>
    </section>
  );
}
