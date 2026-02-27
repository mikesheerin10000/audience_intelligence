import { useEffect, useMemo, useState } from "react";

import { getJson } from "../lib/api";
import LineChart from "../components/LineChart";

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

type SummaryRow = {
  Topic: string;
  "Data From": string;
  "Dedicated Peak": string;
  "Broader Peak": string;
  "Google Peak": string;
  "Wiki Peak": string;
  "AO3 Peak": string;
  "GR Peak": string;
  "Kindle BSR Peak": string;
  "Tumblr Peak": string;
  "GR Ratings": string;
  Inflection: string;
};

const PERIOD_BUCKETS = [
  { lo: 360, hi: null, label: ">12mo before" },
  { lo: 180, hi: 360, label: "6-12mo before" },
  { lo: 90, hi: 180, label: "3-6mo before" },
  { lo: 0, hi: 90, label: "0-3mo before" },
  { lo: -90, hi: 0, label: "0-3mo after" },
  { lo: null, hi: -90, label: "3mo+ after" },
];

const CATEGORY_COLORS = [
  "#FF9900", "#2ecc71", "#3498db", "#e91e63", "#9b59b6", "#1abc9c",
  "#e67e22", "#c0392b", "#2980b9", "#8e44ad", "#16a085", "#d35400",
];

