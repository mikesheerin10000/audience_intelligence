export type SummaryRow = {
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

export const PERIOD_BUCKETS = [
  { lo: 360, hi: null, label: ">12mo before" },
  { lo: 180, hi: 360, label: "6-12mo before" },
  { lo: 90, hi: 180, label: "3-6mo before" },
  { lo: 0, hi: 90, label: "0-3mo before" },
  { lo: -90, hi: 0, label: "0-3mo after" },
  { lo: null, hi: -90, label: "3mo+ after" },
] as const;

export const CATEGORY_COLORS = [
  "#FF9900", "#2ecc71", "#3498db", "#e91e63", "#9b59b6", "#1abc9c",
  "#e67e22", "#c0392b", "#2980b9", "#8e44ad", "#16a085", "#d35400",
];

export function mean(values: number[]) {
  if (!values.length) return 0;
  return values.reduce((sum, val) => sum + val, 0) / values.length;
}

export function quantile(values: number[], q: number) {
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

export function round(value: number) {
  if (value >= 100) return Math.round(value);
  return Math.round(value * 100) / 100;
}

export function dedupeCategories(categories: Array<Record<string, any>>) {
  const map: Record<string, Record<string, any>> = {};
  categories.forEach((cat) => {
    const name = cat.cat_name;
    if (!map[name] || Number(cat.n) > Number(map[name].n)) {
      map[name] = cat;
    }
  });
  return Object.values(map).sort((a, b) => Number(b.n) - Number(a.n));
}

export function filterZoom(series: Array<Record<string, any>>, inflectionDate: string) {
  const inf = new Date(inflectionDate);
  const start = new Date(inf.getTime() - 540 * 24 * 60 * 60 * 1000);
  const end = new Date(inf.getTime() + 180 * 24 * 60 * 60 * 1000);
  return series.filter((row) => {
    const d = new Date(row.snapshot_date);
    return d >= start && d <= end;
  });
}

export function computeBaseline(series: Array<Record<string, any>>, valueKey: string, inflectionDate: string, invert?: boolean) {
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

export function buildPeriodStats(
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

export function buildMultiples(series: Record<string, Array<Record<string, any>>> | null, inflectionDate: string) {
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

export function buildSummaryRow(data: { meta: any; series: Record<string, Array<Record<string, any>>>; goodreads_stats: Record<string, number> }): SummaryRow {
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

  return {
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
}

export function categoryLabels(seriesMap: Record<string, Array<Record<string, any>>>) {
  const labels = new Set<string>();
  Object.values(seriesMap).forEach((rows) => rows.forEach((row) => labels.add(row.snapshot_date)));
  return Array.from(labels).sort();
}

export function alignSeries(labels: string[], rows: Array<Record<string, any>>, key: string) {
  const map = new Map<string, number | null>();
  rows.forEach((row) => map.set(row.snapshot_date, row[key] ?? null));
  return labels.map((label) => map.get(label) ?? null);
}
