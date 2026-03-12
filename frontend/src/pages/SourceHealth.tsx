import { useEffect, useState } from "react";

import { getJson } from "../lib/api";
import type { SourceHealthSummary } from "../lib/types";
import PageHeader from "../components/PageHeader";
import { SkeletonCard } from "../components/Skeleton";

export default function SourceHealthPage() {
  const [data, setData] = useState<SourceHealthSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getJson<SourceHealthSummary>("/api/source-health")
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load source health"));
  }, []);

  return (
    <section className="page">
      <PageHeader
        eyebrow="Source Health"
        title="Know which feeds are current"
        subtitle="Track freshness and volume for each data source."
      />

      {error && (
        <div className="callout error">
          <strong>Backend unavailable.</strong>
          <span>{error}</span>
        </div>
      )}

      {!data && !error && (
        <div className="grid grid-3">
          <SkeletonCard count={3} />
        </div>
      )}

      {data && (
        <>
          <div className="card">
            <h3>Topic Overview</h3>
            <div className="grid grid-4">
              {Object.entries(data.topic_counts).map(([status, count]) => (
                <div key={status} className="metric-card">
                  <span>{status}</span>
                  <strong>{count}</strong>
                </div>
              ))}
            </div>
          </div>

          <div className="card">
            <h3>Source Status</h3>
            <div className="grid grid-3">
              {Object.entries(data.source_stats).map(([source, stats]) => (
                <div key={source} className="card inner">
                  <strong>{source.replace("_", " ")}</strong>
                  <p className="muted">Today: {stats.records_today} / Yesterday: {stats.records_yesterday}</p>
                  <p className="muted">Last capture: {stats.last_capture ?? "Never"}</p>
                  {data.discovery_counts[source] !== undefined && (
                    <p className="muted">Discoveries today: {data.discovery_counts[source]}</p>
                  )}
                </div>
              ))}
            </div>
          </div>

          <div className="card">
            <h3>Category Coverage</h3>
            <div className="grid grid-4">
              <div className="metric-card">
                <span>GT Categories</span>
                <strong>{data.coverage.gt_categories}</strong>
              </div>
              <div className="metric-card">
                <span>YT Queries</span>
                <strong>{data.coverage.yt_queries}</strong>
              </div>
              <div className="metric-card">
                <span>Reddit Subs</span>
                <strong>{data.coverage.reddit_subs}</strong>
              </div>
              <div className="metric-card">
                <span>Kindle Cats</span>
                <strong>{data.coverage.kindle_cats}</strong>
              </div>
              {data.coverage.ig_groups != null && (
                <div className="metric-card">
                  <span>IG Groups</span>
                  <strong>{data.coverage.ig_groups}</strong>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </section>
  );
}