export default function Backtests() {
  const [topics, setTopics] = useState<BacktestTopic[]>([]);
  const [summary, setSummary] = useState<SummaryRow[]>([]);

  useEffect(() => {
    getJson<{ items: BacktestTopic[] }>("/api/backtests/topics").then((resp) => setTopics(resp.items));
  }, []);

  useEffect(() => {
    if (!topics.length) return;
    const load = async () => {
      const rows: SummaryRow[] = [];
      for (const topic of topics) {
        const data = await getJson<BacktestData>(`/api/backtests/${topic.topic_id}`);
        rows.push(buildSummaryRow(data));
      }
      setSummary(rows);
    };
    load();
  }, [topics]);

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Backtests</p>
          <h1>Backtest Results</h1>
          <p className="subtitle">
            Historical validation across 12 book-to-screen adaptations: did organic interest accelerate before
            the adaptation was announced?
          </p>
        </div>
      </header>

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

        <label className="toggle">
          <input type="checkbox" checked={zoomed} onChange={(e) => setZoomed(e.target.checked)} />
          Zoom to inflection period
        </label>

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

function dedupeCategories(categories: Array<Record<string, any>>) {
  const map: Record<string, Record<string, any>> = {};
  categories.forEach((cat) => {
    const name = cat.cat_name;
    if (!map[name] || Number(cat.n) > Number(map[name].n)) {
      map[name] = cat;
    }
  });
  return Object.values(map).sort((a, b) => Number(b.n) - Number(a.n));
}

function filterZoom(series: Array<Record<string, any>>, inflectionDate: string) {
  const inf = new Date(inflectionDate);
  const start = new Date(inf.getTime() - 540 * 24 * 60 * 60 * 1000);
  const end = new Date(inf.getTime() + 180 * 24 * 60 * 60 * 1000);
  return series.filter((row) => {
    const d = new Date(row.snapshot_date);
    return d >= start && d <= end;
  });
}

function buildPeriodStats(
  series: Record<string, Array<Record<string, any>>> | null,
  inflectionDate: string
) {
  if (!series) return [];
  const datasets: Array<{ label: string; key: string; valueKey: string }> = [];
  if (series.dedicated?.length) datasets.push({ label: "Ded. Posts/Day", key: "dedicated", valueKey: "posts_per_day" });
  if (series.broader?.length) datasets.push({ label: "Broader Posts/Day", key: "broader", valueKey: "posts_per_day" });
  if (series.google_trends?.length) datasets.push({ label: "Google Interest", key: "google_trends", valueKey: "interest" });
  if (series.wikipedia?.length) datasets.push({ label: "Wiki Views/Day", key: "wikipedia", valueKey: "views" });
  if (series.ao3?.length) datasets.push({ label: "AO3 Works/Mo", key: "ao3", valueKey: "new_works" });
  if (series.goodreads?.length) datasets.push({ label: "GR Reviews/Mo", key: "goodreads", valueKey: "reviews" });
  if (series.kindle?.length) datasets.push({ label: "Kindle Best BSR", key: "kindle", valueKey: "best_bsr" });
  if (series.tumblr?.length) datasets.push({ label: "Tumblr Posts/Day", key: "tumblr", valueKey: "posts" });

  const inf = new Date(inflectionDate);
  const rows: any[] = [];

  PERIOD_BUCKETS.forEach((bucket) => {
    const row: any = { Period: bucket.label };
    let hasData = false;
    datasets.forEach((dataset) => {
      const data = series[dataset.key] ?? [];
      const vals = data
        .filter((r) => {
          const d = new Date(r.snapshot_date);
          if (bucket.lo !== null && bucket.hi !== null) {
            const hiDate = new Date(inf.getTime() - bucket.lo * 24 * 60 * 60 * 1000);
            const loDate = new Date(inf.getTime() - bucket.hi * 24 * 60 * 60 * 1000);
            return d >= loDate && d < hiDate;
          }
          if (bucket.hi === null && bucket.lo !== null) {
            const cutoff = new Date(inf.getTime() - bucket.lo * 24 * 60 * 60 * 1000);
            return d < cutoff;
          }
          if (bucket.lo === null && bucket.hi !== null) {
            const cutoff = new Date(inf.getTime() - Math.abs(bucket.hi) * 24 * 60 * 60 * 1000);
            return d >= cutoff;
          }
          return false;
        })
        .map((r) => Number(r[dataset.valueKey] ?? 0))
        .filter((v) => !Number.isNaN(v));

      if (vals.length) {
        row[dataset.label] = round(mean(vals));
        hasData = true;
      } else {
        row[dataset.label] = null;
      }
    });
    if (hasData) rows.push(row);
  });

  if (!rows.length) return [];

  const baseRow = rows.find((r) => r.Period === ">12mo before") ?? rows[0];
  datasets.forEach((dataset) => {
    const base = baseRow[dataset.label];
    const vsKey = `${dataset.label.split(" ")[0]} vs Base`;
    const vs = rows.map((row) => {
      const val = row[dataset.label];
      if (val !== null && base && base > 0) return `${(val / base).toFixed(1)}x`;
      return "--";
    });
    if (vs.some((v) => v !== "--")) {
      rows.forEach((row, idx) => {
        row[vsKey] = vs[idx];
      });
    }
  });

  return rows;
}

function buildMultiples(series: Record<string, Array<Record<string, any>>> | null, inflectionDate: string) {
  if (!series) return null;

  const entries: Array<{ label: string; values: Record<string, number>; color: string }> = [];

  const addSeries = (key: string, valueKey: string, label: string, color: string, invert?: boolean) => {
    const data = series[key];
    if (!data || !data.length) return;
    const baseline = computeBaseline(data, valueKey, inflectionDate, invert);
    if (!baseline || baseline <= 0) return;
    const values: Record<string, number> = {};
    data.forEach((row) => {
      const val = Number(row[valueKey] ?? 0);
      values[row.snapshot_date] = invert ? baseline / Math.max(val, 1) : val / baseline;
    });
    entries.push({ label, values, color });
  };

  addSeries("dedicated", "posts_per_day", "Dedicated multiple", "#2ecc71");
  addSeries("broader", "posts_per_day", "Broader multiple", "#9b59b6");
  addSeries("google_trends", "interest", "Google multiple", "#e67e22");
  addSeries("wikipedia", "views", "Wikipedia multiple", "#3498db");
  addSeries("ao3", "new_works", "AO3 multiple", "#e91e63");
  addSeries("goodreads", "reviews", "Goodreads multiple", "#8B4513");
  addSeries("kindle", "best_bsr", "Kindle BSR multiple", "#FF9900", true);
  addSeries("tumblr", "posts", "Tumblr multiple", "#36465D");

  if (!entries.length) return null;

  const labels = Array.from(
    new Set(entries.flatMap((entry) => Object.keys(entry.values)))
  ).sort();

  return {
    labels,
    series: entries.map((entry) => ({
      label: entry.label,
      data: labels.map((label) => entry.values[label] ?? null),
      borderColor: entry.color,
    })),
  };
}

function computeBaseline(series: Array<Record<string, any>>, valueKey: string, inflectionDate: string, invert?: boolean) {
  if (!series.length) return 0;
  const inf = new Date(inflectionDate);
  const early = series.filter((row) => new Date(row.snapshot_date) < new Date(inf.getTime() - 360 * 24 * 60 * 60 * 1000));
  const pre = series.filter((row) => new Date(row.snapshot_date) < new Date(inf.getTime() - 90 * 24 * 60 * 60 * 1000));

  const extract = (rows: Array<Record<string, any>>) =>
    rows.map((r) => Number(r[valueKey] ?? 0)).filter((v) => !Number.isNaN(v));

  if (early.length >= 30) return mean(extract(early));
  if (pre.length >= 30) return quantile(extract(pre), 0.25);
  return quantile(extract(series), 0.1);
}

function buildSummaryRow(data: BacktestData): SummaryRow {
  const meta = data.meta;
  const series = data.series;
  const inf = new Date(meta.inflection_date);

  const peakMultiple = (rows: Array<Record<string, any>>, key: string) => {
    if (!rows.length) return "--";
    const baseline = computeBaseline(rows, key, meta.inflection_date);
    if (!baseline || baseline <= 0) return "--";
    const pre = rows.filter((r) => new Date(r.snapshot_date) < inf);
    if (!pre.length) return "--";
    const maxVal = Math.max(...pre.map((r) => Number(r[key] ?? 0)));
    return `${Math.round(maxVal / baseline)}x`;
  };

  const bsrPeakMultiple = (rows: Array<Record<string, any>>) => {
    if (!rows.length) return "--";
    const baseline = computeBaseline(rows, "best_bsr", meta.inflection_date, true);
    if (!baseline || baseline <= 0) return "--";
    const pre = rows.filter((r) => new Date(r.snapshot_date) < inf);
    if (!pre.length) return "--";
    const best = Math.min(...pre.map((r) => Number(r.best_bsr ?? Infinity)));
    if (!best || best <= 0) return "--";
    return `${Math.round(baseline / best)}x`;
  };

  const dataStarts = [
    series.dedicated?.[0]?.snapshot_date,
    series.broader?.[0]?.snapshot_date,
    series.wikipedia?.[0]?.snapshot_date,
    series.ao3?.[0]?.snapshot_date,
    series.kindle?.[0]?.snapshot_date,
  ].filter(Boolean) as string[];

  const row: SummaryRow = {
    Topic: meta.name,
    "Data From": dataStarts.length ? dataStarts.sort()[0] : "--",
    "Dedicated Peak": peakMultiple(series.dedicated ?? [], "posts_per_day"),
    "Broader Peak": peakMultiple(series.broader ?? [], "posts_per_day"),
    "Google Peak": peakMultiple(series.google_trends ?? [], "interest"),
    "Wiki Peak": peakMultiple(series.wikipedia ?? [], "views"),
    "AO3 Peak": peakMultiple(series.ao3 ?? [], "new_works"),
    "GR Peak": peakMultiple(series.goodreads ?? [], "reviews"),
    "Kindle BSR Peak": bsrPeakMultiple(series.kindle ?? []),
    "Tumblr Peak": peakMultiple(series.tumblr ?? [], "posts"),
    "GR Ratings": data.goodreads_stats?.total_ratings ? Number(data.goodreads_stats.total_ratings).toLocaleString() : "--",
    Inflection: meta.inflection,
  };

  return row;
}

function mean(values: number[]) {
  if (!values.length) return 0;
  return values.reduce((sum, val) => sum + val, 0) / values.length;
}

function quantile(values: number[], q: number) {
  if (!values.length) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const pos = (sorted.length - 1) * q;
  const base = Math.floor(pos);
  const rest = pos - base;
  if (sorted[base + 1] !== undefined) {
    return sorted[base] + rest * (sorted[base + 1] - sorted[base]);
  }
  return sorted[base];
}

function round(value: number) {
  if (value >= 100) return Math.round(value);
  return Math.round(value * 100) / 100;
}

function categoryLabels(seriesMap: Record<string, Array<Record<string, any>>>) {
  const labels = new Set<string>();
  Object.values(seriesMap).forEach((rows) => rows.forEach((row) => labels.add(row.snapshot_date)));
  return Array.from(labels).sort();
}

function alignSeries(labels: string[], rows: Array<Record<string, any>>, key: string) {
  const map = new Map<string, number | null>();
  rows.forEach((row) => map.set(row.snapshot_date, row[key] ?? null));
  return labels.map((label) => map.get(label) ?? null);
}
