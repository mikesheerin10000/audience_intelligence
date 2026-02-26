import { useEffect, useState } from "react";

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

export default function Backtests() {
  const [topics, setTopics] = useState<BacktestTopic[]>([]);

  useEffect(() => {
    getJson<{ items: BacktestTopic[] }>("/api/backtests/topics").then((resp) => setTopics(resp.items));
  }, []);

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Backtests</p>
          <h1>Replay historical breakouts</h1>
          <p className="subtitle">Validate signal strength with full-history Reddit, Google Trends, and Kindle backfills.</p>
        </div>
      </header>

      {topics.map((topic) => (
        <BacktestTopicCard key={topic.topic_id} topic={topic} />
      ))}
    </section>
  );
}

function BacktestTopicCard({ topic }: { topic: BacktestTopic }) {
  const [data, setData] = useState<BacktestData | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open || data) return;
    getJson<BacktestData>(`/api/backtests/${topic.topic_id}`).then(setData);
  }, [open, data, topic.topic_id]);

  return (
    <details className="card" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>
        <strong>{topic.name}</strong> · {topic.genre} · {topic.inflection} ({topic.inflection_date})
      </summary>
      {!data ? (
        <p className="muted">Loading backtest data...</p>
      ) : (
        <div className="section">
          <SignalChart title="Reddit (Broader)" series={data.series.broader} valueKey="posts_per_day" color="#9b59b6" />
          <SignalChart title="Reddit (Dedicated)" series={data.series.dedicated} valueKey="posts_per_day" color="#2ecc71" />
          <SignalChart title="Google Trends" series={data.series.google_trends} valueKey="interest" color="#e67e22" />
          <SignalChart title="Wikipedia" series={data.series.wikipedia} valueKey="views" color="#3498db" />
          <SignalChart title="AO3" series={data.series.ao3} valueKey="new_works" color="#e91e63" />
          <SignalChart title="Goodreads" series={data.series.goodreads} valueKey="reviews" color="#8B4513" />
          <SignalChart title="Tumblr" series={data.series.tumblr} valueKey="posts" color="#36465D" />
          <SignalChart title="Kindle BSR" series={data.series.kindle} valueKey="best_bsr" color="#FF9900" reverse log />

          {Object.keys(data.goodreads_stats).length > 0 && (
            <div className="card inner">
              <strong>Goodreads Stats</strong>
              <div className="grid grid-3">
                {Object.entries(data.goodreads_stats).map(([key, value]) => (
                  <div key={key} className="metric-card">
                    <span>{key.replace("_", " ")}</span>
                    <strong>{value === null || value === undefined ? "-" : Math.round(Number(value))}</strong>
                  </div>
                ))}
              </div>
            </div>
          )}

          {data.kindle_categories.length > 0 && (
            <div className="card inner">
              <strong>Kindle categories</strong>
              <ul>
                {data.kindle_categories.slice(0, 10).map((cat) => (
                  <li key={cat.cat_id}>{cat.cat_name}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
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
  series: Array<Record<string, any>>;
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
      <LineChart
        labels={labels}
        series={[{ label: title, data: values, borderColor: color }]}
        height={240}
        yReverse={reverse}
        yLog={log}
      />
    </div>
  );
}
