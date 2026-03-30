import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import { usePersistedJobId } from "../hooks/usePersistedJobId";
import type {
  IGHeatmapGroup,
  IGSpikeAlert,
  IGCrossPlatformSignal,
  InstagramTimelinePoint,
  UnifiedAlert,
} from "../lib/types";
import JobConsole from "../components/JobConsole";
import ChartBoundary from "../components/ChartBoundary";
import LineChart from "../components/LineChart";
import PageHeader from "../components/PageHeader";
import UnifiedAlertCard from "../components/UnifiedAlertCard";

function fmtNum(n: number | null | undefined): string {
  if (n == null) return "--";
  if (Math.abs(n) >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (Math.abs(n) >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  if (Number.isInteger(n)) return n.toLocaleString();
  return n.toLocaleString(undefined, { maximumFractionDigits: 1 });
}

// Thresholds aligned across color, label, and background
// >= 1.5 hot | >= 1.2 warming | >= 1.05 rising | >= 0.9 steady | >= 0.8 cooling | < 0.8 declining
function ratioColor(ratio: number | null): string {
  if (ratio == null) return "var(--ink-muted)";
  if (ratio >= 1.5) return "#c0392b";
  if (ratio >= 1.2) return "#e67e22";
  if (ratio >= 1.05) return "#27ae60";
  if (ratio >= 0.9) return "var(--ink-muted)";
  if (ratio >= 0.8) return "#3498db";
  return "#2c3e50";
}

function ratioLabel(ratio: number | null): string {
  if (ratio == null) return "No data";
  if (ratio >= 1.5) return "Hot";
  if (ratio >= 1.2) return "Warming";
  if (ratio >= 1.05) return "Rising";
  if (ratio >= 0.9) return "Steady";
  if (ratio >= 0.8) return "Cooling";
  return "Declining";
}

function ratioBg(ratio: number | null): string {
  if (ratio == null) return "var(--bg-card, #fff)";
  if (ratio >= 1.5) return "rgba(192, 57, 43, 0.08)";
  if (ratio >= 1.2) return "rgba(230, 126, 34, 0.08)";
  if (ratio >= 1.05) return "rgba(39, 174, 96, 0.06)";
  if (ratio >= 0.9) return "var(--bg-card, #fff)";
  if (ratio >= 0.8) return "rgba(52, 152, 219, 0.06)";
  return "rgba(44, 62, 80, 0.06)";
}

function metricLabel(metric: string): string {
  const labels: Record<string, string> = {
    media_count: "media count",
    avg_likes: "avg likes",
    post_count: "post count",
  };
  return labels[metric] ?? metric.replace(/_/g, " ");
}

export default function InstagramDiscovery() {
  const [searchParams] = useSearchParams();
  const triageParam = searchParams.get("triage_status");
  const [heatmap, setHeatmap] = useState<IGHeatmapGroup[]>([]);
  const [alerts, setAlerts] = useState<IGSpikeAlert[]>([]);
  const [crossPlatform, setCrossPlatform] = useState<IGCrossPlatformSignal[]>([]);
  const [expandedGroupId, setExpandedGroupId] = useState<number | null>(null);
  const [timeline, setTimeline] = useState<InstagramTimelinePoint[]>([]);
  const [jobId, setJobId] = usePersistedJobId("instagram-discovery");
  const [refreshKey, setRefreshKey] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [triageAlerts, setTriageAlerts] = useState<UnifiedAlert[]>([]);
  const [triageLoading, setTriageLoading] = useState(false);

  const fetchAll = async () => {
    setError(null);
    const [hm, al, cp] = await Promise.allSettled([
      getJson<{ items: IGHeatmapGroup[] }>("/api/instagram/heatmap"),
      getJson<{ items: IGSpikeAlert[] }>("/api/instagram/alerts"),
      getJson<{ items: IGCrossPlatformSignal[] }>("/api/instagram/cross-platform"),
    ]);
    if (hm.status === "fulfilled") setHeatmap(hm.value.items);
    if (al.status === "fulfilled") setAlerts(al.value.items);
    if (cp.status === "fulfilled") setCrossPlatform(cp.value.items);
    const failures = [hm, al, cp].filter((r) => r.status === "rejected");
    if (failures.length > 0) {
      const first = failures[0] as PromiseRejectedResult;
      setError(first.reason instanceof Error ? first.reason.message : "Failed to load some Instagram data");
    }
  };

  useEffect(() => {
    fetchAll();
  }, [refreshKey]);

  useEffect(() => {
    if (!triageParam) {
      setTriageAlerts([]);
      setTriageLoading(false);
      return;
    }
    let cancelled = false;
    setTriageLoading(true);
    getJson<{ items: UnifiedAlert[]; total: number }>(
      `/api/alerts?status=new&source=instagram&triage_status=${encodeURIComponent(triageParam)}&sort=best_corroboration&limit=20`,
    )
      .then((resp) => {
        if (!cancelled) setTriageAlerts(resp.items);
      })
      .catch(() => {
        if (!cancelled) setTriageAlerts([]);
      })
      .finally(() => {
        if (!cancelled) setTriageLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [triageParam, refreshKey]);

  useEffect(() => {
    if (expandedGroupId == null) {
      setTimeline([]);
      return;
    }
    getJson<{ items: InstagramTimelinePoint[] }>(`/api/instagram/timeline?group_id=${expandedGroupId}`)
      .then((resp) => setTimeline(resp.items))
      .catch(() => setTimeline([]));
  }, [expandedGroupId, refreshKey]);

  const crossByGroup = useMemo(() => {
    const map: Record<number, IGCrossPlatformSignal> = {};
    crossPlatform.forEach((cp) => { map[cp.ig_group_id] = cp; });
    return map;
  }, [crossPlatform]);

  const crossByTopic = useMemo(() => {
    const map: Record<number, IGCrossPlatformSignal> = {};
    crossPlatform.forEach((cp) => { map[cp.topic_id] = cp; });
    return map;
  }, [crossPlatform]);

  const spikingBooks = useMemo(() => {
    const books: Array<{
      book_title: string;
      ig_group_name: string;
      ig_group_id: number;
      ig_media_ratio: number | null;
      improvement: number | null;
      total_views: number;
    }> = [];
    crossPlatform.forEach((cp) => {
      (cp.tiktok_books ?? []).forEach((b) => {
        if (b.is_spiking) {
          books.push({
            book_title: b.book_title,
            ig_group_name: cp.ig_group_name,
            ig_group_id: cp.ig_group_id,
            ig_media_ratio: cp.ig_media_ratio,
            improvement: b.improvement,
            total_views: b.total_views,
          });
        }
      });
    });
    return books;
  }, [crossPlatform]);

  const [scanMode, setScanMode] = useState<"all" | "single">("all");
  const [scanGroupId, setScanGroupId] = useState<number | null>(null);

  const [scanMessage, setScanMessage] = useState<string | null>(null);

  const handleScan = async (force = false) => {
    try {
      setError(null);
      setScanMessage(null);
      const resp = await postJson<{ job_id?: string; skipped?: boolean; reason?: string }>("/api/operations/instagram/scan", {
        group_id: scanMode === "single" ? scanGroupId : null,
        force,
      });
      if (resp.skipped) {
        setScanMessage(resp.reason || "Already scanned today");
      } else if (resp.job_id) {
        setJobId(resp.job_id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start Instagram scan");
    }
  };

  const handleJobDone = () => {
    setJobId(null);
    setRefreshKey((k) => k + 1);
  };

  const expandedGroup = heatmap.find((g) => g.id === expandedGroupId);

  return (
    <section className="page">
      <PageHeader
        eyebrow="Instagram Discovery"
        title="Genre engagement heatmap"
        subtitle={`Tracking ${heatmap.length} hashtag group${heatmap.length !== 1 ? "s" : ""} -- color-coded by 7-day vs 30-day engagement trend.`}
      />

      {jobId && <JobConsole jobId={jobId} onDone={handleJobDone} />}

      {error && (
        <div className="callout error">
          <strong>Some Instagram data failed to load.</strong>
          <span>{error}</span>
        </div>
      )}

      {triageParam && (
        <div className="card" style={{ marginBottom: "0.75rem" }}>
          <h3 style={{ marginBottom: "0.35rem" }}>High-confidence alerts</h3>
          <p className="muted" style={{ marginBottom: "0.75rem" }}>
            Dashboard-routed Instagram alerts filtered to `{triageParam}` confidence.
          </p>
          {triageLoading ? (
            <p className="muted">Loading high-confidence alerts...</p>
          ) : triageAlerts.length > 0 ? (
            <div className="alert-list" style={{ gap: "0.5rem" }}>
              {triageAlerts.map((alert) => (
                <UnifiedAlertCard key={alert.id} alert={alert} actions={<></>} />
              ))}
            </div>
          ) : (
            <p className="muted">No matching Instagram alerts.</p>
          )}
        </div>
      )}

      {/* Cross-Platform Signal Banner */}
      {spikingBooks.length > 0 && (
        <div className="card" style={{ borderLeft: "4px solid #c0392b" }}>
          <h3>Cross-platform signals</h3>
          <p className="muted" style={{ marginBottom: "0.5rem" }}>
            Books spiking on TikTok with linked Instagram groups.
          </p>
          {spikingBooks.map((b, i) => (
            <div key={i} style={{ padding: "0.4rem 0", borderBottom: i < spikingBooks.length - 1 ? "1px solid var(--border, #eee)" : "none" }}>
              <strong>{b.book_title}</strong>
              <span className="muted" style={{ marginLeft: "0.5rem" }}>
                TikTok: {fmtNum(b.total_views)} views
                {b.improvement != null && `, +${(b.improvement * 100).toFixed(0)}% spike`}
              </span>
              <span style={{ marginLeft: "0.75rem" }}>
                IG group{" "}
                <button
                  onClick={() => setExpandedGroupId(b.ig_group_id)}
                  style={{
                    background: "none", border: "none", padding: 0, cursor: "pointer",
                    fontWeight: 600, color: "var(--accent, #2563eb)", fontSize: "inherit",
                  }}
                >
                  {b.ig_group_name}
                </button>
                {b.ig_media_ratio != null && (
                  <span style={{ color: ratioColor(b.ig_media_ratio), fontWeight: 600, marginLeft: "0.3rem" }}>
                    {b.ig_media_ratio.toFixed(2)}x
                  </span>
                )}
              </span>
            </div>
          ))}
        </div>
      )}

      {/* Genre Heatmap Grid */}
      {heatmap.length > 0 && (
        <div>
          <div style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(210px, 1fr))",
            gap: "0.75rem",
          }}>
            {heatmap.map((g) => {
              const cp = crossByGroup[g.id];
              const hasTTBooks = cp?.tiktok_books && cp.tiktok_books.length > 0;
              const hasTTSpike = cp?.tiktok_books?.some((b) => b.is_spiking);
              const isExpanded = expandedGroupId === g.id;

              return (
                <button
                  key={g.id}
                  onClick={() => setExpandedGroupId(isExpanded ? null : g.id)}
                  style={{
                    background: ratioBg(g.media_count_ratio),
                    border: isExpanded ? "2px solid var(--accent, #2563eb)" : "1px solid var(--border, #ddd)",
                    borderRadius: "12px",
                    padding: "0.75rem",
                    cursor: "pointer",
                    textAlign: "left",
                    position: "relative",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <strong style={{ fontSize: "0.9rem" }}>{g.name}</strong>
                    {hasTTBooks && (
                      <span style={{
                        fontSize: "0.6rem",
                        fontWeight: 700,
                        padding: "0.1rem 0.35rem",
                        borderRadius: "4px",
                        background: hasTTSpike ? "#c0392b" : "#666",
                        color: "#fff",
                      }}>
                        TT
                      </span>
                    )}
                  </div>

                  <div style={{ marginTop: "0.4rem" }}>
                    {g.media_count_ratio != null ? (
                      <>
                        <span style={{
                          fontSize: "1.3rem",
                          fontWeight: 700,
                          color: ratioColor(g.media_count_ratio),
                        }}>
                          {g.media_count_ratio.toFixed(2)}x
                        </span>
                        <span className="muted" style={{ fontSize: "0.75rem", marginLeft: "0.4rem" }}>
                          {ratioLabel(g.media_count_ratio)}
                        </span>
                      </>
                    ) : (
                      <span className="muted" style={{ fontSize: "0.85rem" }}>No data</span>
                    )}
                  </div>

                  <div className="muted" style={{ fontSize: "0.7rem", marginTop: "0.3rem", lineHeight: 1.4 }}>
                    <div>Media: {fmtNum(g.media_count_7d)} 7d / {fmtNum(g.media_count_30d)} 30d</div>
                    <div>
                      Likes: {g.avg_likes_ratio != null && (
                        <span style={{ color: ratioColor(g.avg_likes_ratio), fontWeight: 600 }}>
                          {g.avg_likes_ratio.toFixed(2)}x
                        </span>
                      )}
                      {g.avg_likes_ratio == null && "--"}
                      {" "}Posts: {g.post_count_ratio != null && (
                        <span style={{ color: ratioColor(g.post_count_ratio), fontWeight: 600 }}>
                          {g.post_count_ratio.toFixed(2)}x
                        </span>
                      )}
                      {g.post_count_ratio == null && "--"}
                    </div>
                  </div>

                  {g.last_scan && (
                    <div className="muted" style={{ fontSize: "0.65rem", marginTop: "0.25rem" }}>
                      Last scan: {g.last_scan}{g.days_with_data ? ` (${g.days_with_data}d)` : ""}
                    </div>
                  )}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {heatmap.length === 0 && !jobId && !error && (
        <div className="card">
          <p className="muted">No tracked Instagram groups. Run a scan to start collecting data.</p>
        </div>
      )}

      {/* Expanded Group Detail */}
      {expandedGroup && (
        <div className="card" style={{ marginTop: "0.75rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <div>
              <h3>{expandedGroup.name}</h3>
              <p className="muted" style={{ fontSize: "0.8rem" }}>
                {(expandedGroup.hashtags || []).map((h) => `#${h}`).join("  ")}
                {expandedGroup.topic_id && <span> | Topic ID: {expandedGroup.topic_id}</span>}
              </p>
            </div>
            <button className="button ghost" onClick={() => setExpandedGroupId(null)}>
              Close
            </button>
          </div>

          {/* Cross-platform detail for this group */}
          {crossByGroup[expandedGroup.id]?.tiktok_books?.length > 0 && (
            <div style={{ margin: "0.5rem 0", padding: "0.5rem", borderRadius: "8px", background: "var(--bg-hover, #f8f9fa)" }}>
              <strong style={{ fontSize: "0.85rem" }}>TikTok books linked to this group</strong>
              <div style={{ marginTop: "0.3rem" }}>
                {crossByGroup[expandedGroup.id].tiktok_books.map((b, i) => (
                  <div key={i} style={{ fontSize: "0.8rem", padding: "0.2rem 0" }}>
                    <span style={{ fontWeight: 600 }}>{b.book_title}</span>
                    <span className="muted" style={{ marginLeft: "0.5rem" }}>
                      {fmtNum(b.total_views)} views, {b.post_count} posts
                    </span>
                    {b.is_spiking && (
                      <span style={{ marginLeft: "0.5rem", color: "#c0392b", fontWeight: 600, fontSize: "0.75rem" }}>
                        SPIKING {b.improvement != null && `+${(b.improvement * 100).toFixed(0)}%`}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {timeline.length > 1 ? (
            <div className="grid grid-2" style={{ marginTop: "0.5rem" }}>
              <div className="card inner">
                <strong>Media Count</strong>
                <ChartBoundary>
                  <LineChart
                    labels={timeline.map((r) => r.snapshot_date)}
                    series={[{ label: "Media Count", data: timeline.map((r) => r.media_count), borderColor: "#e1306c" }]}
                    height={200}
                    yLabel="Media Count"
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
                    yLabel="Avg Likes"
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
                    yLabel="Posts"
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
                    yLabel="Creators"
                  />
                </ChartBoundary>
              </div>
            </div>
          ) : (
            <p className="muted" style={{ marginTop: "0.5rem" }}>No timeline data yet. Run a scan first.</p>
          )}
        </div>
      )}

      {/* Recent Spike Alerts */}
      {alerts.length > 0 && (
        <div className="card table-scroll" style={{ marginTop: "0.75rem" }}>
          <h3>Recent Spike Alerts ({alerts.length})</h3>
          <p className="muted" style={{ marginBottom: "0.5rem" }}>
            Detected when 7-day average exceeds 30-day average by 50%+.
          </p>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border, #ddd)", textAlign: "left" }}>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600 }}>Group</th>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600 }}>Metric</th>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600, textAlign: "right" }}>Current</th>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600, textAlign: "right" }}>7d Avg</th>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600, textAlign: "right" }}>30d Avg</th>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600, textAlign: "right" }}>Change</th>
                <th style={{ padding: "0.4rem 0.5rem", fontWeight: 600 }}>Date</th>
              </tr>
            </thead>
            <tbody>
              {alerts.map((a) => {
                const cp = a.topic_id ? crossByTopic[a.topic_id] ?? null : null;
                const hasTTSpike = cp?.tiktok_books?.some((b) => b.is_spiking);
                return (
                  <tr key={a.id} style={{ borderBottom: "1px solid var(--border, #eee)" }}>
                    <td style={{ padding: "0.4rem 0.5rem" }}>
                      <button
                        onClick={() => setExpandedGroupId(a.group_id)}
                        style={{
                          background: "none", border: "none", padding: 0, cursor: "pointer",
                          fontWeight: 600, color: "var(--accent, #2563eb)", fontSize: "inherit",
                        }}
                      >
                        {a.group_name}
                      </button>
                      {hasTTSpike && (
                        <span style={{
                          fontSize: "0.6rem", fontWeight: 700, marginLeft: "0.3rem",
                          padding: "0.1rem 0.3rem", borderRadius: "4px",
                          background: "#c0392b", color: "#fff",
                        }}>
                          TT
                        </span>
                      )}
                    </td>
                    <td style={{ padding: "0.4rem 0.5rem" }}>{metricLabel(a.spike_metric)}</td>
                    <td style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}>{fmtNum(a.current_value)}</td>
                    <td style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}>{fmtNum(a.avg_7d)}</td>
                    <td style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}>{fmtNum(a.avg_30d)}</td>
                    <td style={{ padding: "0.4rem 0.5rem", textAlign: "right", fontWeight: 600, color: "#c0392b" }}>
                      +{((a.improvement) * 100).toFixed(0)}%
                    </td>
                    <td style={{ padding: "0.4rem 0.5rem" }}>{a.detected_date}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Scan Settings (collapsed by default) */}
      <details style={{ marginTop: "0.75rem" }}>
        <summary className="muted" style={{ cursor: "pointer", fontWeight: 600 }}>
          Scan Settings
        </summary>
        <div className="card" style={{ marginTop: "0.5rem" }}>
          <div className="form-grid">
            <label>
              Scope
              <select value={scanMode} onChange={(e) => setScanMode(e.target.value as "all" | "single")}>
                <option value="all">All tracked groups</option>
                <option value="single">Single group</option>
              </select>
            </label>
            {scanMode === "single" && (
              <label>
                Group
                <select value={scanGroupId ?? ""} onChange={(e) => setScanGroupId(Number(e.target.value) || null)}>
                  <option value="">Select group</option>
                  {heatmap.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <button
              className="button"
              onClick={() => handleScan(false)}
              disabled={scanMode === "single" && !scanGroupId}
            >
              Scan Instagram
            </button>
            {scanMessage && (
              <button
                className="button ghost"
                onClick={() => handleScan(true)}
              >
                Force Re-scan
              </button>
            )}
          </div>
          {scanMessage && (
            <p className="muted" style={{ marginTop: "0.5rem" }}>{scanMessage}. Re-scanning will repeat API calls for no new data.</p>
          )}
          {!scanMessage && (
            <p className="muted" style={{ marginTop: "0.5rem" }}>
              Searches each hashtag via EnsembleData, records media counts and engagement samples.
            </p>
          )}
        </div>
      </details>
    </section>
  );
}
