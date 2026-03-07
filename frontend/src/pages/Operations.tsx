import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import type { DiscoveryConfig, JobStartResponse, KindleCategory, Topic } from "../lib/types";
import JobConsole from "../components/JobConsole";

const STANDARD_SOURCES = ["wikipedia", "ao3", "goodreads", "tumblr", "youtube", "keepa"] as const;
const VALID_TABS = ["pipeline", "backfills"] as const;
type Tab = (typeof VALID_TABS)[number];

export default function Operations() {
  const [searchParams, setSearchParams] = useSearchParams();
  const tabParam = searchParams.get("tab") as Tab | null;
  const initialTab = tabParam && VALID_TABS.includes(tabParam) ? tabParam : "pipeline";
  const [tab, setTab] = useState<Tab>(initialTab);

  useEffect(() => {
    if (searchParams.has("tab")) {
      setSearchParams({}, { replace: true });
    }
  }, [searchParams, setSearchParams]);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [categories, setCategories] = useState<KindleCategory[]>([]);
  const [config, setConfig] = useState<DiscoveryConfig | null>(null);
  const [missingKeys, setMissingKeys] = useState<string[]>([]);
  const [jobId, setJobId] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [runDate, setRunDate] = useState(() => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  });
  const [backfillScope, setBackfillScope] = useState<"all" | "single">("all");
  const [selectedTopicId, setSelectedTopicId] = useState<number | null>(null);
  const [gtKeywords, setGtKeywords] = useState("");
  const [rdKeywords, setRdKeywords] = useState("");
  const [rdSubs, setRdSubs] = useState("");
  const [scanMode, setScanMode] = useState<"all" | "single">("all");
  const [scanCatId, setScanCatId] = useState<number | null>(null);
  const [scanTopN, setScanTopN] = useState(50);

  useEffect(() => {
    getJson<{ items: Topic[] }>("/api/topics/active-list?kindle_only=false").then((resp) => setTopics(resp.items)).catch(() => null);
    getJson<{ items: KindleCategory[] }>("/api/kindle/categories/tracked").then((resp) => {
      setCategories(resp.items);
    }).catch(() => null);
    getJson<DiscoveryConfig>("/api/config/discovery").then(setConfig).catch(() => null);
    getJson<{ missing: string[] }>("/api/system/api-keys").then((resp) => setMissingKeys(resp.missing)).catch(() => null);
  }, [jobId, refreshKey]);

  useEffect(() => {
    if (!selectedTopicId && topics.length) {
      setSelectedTopicId(topics[0].id);
    }
  }, [topics, selectedTopicId]);

  const topicOptions = useMemo(() => [...topics].sort((a, b) => a.display_name.localeCompare(b.display_name)), [topics]);

  const runJob = async (path: string, payload?: unknown) => {
    const resp = await postJson<JobStartResponse>(path, payload);
    setJobId(resp.job_id);
  };

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Operations</p>
          <h1>Run pipelines and backfills</h1>
          <p className="subtitle">Trigger discovery runs, backfills, and scoring from a single console.</p>
        </div>
      </header>

      <div className="tabs">
        <button className={`tab${tab === "pipeline" ? " is-active" : ""}`} onClick={() => setTab("pipeline")}>
          Daily Pipeline
        </button>
        <button className={`tab${tab === "backfills" ? " is-active" : ""}`} onClick={() => setTab("backfills")}>
          Backfills
        </button>
      </div>

      {jobId && <JobConsole jobId={jobId} />}

      {tab === "pipeline" && (
        <div className="card">
          <p className="muted">
            The daily pipeline discovers new Kindle spikes and scores tracked topics across platforms.
          </p>

          <div className="form-grid">
            <label>
              Date
              <input type="date" value={runDate} onChange={(e) => setRunDate(e.target.value)} />
            </label>
            <div className="button-row">
              <button className="button" onClick={() => runJob("/api/operations/pipeline", { date: runDate, quick: false })}>
                Run Full Pipeline
              </button>
              <button className="button ghost" onClick={() => runJob("/api/operations/pipeline", { date: runDate, quick: true })}>
                Quick (measure + score only)
              </button>
            </div>
          </div>

          <div className="divider" />
          <p className="muted">Tracked topics: {topics.length}</p>
          {config && (
            <div className="grid grid-2">
              <div className="card inner">
                <strong>Google Trends categories</strong>
                <p className="muted">{Object.keys(config.trend_categories).join(", ")}</p>
              </div>
              <div className="card inner">
                <strong>Reddit meta-subreddits</strong>
                <p className="muted">{config.meta_subreddits.map((s) => `r/${s}`).join(", ")}</p>
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "backfills" && (
        <div className="card">
          <p className="muted">
            Backfills pull historical data for sources that the daily pipeline doesn't cover.
          </p>

          {missingKeys.length > 0 && (
            <div className="callout warning">
              <strong>Missing API keys:</strong>
              <span>{missingKeys.join(", ")}</span>
            </div>
          )}

          <div className="form-grid">
            <label>
              Scope
              <select value={backfillScope} onChange={(e) => setBackfillScope(e.target.value as any)}>
                <option value="all">All topics</option>
                <option value="single">Single topic</option>
              </select>
            </label>
            {backfillScope === "single" && (
              <label>
                Topic
                <select onChange={(e) => setSelectedTopicId(Number(e.target.value))}>
                  <option value="">Select topic</option>
                  {topicOptions.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.display_name}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>

          <div className="grid grid-3">
            {STANDARD_SOURCES.map((source) => (
              <button
                key={source}
                className="button ghost"
                onClick={() =>
                  runJob(`/api/operations/backfill/${source}`, {
                    topic_id: backfillScope === "single" ? selectedTopicId : null,
                  })
                }
              >
                Backfill {source}
              </button>
            ))}
          </div>

          <button
            className="button"
            onClick={() =>
              runJob("/api/operations/backfill/standard/all", {
                topic_id: backfillScope === "single" ? selectedTopicId : null,
              })
            }
          >
            Run All Standard Sources
          </button>

          <div className="divider" />

          <div className="grid grid-2">
            <div className="card inner">
              <h4>Google Trends</h4>
              <input
                placeholder="Keywords (comma-separated)"
                value={gtKeywords}
                onChange={(e) => setGtKeywords(e.target.value)}
              />
              <button
                className="button"
                disabled={!selectedTopicId || !gtKeywords.trim()}
                onClick={() =>
                  runJob("/api/operations/backfill/google-trends", {
                    topic_id: selectedTopicId,
                    keywords: gtKeywords.split(",").map((k) => k.trim()).filter(Boolean),
                    rescore: true,
                  })
                }
              >
                Backfill Google Trends
              </button>
            </div>
            <div className="card inner">
              <h4>Reddit Mentions</h4>
              <input
                placeholder="Keywords (comma-separated)"
                value={rdKeywords}
                onChange={(e) => setRdKeywords(e.target.value)}
              />
              <input
                placeholder="Subreddits (space-separated)"
                value={rdSubs}
                onChange={(e) => setRdSubs(e.target.value)}
              />
              <button
                className="button"
                disabled={!selectedTopicId || !rdKeywords.trim() || !rdSubs.trim()}
                onClick={() =>
                  runJob("/api/operations/backfill/reddit-mentions", {
                    topic_id: selectedTopicId,
                    keywords: rdKeywords.split(",").map((k) => k.trim()).filter(Boolean),
                    subreddits: rdSubs.split(" ").map((s) => s.trim()).filter(Boolean),
                    rescore: true,
                  })
                }
              >
                Backfill Reddit Mentions
              </button>
            </div>
          </div>

          <div className="divider" />
          <div className="card inner">
            <h4>Kindle Category Scan</h4>
            <div className="form-grid">
              <label>
                Scope
                <select value={scanMode} onChange={(e) => setScanMode(e.target.value as any)}>
                  <option value="all">All tracked</option>
                  <option value="single">Single category</option>
                </select>
              </label>
              {scanMode === "single" && (
                <label>
                  Category
                  <select onChange={(e) => setScanCatId(Number(e.target.value))}>
                    <option value="">Select category</option>
                    {categories.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.category_name} ({c.amazon_node_id})
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label>
                Top N
                <input type="number" value={scanTopN} onChange={(e) => setScanTopN(Number(e.target.value))} />
              </label>
              <button
                className="button"
                disabled={scanMode === "single" && !scanCatId}
                onClick={() =>
                  runJob("/api/operations/kindle/scan", {
                    category_id: scanMode === "single" ? scanCatId : null,
                    top_n: scanTopN,
                  })
                }
              >
                Scan Kindle Categories
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
