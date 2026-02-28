import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { getJson } from "../lib/api";
import type {
  TimeMachineCategory,
  TimeMachineDateRange,
  TimeMachineAlert,
  TimeMachineSignals,
  MetricPoint,
} from "../lib/types";
import ChartBoundary from "../components/ChartBoundary";
import LineChart from "../components/LineChart";

const SOURCES = [
  { id: "kindle", label: "Kindle", color: "#FF9900", prefs: ["bsr", "top10_churn_rate", "rising_author_count", "ku_percentage_top20"] },
  { id: "reddit", label: "Reddit", color: "#FF4500", prefs: ["posts_per_day_avg", "subscriber_count", "comments_per_post_avg"] },
  { id: "google_trends", label: "Google Trends", color: "#4285F4", prefs: ["interest_over_time"] },
  { id: "youtube", label: "YouTube", color: "#FF0000", prefs: ["view_count", "views", "video_count"] },
  { id: "wikipedia", label: "Wikipedia", color: "#636466", prefs: ["page_views"] },
  { id: "ao3", label: "AO3", color: "#990000", prefs: ["new_works"] },
  { id: "goodreads", label: "Goodreads", color: "#553B08", prefs: ["new_reviews_sampled", "review_count"] },
  { id: "tumblr", label: "Tumblr", color: "#35465C", prefs: ["posts_per_day"] },
] as const;

type MetricSeries = {
  metricName: string;
  labels: string[];
  values: Array<number | null>;
};

function catLabel(cat: TimeMachineCategory): string {
  const path = cat.category_path?.replace(/^Kindle Store\s*>\s*/, "");
  if (path && path !== cat.category_name) return path;
  return cat.category_name;
}

