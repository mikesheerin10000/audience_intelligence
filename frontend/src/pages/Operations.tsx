import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import type { DiscoveryConfig, JobStartResponse, KindleCategory, KindleCategoryStats, Topic } from "../lib/types";
import JobConsole from "../components/JobConsole";

const STANDARD_SOURCES = ["wikipedia", "ao3", "goodreads", "tumblr", "youtube", "keepa"] as const;
const VALID_TABS = ["pipeline", "backfills", "admin"] as const;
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
  const [runDate, setRunDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [backfillScope, setBackfillScope] = useState<"all" | "single">("all");
  const [selectedTopicId, setSelectedTopicId] = useState<number | null>(null);
  const [gtKeywords, setGtKeywords] = useState("");
  const [rdKeywords, setRdKeywords] = useState("");
  const [rdSubs, setRdSubs] = useState("");
  const [scanMode, setScanMode] = useState<"all" | "single">("all");
  const [scanCatId, setScanCatId] = useState<number | null>(null);
  const [scanTopN, setScanTopN] = useState(50);
  const [adminTrack, setAdminTrack] = useState<number[]>([]);
  const [adminUntrack, setAdminUntrack] = useState<number[]>([]);
  const [detectCategories, setDetectCategories] = useState<number[]>([]);
  const [corroborate, setCorroborate] = useState(false);
  const [bsrCategory, setBsrCategory] = useState<number | null>(null);
  const [bsrTopN, setBsrTopN] = useState(50);
  const [bsrStart, setBsrStart] = useState(runDate);
  const [bsrEnd, setBsrEnd] = useState(runDate);
  const [bsrStep, setBsrStep] = useState(7);
  const [bsrSkip, setBsrSkip] = useState(false);
  const [categoryStats, setCategoryStats] = useState<KindleCategoryStats[]>([]);

  useEffect(() => {
    getJson<{ items: Topic[] }>("/api/topics/active-list?kindle_only=false").then((resp) => setTopics(resp.items)).catch(() => null);
    getJson<{ items: KindleCategory[] }>("/api/kindle/categories/tracked").then((resp) => {
      setCategories(resp.items);
      setDetectCategories(resp.items.map((c) => c.id));
    }).catch(() => null);
    getJson<DiscoveryConfig>("/api/config/discovery").then(setConfig).catch(() => null);
    getJson<{ missing: string[] }>("/api/system/api-keys").then((resp) => setMissingKeys(resp.missing)).catch(() => null);
    getJson<{ items: KindleCategoryStats[] }>("/api/kindle/categories/stats").then((resp) => setCategoryStats(resp.items)).catch(() => null);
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

  const updateTracked = async (trackIds: number[], untrackIds: number[]) => {
    await postJson("/api/kindle/categories/set-tracked", { track_ids: trackIds, untrack_ids: untrackIds });
    setRefreshKey((k) => k + 1);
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
        <button className={`tab${tab === "admin" ? " is-active" : ""}`} onClick={() => setTab("admin")}>
          Admin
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
            Backfills pull historical data for sources that the daily pipeline doesn’t cover.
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

      {tab === "admin" && (
        <div className="card">
          <h3>Kindle Categories</h3>
          <div className="grid grid-2">
            <div className="selector">
              <strong>Add tracked categories</strong>
              <select
                multiple
                value={adminTrack.map(String)}
                onChange={(e) => setAdminTrack(Array.from(e.target.selectedOptions).map((opt) => Number(opt.value)))}
              >
                {categoryStats.filter((c) => !c.tracked).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.category_name} ({c.amazon_node_id})
                  </option>
                ))}
              </select>
              <button
                className="button"
                disabled={!adminTrack.length}
                onClick={() => updateTracked(adminTrack, [])}
              >
                Track selected
              </button>
            </div>
            <div className="selector">
              <strong>Stop tracking categories</strong>
              <select
                multiple
                value={adminUntrack.map(String)}
                onChange={(e) => setAdminUntrack(Array.from(e.target.selectedOptions).map((opt) => Number(opt.value)))}
              >
                {categoryStats.filter((c) => c.tracked).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.category_name} ({c.amazon_node_id})
                  </option>
                ))}
              </select>
              <button
                className="button"
                disabled={!adminUntrack.length}
                onClick={() => updateTracked([], adminUntrack)}
              >
                Untrack selected
              </button>
            </div>
          </div>

          <div className="divider" />
          <h4>Warm up history</h4>
          <button
            className="button"
            onClick={() => runJob("/api/operations/kindle/warmup", { category_ids: categories.map((c) => c.id), top_n: 50 })}
          >
            Warm up tracked categories
          </button>

          <div className="divider" />
          <h4>Generate BSR alerts</h4>
          <label className="toggle">
            <input type="checkbox" checked={corroborate} onChange={(e) => setCorroborate(e.target.checked)} />
            Corroborate
          </label>
          <button
            className="button"
            onClick={() =>
              runJob("/api/operations/kindle/detect", {
                category_ids: detectCategories,
                corroborate,
              })
            }
          >
            Detect spikes
          </button>

          <div className="divider" />
          <h4>Category coverage</h4>
          <div className="table">
            <div className="table-row table-head">
              <span>Category</span>
              <span>Node ID</span>
              <span>History days</span>
              <span>Books tracked</span>
              <span>Active (7d)</span>
            </div>
            {categoryStats.map((c) => (
              <div key={c.id} className="table-row">
                <span>{c.category_name}</span>
                <span>{c.amazon_node_id}</span>
                <span>{c.days_with_data}</span>
                <span>{c.books_tracked}</span>
                <span>{c.books_recent}</span>
              </div>
            ))}
          </div>

          <div className="divider" />
          <h4>Database</h4>
          <div className="button-row">
            <button className="button" onClick={() => runJob("/api/operations/migrate")}>Run Migrations</button>
            <button className="button ghost" onClick={() => runJob("/api/operations/seed-categories")}>Seed Categories</button>
          </div>

          <div className="divider" />
          <h4>Tests</h4>
          <button className="button" onClick={() => runJob("/api/operations/tests")}>Run Tests</button>

          <div className="divider" />
          <h4>Arctic Shift Ingest</h4>
          <div className="button-row">
            <button className="button ghost" onClick={() => runJob("/api/operations/arctic-shift?mode=all")}>All</button>
            <button className="button ghost" onClick={() => runJob("/api/operations/arctic-shift?mode=dedicated")}>Dedicated</button>
            <button className="button ghost" onClick={() => runJob("/api/operations/arctic-shift?mode=broader")}>Broader</button>
          </div>

          <div className="divider" />
          <h4>BSR Backtest</h4>
          <div className="form-grid">
            <label>
              Category
              <select onChange={(e) => setBsrCategory(Number(e.target.value))}>
                <option value="">Select category</option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.category_name} ({c.amazon_node_id})
                  </option>
                ))}
              </select>
            </label>
            <label>
              Top N
              <input type="number" value={bsrTopN} onChange={(e) => setBsrTopN(Number(e.target.value))} />
            </label>
            <label>
              Start date
              <input type="date" value={bsrStart} onChange={(e) => setBsrStart(e.target.value)} />
            </label>
            <label>
              End date
              <input type="date" value={bsrEnd} onChange={(e) => setBsrEnd(e.target.value)} />
            </label>
            <label>
              Step (days)
              <input type="number" value={bsrStep} onChange={(e) => setBsrStep(Number(e.target.value))} />
            </label>
            <label className="toggle">
              <input type="checkbox" checked={bsrSkip} onChange={(e) => setBsrSkip(e.target.checked)} />
              Skip ingest
            </label>
            <button
              className="button"
              disabled={!bsrCategory}
              onClick={() =>
                runJob("/api/operations/bsr-backtest", {
                  category_id: bsrCategory,
                  top_n: bsrTopN,
                  start_date: bsrStart,
                  end_date: bsrEnd,
                  step_days: bsrStep,
                  skip_ingest: bsrSkip,
                })
              }
            >
              Run BSR Backtest
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
