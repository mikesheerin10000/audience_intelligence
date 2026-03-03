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

  const [newGroupName, setNewGroupName] = useState("");
  const [newGroupHashtags, setNewGroupHashtags] = useState("");

  const [editingId, setEditingId] = useState<number | null>(null);
  const [editName, setEditName] = useState("");
  const [editHashtags, setEditHashtags] = useState("");

  const refreshKey = jobId;

  const refreshGroups = async () => {
    const [gResp, sResp] = await Promise.all([
      getJson<{ items: TikTokHashtagGroup[] }>("/api/tiktok/groups").catch(() => ({ items: [] })),
      getJson<{ items: TikTokGroupStats[] }>("/api/tiktok/groups/stats").catch(() => ({ items: [] })),
    ]);
    setGroups(gResp.items);
    setGroupStats(sResp.items);
  };

  useEffect(() => {
    getJson<Record<string, number>>("/api/tiktok/alerts/counts").then(setCounts).catch(() => null);
  }, [refreshKey]);

  useEffect(() => {
    getJson<{ items: TikTokAlert[] }>(`/api/tiktok/alerts?status=${statusFilter}`)
      .then((resp) => setAlerts(resp.items))
      .catch(() => setAlerts([]));
  }, [statusFilter, refreshKey]);

  useEffect(() => {
    refreshGroups();
  }, [refreshKey]);

  const trackedGroups = useMemo(() => groups.filter((g) => g.tracked), [groups]);

  const needsWarmup = useMemo(
    () => groupStats.filter((g) => g.tracked && (g.days_with_data ?? 0) < 14),
    [groupStats]
  );

  const hasGroups = groups.length > 0;
  const hasTrackedGroups = trackedGroups.length > 0;
  const totalAlerts = (counts.new ?? 0) + (counts.investigating ?? 0) + (counts.promoted ?? 0) + (counts.dismissed ?? 0);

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
    await refreshGroups();
  };

  const handleDeleteGroup = async (groupId: number) => {
    await deleteJson(`/api/tiktok/groups/${groupId}`);
    await refreshGroups();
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
    await refreshGroups();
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
          <h1>Monitor TikTok hashtags for engagement spikes</h1>
          <p className="subtitle">
            {!hasGroups
              ? "Start by creating a hashtag group below, then scan to detect spikes."
              : !hasTrackedGroups
              ? "You have groups but none are tracked. Enable tracking, then scan."
              : `Tracking ${trackedGroups.length} group${trackedGroups.length !== 1 ? "s" : ""}. Scan to fetch latest data and detect spikes.`}
          </p>
        </div>
        <button className="button" onClick={handleScan} disabled={!hasTrackedGroups}>
          Scan TikTok
        </button>
      </header>

      {jobId && <JobConsole jobId={jobId} />}

      {/* Step 1: Groups -- always visible, primary action when empty */}
      <div className="card">
        <div className="row-between">
          <div>
            <h3>
              {hasGroups ? `Hashtag Groups (${groups.length})` : "Step 1: Create a hashtag group"}
            </h3>
            <p className="muted">
              {hasGroups
                ? "Each group bundles related hashtags. Tracked groups are scanned daily."
                : "A group bundles related TikTok hashtags (e.g., \"BookTok\" = booktok, booktokrecommendations). Add one to get started."}
            </p>
          </div>
        </div>

        <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem", marginBottom: "1rem", alignItems: "center" }}>
          <input
            placeholder="Group name"
            value={newGroupName}
            onChange={(e) => setNewGroupName(e.target.value)}
            style={{ width: "10rem" }}
          />
          <input
            placeholder="Hashtags, comma-separated"
            value={newGroupHashtags}
            onChange={(e) => setNewGroupHashtags(e.target.value)}
            style={{ flex: 1 }}
          />
          <button
            className="button"
            onClick={handleCreateGroup}
            disabled={!newGroupName.trim() || !newGroupHashtags.trim()}
          >
            Add Group
          </button>
        </div>

        {groups.length > 0 && (
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border, #ddd)", textAlign: "left" }}>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600 }}>Name</th>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600 }}>Hashtags</th>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600, textAlign: "right" }}>Data</th>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600, textAlign: "right" }}>Status</th>
                <th style={{ padding: "0.4rem 0.5rem" }}></th>
              </tr>
            </thead>
            <tbody>
              {groups.map((g) => (
                <tr key={g.id} style={{ borderBottom: "1px solid var(--border, #eee)" }}>
                  {editingId === g.id ? (
                    <td colSpan={5} style={{ padding: "0.5rem" }}>
                      <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                        <input value={editName} onChange={(e) => setEditName(e.target.value)} style={{ width: "10rem" }} />
                        <input value={editHashtags} onChange={(e) => setEditHashtags(e.target.value)} style={{ flex: 1 }} />
                        <button className="button" onClick={handleSaveEdit}>Save</button>
                        <button className="button ghost" onClick={() => setEditingId(null)}>Cancel</button>
                      </div>
                    </td>
                  ) : (
                    <>
                      <td style={{ padding: "0.5rem" }}>
                        <strong>{g.name}</strong>
                      </td>
                      <td style={{ padding: "0.5rem" }}>
                        <span className="muted">
                          {(g.hashtags || []).map((h) => `#${h}`).join(", ")}
                        </span>
                      </td>
                      <td style={{ padding: "0.5rem", textAlign: "right" }}>
                        <span className="muted">{g.days_with_data ?? 0}d</span>
                      </td>
                      <td style={{ padding: "0.5rem", textAlign: "right" }}>
                        <button
                          className="button ghost"
                          style={{ fontSize: "0.8rem", padding: "0.15rem 0.5rem", opacity: g.tracked ? 1 : 0.5 }}
                          onClick={() => handleToggleTracked(g.id, !g.tracked)}
                        >
                          {g.tracked ? "Tracked" : "Paused"}
                        </button>
                      </td>
                      <td style={{ padding: "0.5rem", textAlign: "right", whiteSpace: "nowrap" }}>
                        <button className="button ghost" style={{ fontSize: "0.8rem", padding: "0.15rem 0.4rem" }} onClick={() => startEdit(g)}>Edit</button>
                        <button className="button ghost" style={{ fontSize: "0.8rem", padding: "0.15rem 0.4rem", marginLeft: "0.25rem" }} onClick={() => handleDeleteGroup(g.id)}>Delete</button>
                      </td>
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* Warmup -- only shows when relevant */}
      {needsWarmup.length > 0 && (
        <div className="card accent">
          <h3>
            {hasGroups && totalAlerts === 0 && needsWarmup.length === trackedGroups.length
              ? "Step 2: Warm up history"
              : "Warm up history"}
          </h3>
          <p className="muted">
            These groups have less than 14 days of data. Backfill 30 days so the spike detector has enough history to compare against.
          </p>
          {needsWarmup.map((g) => (
            <div key={g.id} className="row-between" style={{ padding: "0.4rem 0" }}>
              <span>
                <strong>{g.name}</strong>
                <span className="muted" style={{ marginLeft: "0.5rem" }}>
                  {g.days_with_data}d of data
                </span>
              </span>
              <button className="button" onClick={() => handleWarmup(g.id)}>
                Warm up
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Alert counts -- only show once we have data */}
      {(totalAlerts > 0 || (hasTrackedGroups && needsWarmup.length === 0)) && (
        <>
          <div className="grid grid-4">
            <div className="card" onClick={() => setStatusFilter("new")} style={{ cursor: "pointer" }}>
              <h3>New</h3>
              <p className="metric">{counts.new ?? 0}</p>
            </div>
            <div className="card" onClick={() => setStatusFilter("investigating")} style={{ cursor: "pointer" }}>
              <h3>Later</h3>
              <p className="metric">{counts.investigating ?? 0}</p>
            </div>
            <div className="card" onClick={() => setStatusFilter("promoted")} style={{ cursor: "pointer" }}>
              <h3>Tracked</h3>
              <p className="metric">{counts.promoted ?? 0}</p>
            </div>
            <div className="card" onClick={() => setStatusFilter("dismissed")} style={{ cursor: "pointer" }}>
              <h3>Dismissed</h3>
              <p className="metric">{counts.dismissed ?? 0}</p>
            </div>
          </div>

          {/* Alert inbox */}
          <div className="card">
            <div className="row-between">
              <div>
                <h3>Spike Alerts</h3>
                <p className="muted">Review detected engagement spikes. Track winners to promote them to topics.</p>
              </div>
              <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                <option value="new">New</option>
                <option value="investigating">Later</option>
                <option value="promoted">Tracked</option>
                <option value="dismissed">Dismissed</option>
              </select>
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
              <p className="muted">
                {statusFilter === "new"
                  ? "No new alerts. Hit Scan TikTok to fetch latest data and detect spikes."
                  : "No alerts in this queue."}
              </p>
            )}
          </div>
        </>
      )}

      {/* How it works -- show for empty state */}
      {!hasGroups && (
        <div className="card accent">
          <h3>How this works</h3>
          <p className="muted" style={{ lineHeight: 1.6 }}>
            1. <strong>Create hashtag groups</strong> -- bundle related TikTok hashtags (e.g., "BookTok" with booktok, romancebooktok).<br />
            2. <strong>Warm up</strong> -- backfill 30 days of post data so the spike detector has a baseline.<br />
            3. <strong>Scan</strong> -- fetches recent posts via EnsembleData and runs spike detection (7d avg vs 30d avg).<br />
            4. <strong>Triage</strong> -- review alerts, dismiss noise, track winners to promote them to topics on your watchlist.
          </p>
        </div>
      )}
    </section>
  );
}
