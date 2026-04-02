import { useEffect, useMemo, useState } from "react";

import { getJson } from "../lib/api";
import CheckboxField from "../components/CheckboxField";
import PageHeader from "../components/PageHeader";
import LineChart from "../components/LineChart";
import {
  type SummaryRow,
  CATEGORY_COLORS,
  dedupeCategories,
  filterZoom,
  buildPeriodStats,
  buildMultiples,
  buildSummaryRow,
  categoryLabels,
  alignSeries,
} from "../lib/backtestMath";

type BacktestTopic = {
  topic_id: number;
  name: string;
  genre: string;
  inflection: string;
  inflection_date: string;
  start_date?: string;
};

type BacktestData = {
  meta: BacktestTopic;
  series: Record<string, Array<Record<string, any>>>;
  kindle_categories: Array<Record<string, any>>;
  goodreads_stats: Record<string, number>;
};

export default function Backtests() {
  const [topics, setTopics] = useState<BacktestTopic[]>([]);
  const [summary, setSummary] = useState<SummaryRow[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getJson<{ items: BacktestTopic[] }>("/api/backtests/topics")
      .then((resp) => setTopics(resp.items))
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load backtest topics"));
  }, []);

  useEffect(() => {
    if (!topics.length) return;
    const load = async () => {
      try {
        const results = await Promise.allSettled(
          topics.map((topic) => getJson<BacktestData>(`/api/backtests/${topic.topic_id}`))
        );
        const rows: SummaryRow[] = [];
        for (const result of results) {
          if (result.status === "fulfilled") rows.push(buildSummaryRow(result.value));
        }
        setSummary(rows);
        const failures = results.filter((r) => r.status === "rejected");
        if (failures.length > 0) {
          setError(`Failed to load ${failures.length} of ${topics.length} backtests`);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load backtest summaries");
      }
    };
    load();
  }, [topics]);

  return (
    <section className="page">
      <PageHeader
        eyebrow="Backtests"
        title="Backtest Results"
        subtitle="Historical validation across 12 book-to-screen adaptations: did organic interest accelerate before the adaptation was announced?"
      />

      {error && (
        <div className="callout error">
          <strong>Error loading backtests.</strong>
          <span>{error}</span>
        </div>
      )}

      <details className="card">
        <summary>How it works</summary>
        <div className="section">
          <p>
            For each IP, we measure up to eight independent signals over time: Dedicated subreddit activity, broader
            Reddit mentions, Google Trends, Wikipedia page views, AO3 fanfiction, Goodreads reviews, Kindle BSR, and
            Tumblr fandom activity.
          </p>
          <p className="muted">
            The combined panel overlays all available signals as multiples of their early baseline, showing
            cross-platform confirmation of when organic interest accelerated.
          </p>
        </div>
      </details>

      {topics.map((topic) => (
        <BacktestTopicCard key={topic.topic_id} topic={topic} />
      ))}

      <div className="card">
        <h3>Cross-Topic Summary</h3>
        {summary.length > 0 ? (
          <div className="table">
            <div className="table-row table-head">
              {Object.keys(summary[0]).map((col) => (
                <span key={col}>{col}</span>
              ))}
            </div>
            {summary.map((row) => (
              <div key={row.Topic} className="table-row">
                {Object.keys(row).map((col) => (
                  <span key={`${row.Topic}-${col}`}>{(row as any)[col]}</span>
                ))}
              </div>
            ))}
          </div>
        ) : (
          <p className="muted">Loading summary...</p>
        )}
      </div>

      <div className="card">
        <h3>Findings</h3>
        <ul>
          <li>All IPs show elevated organic interest before their inflection point across multiple signals.</li>
          <li>Cross-platform confirmation strengthens the signal (Reddit + Google + Wikipedia + AO3 together).</li>
          <li>Dedicated subreddit activity is the earliest, most specific fandom signal.</li>
          <li>Broader mentions show mainstream genre discussion emerging later but still pre-inflection.</li>
          <li>Goodreads review velocity is an early indicator for book-based IPs.</li>
        </ul>
      </div>

      <div className="card">
        <h3>Data Sources</h3>
        <ul>
          <li>Reddit data via Arctic Shift dumps and search API.</li>
          <li>Google Trends via SerpAPI (weekly resolution).</li>
          <li>Wikipedia page views via Wikimedia REST API (daily).</li>
          <li>AO3 fanfiction counts via works search (monthly).</li>
          <li>Goodreads review timeline via sampled text reviews (monthly).</li>
          <li>Kindle BSR via Keepa API (daily, log scale, inverted).</li>
          <li>Tumblr fandom tag activity via Tumblr API v2.</li>
        </ul>
      </div>
    </section>
  );
}