export default function TimeMachine() {
  const [searchParams, setSearchParams] = useSearchParams();

  const [categories, setCategories] = useState<TimeMachineCategory[]>([]);
  const [selectedCatId, setSelectedCatId] = useState<number | null>(null);
  const [dateRange, setDateRange] = useState<TimeMachineDateRange | null>(null);
  const [selectedDate, setSelectedDate] = useState("");

  const [alerts, setAlerts] = useState<TimeMachineAlert[]>([]);
  const [detecting, setDetecting] = useState(false);

  const [expandedAsin, setExpandedAsin] = useState<string | null>(null);
  const [bsrTimeline, setBsrTimeline] = useState<Array<{ snapshot_date: string; bsr: number; price: number | null }>>([]);

  const [investigatingTopicId, setInvestigatingTopicId] = useState<number | null>(null);
  const [signals, setSignals] = useState<TimeMachineSignals | null>(null);
  const [signalsLoading, setSignalsLoading] = useState(false);

  const [error, setError] = useState<string | null>(null);

  // Load categories (only those with 90+ days of data)
  useEffect(() => {
    getJson<{ items: TimeMachineCategory[] }>("/api/time-machine/categories").then((r) => {
      setCategories(r.items);
      const urlCat = searchParams.get("category");
      if (urlCat) setSelectedCatId(Number(urlCat));
    });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Fetch date range when category changes
  useEffect(() => {
    if (!selectedCatId) return;
    setDateRange(null);
    setAlerts([]);
    setSelectedDate("");
    setSignals(null);
    setInvestigatingTopicId(null);
    setError(null);

    getJson<TimeMachineDateRange>(`/api/time-machine/category/${selectedCatId}/date-range`)
      .then((r) => {
        setDateRange(r);
        const urlDate = searchParams.get("date");
        if (urlDate) setSelectedDate(urlDate);
      })
      .catch((e) => setError(e.message));
  }, [selectedCatId]); // eslint-disable-line react-hooks/exhaustive-deps

  // Detect spikes when date changes
  useEffect(() => {
    if (!selectedCatId || !selectedDate) return;
    setAlerts([]);
    setSignals(null);
    setInvestigatingTopicId(null);
    setExpandedAsin(null);
    setDetecting(true);

    setSearchParams({ category: String(selectedCatId), date: selectedDate }, { replace: true });

    getJson<{ alerts: TimeMachineAlert[] }>(`/api/time-machine/category/${selectedCatId}/detect?as_of=${selectedDate}`)
      .then((r) => setAlerts(r.alerts))
      .catch((e) => setError(e.message))
      .finally(() => setDetecting(false));
  }, [selectedCatId, selectedDate]); // eslint-disable-line react-hooks/exhaustive-deps

  // Fetch BSR timeline for expanded alert
  useEffect(() => {
    if (!expandedAsin || !selectedDate) return;
    const alert = alerts.find((a) => a.asin === expandedAsin);
    if (!alert) return;
    setBsrTimeline([]);
    getJson<{ timeline: typeof bsrTimeline }>(
      `/api/time-machine/book/${alert.book_id}/bsr-timeline?category_id=${alert.category_id}&as_of=${selectedDate}`
    )
      .then((r) => setBsrTimeline(r.timeline))
      .catch(() => null);
  }, [expandedAsin, selectedDate, alerts]);

  const handleCategoryChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const val = e.target.value;
    setSelectedCatId(val ? Number(val) : null);
  };

  const handleInvestigate = async (topicId: number) => {
    setInvestigatingTopicId(topicId);
    setSignalsLoading(true);
    setSignals(null);
    try {
      const resp = await getJson<TimeMachineSignals>(
        `/api/time-machine/${topicId}/signals?as_of=${selectedDate}`
      );
      setSignals(resp);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load signals");
    } finally {
      setSignalsLoading(false);
    }
  };

  const metricsBySource = useMemo(() => {
    if (!signals) return {};
    const grouped: Record<string, Record<string, MetricSeries>> = {};
    signals.metrics.forEach((row: MetricPoint) => {
      if (!grouped[row.source]) grouped[row.source] = {};
      if (!grouped[row.source][row.metric_name]) {
        grouped[row.source][row.metric_name] = { metricName: row.metric_name, labels: [], values: [] };
      }
      grouped[row.source][row.metric_name].labels.push(row.snapshot_date);
      grouped[row.source][row.metric_name].values.push(
        row.metric_value === null ? null : Number(row.metric_value)
      );
    });
    return grouped;
  }, [signals]);

  const pickSeries = (source: string, prefs: readonly string[]) => {
    const byMetric = metricsBySource[source];
    if (!byMetric) return null;
    for (const pref of prefs) {
      if (byMetric[pref]) return byMetric[pref];
    }
    return Object.values(byMetric)[0] ?? null;
  };

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Time Machine</p>
          <h1>Historical Discovery Replay</h1>
          <p className="subtitle">Pick a Kindle category and date to replay spike detection as if it were that day.</p>
        </div>
      </header>

      {error && (
        <div className="callout error">
          <strong>Error.</strong> <span>{error}</span>
        </div>
      )}

      {/* Step 1: Category + Date */}
      <div className="card">
        <h3>1. Select category and date</h3>
        <div style={{ display: "flex", gap: "1rem", alignItems: "flex-end", flexWrap: "wrap" }}>
          <div>
            <label className="muted" style={{ display: "block", marginBottom: "0.25rem", fontSize: "0.85rem" }}>Kindle Category</label>
            <select
              value={selectedCatId ?? ""}
              onChange={handleCategoryChange}
              style={{ padding: "0.5rem", minWidth: "280px" }}
            >
              <option value="">-- Select a category --</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {catLabel(c)} ({c.books_tracked} books, {c.min_date.slice(0, 4)}--{c.max_date.slice(0, 4)})
                </option>
              ))}
            </select>
          </div>

          {dateRange && dateRange.date_range.min && (
            <div>
              <label className="muted" style={{ display: "block", marginBottom: "0.25rem", fontSize: "0.85rem" }}>Date</label>
              <input
                type="date"
                value={selectedDate}
                onChange={(e) => setSelectedDate(e.target.value)}
                min={dateRange.date_range.min ?? undefined}
                max={dateRange.date_range.max ?? undefined}
                style={{ padding: "0.5rem" }}
              />
            </div>
          )}
        </div>

        {dateRange && dateRange.notable_dates.length > 0 && (
          <div style={{ marginTop: "0.75rem" }}>
            <span className="muted" style={{ fontSize: "0.85rem" }}>Notable dates: </span>
            <div className="pill-row" style={{ marginTop: "0.25rem" }}>
              {dateRange.notable_dates.map((nd, i) => (
                <button
                  key={i}
                  className="chip"
                  onClick={() => setSelectedDate(nd.date)}
                  style={{ cursor: "pointer", border: "none", background: selectedDate === nd.date ? "#4285F4" : undefined, color: selectedDate === nd.date ? "#fff" : undefined }}
                >
                  {nd.label}
                </button>
              ))}
            </div>
          </div>
        )}

        {dateRange && !dateRange.date_range.min && (
          <p className="muted" style={{ marginTop: "0.5rem" }}>No BSR data available for this category.</p>
        )}
      </div>

      {/* Step 2: Detected Spikes */}
      {detecting && <p className="muted">Running spike detection...</p>}

      {!detecting && selectedDate && alerts.length === 0 && selectedCatId && (
        <div className="card">
          <h3>2. BSR Spikes</h3>
          <p className="muted">No spikes detected as of {selectedDate}. Try a different date.</p>
        </div>
      )}

      {alerts.length > 0 && (
        <div className="card">
          <h3>2. BSR Spikes ({alerts.length} detected as of {selectedDate})</h3>
          <div className="alert-list">
            {alerts.map((alert) => {
              const isExpanded = expandedAsin === alert.asin;
              const displayTitle = alert.author ? `${alert.title} -- ${alert.author}` : alert.title;
              return (
                <div key={alert.asin} className="alert-card-block">
                  <div className="row-between">
                    <div>
                      <h4>{displayTitle}</h4>
                      <p className="muted">
                        {alert.category_name} | {alert.spike_type === "promo" ? "Promo" : "Organic"}
                      </p>
                    </div>
                    <div className="metrics-inline">
                      <div>
                        <span>BSR now</span>
                        <strong>#{alert.bsr_current.toLocaleString()}</strong>
                      </div>
                      <div>
                        <span>30d avg</span>
                        <strong>#{Math.round(alert.bsr_30d_avg).toLocaleString()}</strong>
                      </div>
                      <div>
                        <span>Improvement</span>
                        <strong>{(alert.bsr_improvement * 100).toFixed(0)}%</strong>
                      </div>
                    </div>
                  </div>

                  <div className="button-row">
                    <button className="button ghost" onClick={() => setExpandedAsin(isExpanded ? null : alert.asin)}>
                      {isExpanded ? "Hide spike" : "View spike"}
                    </button>
                    {alert.topic_id && (
                      <button
                        className="button"
                        onClick={() => handleInvestigate(alert.topic_id!)}
                        disabled={signalsLoading && investigatingTopicId === alert.topic_id}
                      >
                        {signalsLoading && investigatingTopicId === alert.topic_id ? "Loading..." : "Investigate signals"}
                      </button>
                    )}
                    {!alert.topic_id && (
                      <span className="chip muted">No linked topic</span>
                    )}
                  </div>

                  {isExpanded && bsrTimeline.length > 1 && (
                    <div className="details-block">
                      <div className="card inner">
                        <strong>BSR Timeline (90 days)</strong>
                        <ChartBoundary>
                          <LineChart
                            labels={bsrTimeline.map((p) => p.snapshot_date)}
                            series={[{ label: "BSR", data: bsrTimeline.map((p) => p.bsr), borderColor: "#FF9900" }]}
                            height={220}
                            yReverse
                            yLog
                          />
                        </ChartBoundary>
                      </div>
                    </div>
                  )}
                  {isExpanded && bsrTimeline.length <= 1 && (
                    <p className="muted">Loading BSR timeline...</p>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Step 3: Corroborating Signals */}
      {signalsLoading && <p className="muted">Loading corroborating signals...</p>}

      {signals && (
        <div className="card">
          <h3>3. Corroborating Signals</h3>

          <div style={{ display: "flex", gap: "1rem", marginBottom: "1rem", flexWrap: "wrap" }}>
            <div className="metric-card">
              <span>Composite Score</span>
              <strong>{signals.composite.composite_score.toFixed(1)}</strong>
            </div>
            <div className="metric-card">
              <span>Platforms Active</span>
              <strong>{signals.composite.platform_count}</strong>
            </div>
            <div className="metric-card">
              <span>Breadth Score</span>
              <strong>{signals.composite.platform_breadth_score.toFixed(1)}</strong>
            </div>
          </div>

          {Object.keys(signals.velocities).length > 0 && (
            <div style={{ marginBottom: "1rem" }}>
              <h4>Velocity Scores</h4>
              <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap" }}>
                {Object.entries(signals.velocities).map(([source, data]) => (
                  <div key={source} className="metric-card">
                    <span>{source.replace(/_/g, " ")}</span>
                    <strong>{(data._max ?? 0).toFixed(0)} / 100</strong>
                    <p className="muted">{data._count ?? 0} metric(s)</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="grid grid-2">
            {SOURCES.map((source) => {
              const series = pickSeries(source.id, source.prefs);
              if (!series || series.labels.length < 2) {
                return (
                  <div key={source.id} className="card inner">
                    <strong>{source.label}</strong>
                    <p className="muted">No trend data for this period.</p>
                  </div>
                );
              }
              return (
                <div key={source.id} className="card inner">
                  <strong>{source.label}</strong>
                  <ChartBoundary>
                    <LineChart
                      labels={series.labels}
                      series={[{
                        label: series.metricName.replace(/_/g, " "),
                        data: series.values,
                        borderColor: source.color,
                      }]}
                      height={240}
                    />
                  </ChartBoundary>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}
