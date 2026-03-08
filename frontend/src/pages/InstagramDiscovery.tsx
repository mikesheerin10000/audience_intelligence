import { useEffect, useMemo, useState } from "react";

import { getJson, postJson } from "../lib/api";
import type { InstagramTimelinePoint } from "../lib/types";
import JobConsole from "../components/JobConsole";
import ChartBoundary from "../components/ChartBoundary";
import LineChart from "../components/LineChart";

type IGGroup = {
  id: number;
  name: string;
  hashtags: string[];
  tracked: boolean;
  topic_id: number | null;
  created_at: string;
};

export default function InstagramDiscovery() {
  const [groups, setGroups] = useState<IGGroup[]>([]);
  const [jobId, setJobId] = useState<string | null>(null);
  const [expandedGroupId, setExpandedGroupId] = useState<number | null>(null);
  const [timeline, setTimeline] = useState<InstagramTimelinePoint[]>([]);
  const [refreshKey, setRefreshKey] = useState(0);

  const refreshGroups = async () => {
    const resp = await getJson<{ items: IGGroup[] }>("/api/instagram/groups").catch(() => ({ items: [] }));
    setGroups(resp.items);
  };

  useEffect(() => {
    refreshGroups();
  }, [jobId, refreshKey]);

  useEffect(() => {
    if (expandedGroupId == null) {
      setTimeline([]);
      return;
    }
    getJson<{ items: InstagramTimelinePoint[] }>(`/api/instagram/timeline?group_id=${expandedGroupId}`)
      .then((resp) => setTimeline(resp.items))
      .catch(() => setTimeline([]));
  }, [expandedGroupId, jobId, refreshKey]);

  const trackedGroups = useMemo(() => groups.filter((g) => g.tracked), [groups]);
  const expandedGroupName = expandedGroupId != null
    ? groups.find((g) => g.id === expandedGroupId)?.name ?? ""
    : "";

  const [scanMode, setScanMode] = useState<"all" | "single">("all");
  const [scanGroupId, setScanGroupId] = useState<number | null>(null);

  const handleScan = async () => {
    const resp = await postJson<{ job_id?: string }>("/api/operations/instagram/scan", {
      group_id: scanMode === "single" ? scanGroupId : null,
    });
    if (resp.job_id) setJobId(resp.job_id);
  };

  const handleJobDone = () => {
    setRefreshKey((k) => k + 1);
  };

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Instagram Discovery</p>
          <h1>Monitor Instagram hashtags for engagement spikes</h1>
          <p className="subtitle">
            Tracking {trackedGroups.length} group{trackedGroups.length !== 1 ? "s" : ""} across {trackedGroups.reduce((n, g) => n + (g.hashtags?.length || 0), 0)} hashtags.
          </p>
        </div>
      </header>

      {jobId && <JobConsole jobId={jobId} onDone={handleJobDone} />}

      {trackedGroups.length > 0 && (
        <div className="card">
          <h3>Scan Settings</h3>
          <div className="form-grid">
            <label>
              Scope
              <select value={scanMode} onChange={(e) => setScanMode(e.target.value as any)}>
                <option value="all">All tracked groups</option>
                <option value="single">Single group</option>
              </select>
            </label>
            {scanMode === "single" && (
              <label>
                Group
                <select value={scanGroupId ?? ""} onChange={(e) => setScanGroupId(Number(e.target.value) || null)}>
                  <option value="">Select group</option>
                  {trackedGroups.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <button
              className="button"
              onClick={handleScan}
              disabled={scanMode === "single" && !scanGroupId}
            >
              Scan Instagram
            </button>
          </div>
          <p className="muted" style={{ marginTop: "0.5rem" }}>
            Searches each hashtag via EnsembleData, records media counts and engagement samples.
          </p>
        </div>
      )}

      <div className="card table-scroll">
        <h3>Hashtag Groups ({groups.length})</h3>
        <p className="muted">
          Each group bundles related Instagram hashtags. Click a group name to see its timeline.
          Groups are managed via the database migration (012_instagram_discovery.sql).
        </p>

        {groups.length > 0 && (
          <table style={{ width: "100%", borderCollapse: "collapse", marginTop: "0.5rem" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border, #ddd)", textAlign: "left" }}>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600 }}>Name</th>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600 }}>Hashtags</th>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600, textAlign: "right" }}>Topic</th>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600, textAlign: "right" }}>Status</th>
              </tr>
            </thead>
            <tbody>
              {groups.map((g) => (
                <tr
                  key={g.id}
                  style={{
                    borderBottom: "1px solid var(--border, #eee)",
                    background: expandedGroupId === g.id ? "var(--bg-hover, #f8f9fa)" : undefined,
                  }}
                >
                  <td style={{ padding: "0.5rem" }}>
                    <button
                      onClick={() => setExpandedGroupId((prev) => (prev === g.id ? null : g.id))}
                      style={{
                        background: "none", border: "none", padding: 0, cursor: "pointer",
                        fontWeight: 600, fontSize: "inherit", color: "inherit", textAlign: "left",
                      }}
                    >
                      {expandedGroupId === g.id ? "v " : "> "}{g.name}
                    </button>
                  </td>
                  <td style={{ padding: "0.5rem" }}>
                    <span className="muted">
                      {(g.hashtags || []).map((h) => `#${h}`).join(", ")}
                    </span>
                  </td>
                  <td style={{ padding: "0.5rem", textAlign: "right" }}>
                    <span className="muted">{g.topic_id ?? "--"}</span>
                  </td>
                  <td style={{ padding: "0.5rem", textAlign: "right" }}>
                    <span style={{ opacity: g.tracked ? 1 : 0.5 }}>
                      {g.tracked ? "Tracked" : "Paused"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {expandedGroupId != null && timeline.length > 1 && (
        <div className="card">
          <h3>{expandedGroupName} -- Timeline</h3>
          <div className="grid grid-2">
            <div className="card inner">
              <strong>Media Count</strong>
              <ChartBoundary>
                <LineChart
                  labels={timeline.map((r) => r.snapshot_date)}
                  series={[{ label: "Media Count", data: timeline.map((r) => r.media_count), borderColor: "#e1306c" }]}
                  height={200}
                />
              </ChartBoundary>
            </div>
            <div className="card inner">
              <strong>Avg Likes</strong>
              <ChartBoundary>
                <LineChart
                  labels={timeline.map((r) => r.snapshot_date)}
                  series={[{ label: "Avg Likes", data: timeline.map((r) => r.avg_likes), borderColor: "#833ab4" }]}
                  height={200}
                />
              </ChartBoundary>
            </div>
            <div className="card inner">
              <strong>Post Count (sampled)</strong>
              <ChartBoundary>
                <LineChart
                  labels={timeline.map((r) => r.snapshot_date)}
                  series={[{ label: "Posts", data: timeline.map((r) => r.post_count), borderColor: "#fd1d1d" }]}
                  height={200}
                />
              </ChartBoundary>
            </div>
            <div className="card inner">
              <strong>Unique Creators</strong>
              <ChartBoundary>
                <LineChart
                  labels={timeline.map((r) => r.snapshot_date)}
                  series={[{ label: "Creators", data: timeline.map((r) => r.unique_creators), borderColor: "#405de6" }]}
                  height={200}
                />
              </ChartBoundary>
            </div>
          </div>
        </div>
      )}

      {expandedGroupId != null && timeline.length <= 1 && (
        <div className="card">
          <h3>{expandedGroupName} -- Timeline</h3>
          <p className="muted">No data yet. Run a scan first.</p>
        </div>
      )}
    </section>
  );
}