function BacktestTopicCard({ topic }: { topic: BacktestTopic }) {
  const [data, setData] = useState<BacktestData | null>(null);
  const [open, setOpen] = useState(false);
  const [zoomed, setZoomed] = useState(false);
  const [categorySeries, setCategorySeries] = useState<Record<string, Array<Record<string, any>>>>({});
  const categoryLabelList = useMemo(() => categoryLabels(categorySeries), [categorySeries]);

  useEffect(() => {
    if (!open || data) return;
    getJson<BacktestData>(`/api/backtests/${topic.topic_id}`).then(setData);
  }, [open, data, topic.topic_id]);

  useEffect(() => {
    if (!data?.kindle_categories?.length) return;
    const deduped = dedupeCategories(data.kindle_categories);
    const top = deduped
      .filter((c) => Number(c.n) >= 50 && c.cat_name && !c.cat_name.startsWith("cat_"))
      .slice(0, 6);
    const load = async () => {
      const entries: Record<string, Array<Record<string, any>>> = {};
      for (const cat of top) {
        const resp = await getJson<{ items: Array<Record<string, any>> }>(
          `/api/backtests/${topic.topic_id}/kindle-category?cat_id=${cat.cat_id}`
        );
        entries[cat.cat_name] = resp.items;
      }
      setCategorySeries(entries);
    };
    load();
  }, [data, topic.topic_id]);

  const series = data?.series ?? {};
  const inflection = data?.meta.inflection_date ?? topic.inflection_date;
  const startDate = data?.meta.start_date ?? topic.start_date;

  const processed = useMemo(() => {
    if (!data) return null;
    const result: Record<string, Array<Record<string, any>>> = {};
    Object.entries(series).forEach(([key, rows]) => {
      let filtered = rows;
      if (startDate) {
        filtered = filtered.filter((row) => new Date(row.snapshot_date) >= new Date(startDate));
      }
      if (zoomed) {
        filtered = filterZoom(filtered, inflection);
      }
      result[key] = filtered;
    });
    return result;
  }, [data, series, startDate, zoomed, inflection]);

  if (!data) {
    return (
      <details className="card" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
        <summary>
          <strong>{topic.name}</strong> · {topic.genre} · {topic.inflection} ({topic.inflection_date})
        </summary>
        <p className="muted">Loading backtest data...</p>
      </details>
    );
  }

  const stats = buildPeriodStats(processed, inflection);
  const multiples = buildMultiples(processed, inflection);

  return (
    <details className="card" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>
        <strong>{topic.name}</strong> · {topic.genre} · {topic.inflection} ({topic.inflection_date})
      </summary>

      <div className="section">
        {Object.keys(data.goodreads_stats).length > 0 && (
          <div className="grid grid-3">
            {Object.entries(data.goodreads_stats).map(([key, value]) => (
              <div key={key} className="metric-card">
                <span>{key.replace("_", " ")}</span>
                <strong>{value === null || value === undefined ? "-" : Math.round(Number(value))}</strong>
              </div>
            ))}
          </div>
        )}

        {stats.length > 0 && (
          <div className="card inner">
            <strong>Period stats</strong>
            <div className="table">
              <div className="table-row table-head">
                {Object.keys(stats[0]).map((col) => (
                  <span key={col}>{col}</span>
                ))}
              </div>
              {stats.map((row, idx) => (
                <div key={`${topic.topic_id}-${idx}`} className="table-row">
                  {Object.keys(row).map((col) => (
                    <span key={`${topic.topic_id}-${idx}-${col}`}>{(row as any)[col]}</span>
                  ))}
                </div>
              ))}
            </div>
          </div>
        )}

        <CheckboxField
          className="toggle"
          checked={zoomed}
          onChange={(e) => setZoomed(e.target.checked)}
        >
          Zoom to inflection period
        </CheckboxField>

        <SignalChart title="Reddit (Dedicated)" series={processed?.dedicated} valueKey="posts_per_day" color="#2ecc71" />
        <SignalChart title="Reddit (Broader)" series={processed?.broader} valueKey="posts_per_day" color="#9b59b6" />
        <SignalChart title="Google Trends" series={processed?.google_trends} valueKey="interest" color="#e67e22" />
        <SignalChart title="Wikipedia" series={processed?.wikipedia} valueKey="views" color="#3498db" />
        <SignalChart title="AO3" series={processed?.ao3} valueKey="new_works" color="#e91e63" />
        <SignalChart title="Goodreads" series={processed?.goodreads} valueKey="reviews" color="#8B4513" />
        <SignalChart title="Tumblr" series={processed?.tumblr} valueKey="posts" color="#36465D" />
        <SignalChart title="Kindle BSR" series={processed?.kindle} valueKey="best_bsr" color="#FF9900" reverse log />

        {multiples && (
          <div className="card inner">
            <strong>Multiples vs baseline</strong>
            <LineChart
              labels={multiples.labels}
              series={multiples.series}
              height={280}
            />
          </div>
        )}

        {Object.keys(categorySeries).length > 0 && (
          <div className="card inner">
            <strong>Kindle BSR by Category</strong>
            <LineChart
              labels={categoryLabelList}
              series={Object.entries(categorySeries).map(([name, rows], idx) => ({
                label: name,
                data: alignSeries(categoryLabelList, rows, "best_bsr"),
                borderColor: CATEGORY_COLORS[idx % CATEGORY_COLORS.length],
                pointRadius: 0,
              }))}
              height={300}
              yReverse
              yLog
            />
          </div>
        )}
      </div>
    </details>
  );
}

function SignalChart({
  title,
  series,
  valueKey,
  color,
  reverse,
  log,
}: {
  title: string;
  series?: Array<Record<string, any>>;
  valueKey: string;
  color: string;
  reverse?: boolean;
  log?: boolean;
}) {
  if (!series || series.length < 2) {
    return (
      <div className="card inner">
        <strong>{title}</strong>
        <p className="muted">No data available.</p>
      </div>
    );
  }

  const labels = series.map((row) => row.snapshot_date);
  const values = series.map((row) => (row[valueKey] === null || row[valueKey] === undefined ? null : Number(row[valueKey])));

  return (
    <div className="card inner">
      <strong>{title}</strong>
      <LineChart labels={labels} series={[{ label: title, data: values, borderColor: color }]} height={240} yReverse={reverse} yLog={log} />
    </div>
  );
}
