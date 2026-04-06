import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import type { AuthUser } from "../lib/auth";
import { usePersistedJobId } from "../hooks/usePersistedJobId";
import type { DiscoveryConfig, JobStartResponse, KindleCategory, Topic } from "../lib/types";
import CheckboxField from "../components/CheckboxField";
import PageHeader from "../components/PageHeader";
import JobConsole from "../components/JobConsole";

const STANDARD_SOURCES = ["wikipedia", "ao3", "goodreads", "tumblr", "keepa"] as const;
const ALERT_RESCUE_STATUSES = ["high", "pending", "medium", "noise"] as const;
const TIKTOK_KEYWORD_REPAIR_SCOPES = [
  { value: "tracked_topics", label: "Tracked topics" },
  { value: "existing_rows", label: "Topics with TikTok keyword rows" },
] as const;
const VALID_TABS = ["pipeline", "backfills"] as const;
type Tab = (typeof VALID_TABS)[number];
type AlertRescueStatus = (typeof ALERT_RESCUE_STATUSES)[number];
type TikTokKeywordRepairScope = (typeof TIKTOK_KEYWORD_REPAIR_SCOPES)[number]["value"];

function parseTopicIds(raw: string): { ids: number[]; invalid: string[] } {
  const tokens = raw
    .split(/[\s,]+/)
    .map((token) => token.trim())
    .filter(Boolean);
  const ids: number[] = [];
  const invalid: string[] = [];
  const seen = new Set<number>();

  for (const token of tokens) {
    const parsed = Number(token);
    if (!Number.isInteger(parsed) || parsed <= 0) {
      invalid.push(token);
      continue;
    }
    if (seen.has(parsed)) continue;
    seen.add(parsed);
    ids.push(parsed);
  }

  return { ids, invalid };
}

type OperationsProps = {
  authUser?: AuthUser | null;
};

export default function Operations({ authUser = null }: OperationsProps) {
  const isAdmin = authUser?.is_admin ?? false;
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
  const [jobId, setJobId] = usePersistedJobId("operations");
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
  const [rescueDaysBack, setRescueDaysBack] = useState(90);
  const [rescueStatuses, setRescueStatuses] = useState<Record<AlertRescueStatus, boolean>>({
    high: false,
    pending: true,
    medium: true,
    noise: true,
  });
  const [rescueDryRun, setRescueDryRun] = useState(true);
  const [rescueSendNotifications, setRescueSendNotifications] = useState(false);
  const [rescueRefreshCorroboration, setRescueRefreshCorroboration] = useState(false);
  const [tiktokRepairScope, setTikTokRepairScope] = useState<TikTokKeywordRepairScope>("tracked_topics");
  const [tiktokRepairDaysBack, setTikTokRepairDaysBack] = useState(30);
  const [tiktokRepairDryRun, setTikTokRepairDryRun] = useState(true);
  const [tiktokRepairTopicIds, setTikTokRepairTopicIds] = useState("");

  useEffect(() => {
    getJson<{ items: Topic[] }>("/api/topics/active-list?kindle_only=false").then((resp) => setTopics(resp.items)).catch((e) => setError(e instanceof Error ? e.message : "Failed to load topics"));
    getJson<{ items: KindleCategory[] }>("/api/kindle/categories/tracked").then((resp) => {
      setCategories(resp.items);
    }).catch((e) => setError(e instanceof Error ? e.message : "Failed to load categories"));
    getJson<DiscoveryConfig>("/api/config/discovery").then(setConfig).catch((e) => setError(e instanceof Error ? e.message : "Failed to load config"));
    getJson<{ missing: string[] }>("/api/system/api-keys").then((resp) => setMissingKeys(resp.missing)).catch((e) => setError(e instanceof Error ? e.message : "Failed to check API keys"));
  }, [jobId, refreshKey]);

  useEffect(() => {
    if (!topics.length) {
      setSelectedTopicId(null);
      return;
    }
    if (!selectedTopicId || !topics.some((t) => t.id === selectedTopicId)) {
      setSelectedTopicId(topics[0].id);
    }
  }, [topics, selectedTopicId]);

  const topicOptions = useMemo(() => [...topics].sort((a, b) => a.display_name.localeCompare(b.display_name)), [topics]);
  const singleTopicRequired = backfillScope === "single";

  const [error, setError] = useState<string | null>(null);

  const [scanSkipMessage, setScanSkipMessage] = useState<string | null>(null);

  useEffect(() => {
    if (rescueDryRun) {
      setRescueSendNotifications(false);
    }
  }, [rescueDryRun]);

  const runJob = async (path: string, payload?: unknown) => {
    try {
      setError(null);
      setScanSkipMessage(null);
      const resp = await postJson<JobStartResponse & { skipped?: boolean; reason?: string }>(path, payload);
      if (resp.skipped) {
        setScanSkipMessage(resp.reason || "Already scanned today");
      } else {
        setJobId(resp.job_id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start job");
    }
  };

  const runAlertRescue = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const statuses = ALERT_RESCUE_STATUSES.filter((status) => rescueStatuses[status]);
    await runJob("/api/operations/alerts/rescue", {
      days_back: rescueDaysBack,
      statuses,
      dry_run: rescueDryRun,
      send_notifications: rescueDryRun ? false : rescueSendNotifications,
      refresh_corroboration: rescueRefreshCorroboration,
    });
  };

  const runTikTokKeywordRepair = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const { ids, invalid } = parseTopicIds(tiktokRepairTopicIds);
    if (invalid.length > 0) {
      setError(`Invalid topic IDs: ${invalid.join(", ")}`);
      return;
    }
    await runJob("/api/operations/tiktok/keyword-repair", {
      scope: tiktokRepairScope,
      days_back: tiktokRepairDaysBack,
      dry_run: tiktokRepairDryRun,
      topic_ids: ids,
    });
  };

  const handleJobDone = () => {
    setJobId(null);
    setRefreshKey((key) => key + 1);
  };

  return (
    <section className="page">
      <PageHeader
        eyebrow="Operations"
        title="Run pipelines and backfills"
        subtitle="Trigger discovery runs, backfills, and scoring from a single console."
      />

      {error && (
        <div className="callout error">
          <strong>Operation failed.</strong>
          <span>{error}</span>
        </div>
      )}

      {isAdmin && (
        <div className="card inner" style={{ marginBottom: "1rem" }}>
          <h4>Alert Rescue</h4>
          <form className="form-grid" onSubmit={runAlertRescue}>
            <label>
              Days back
              <input
                type="number"
                min={1}
                value={rescueDaysBack}
                onChange={(e) => setRescueDaysBack(Math.max(1, Number(e.target.value) || 1))}
              />
            </label>

            <div className="button-row" style={{ gap: "1rem", flexWrap: "wrap" }}>
              {ALERT_RESCUE_STATUSES.map((status) => (
                <CheckboxField
                  key={status}
                  checked={rescueStatuses[status]}
                  onChange={(e) =>
                    setRescueStatuses((current) => ({
                      ...current,
                      [status]: e.target.checked,
                    }))
                  }
                >
                  {status}
                </CheckboxField>
              ))}
            </div>

            <CheckboxField
              checked={rescueDryRun}
              onChange={(e) => setRescueDryRun(e.target.checked)}
            >
              Dry run
            </CheckboxField>
            <CheckboxField
              checked={rescueRefreshCorroboration}
              onChange={(e) => setRescueRefreshCorroboration(e.target.checked)}
            >
              Refresh corroboration from live providers
            </CheckboxField>
            <CheckboxField
              checked={rescueSendNotifications}
              disabled={rescueDryRun}
              onChange={(e) => setRescueSendNotifications(e.target.checked)}
            >
              Send notifications
            </CheckboxField>
            <p className="muted" style={{ margin: 0 }}>
              When off, rescue uses stored corroboration only and does not call live providers. When on, rescue
              re-checks live providers and may consume API quota.
            </p>
            <p className="muted" style={{ margin: 0 }}>
              Dry run means no writes and no notifications.
            </p>
            <div className="button-row">
              <button className="button" type="submit">
                Run Alert Rescue
              </button>
            </div>
          </form>
        </div>
      )}

      {isAdmin && (
        <div className="card inner" style={{ marginBottom: "1rem" }}>
          <h4>TikTok Keyword Repair</h4>
          <form className="form-grid" onSubmit={runTikTokKeywordRepair}>
            <label>
              Repair scope
              <select
                value={tiktokRepairScope}
                onChange={(e) => setTikTokRepairScope(e.target.value as TikTokKeywordRepairScope)}
              >
                {TIKTOK_KEYWORD_REPAIR_SCOPES.map((scope) => (
                  <option key={scope.value} value={scope.value}>
                    {scope.label}
                  </option>
                ))}
              </select>
            </label>

            <label>
              Repair last N days
              <input
                type="number"
                min={1}
                max={30}
                value={tiktokRepairDaysBack}
                onChange={(e) => setTikTokRepairDaysBack(Math.min(30, Math.max(1, Number(e.target.value) || 1)))}
              />
            </label>

            <label>
              Specific topic IDs
              <textarea
                rows={3}
                placeholder="3705, 3701"
                value={tiktokRepairTopicIds}
                onChange={(e) => setTikTokRepairTopicIds(e.target.value)}
              />
            </label>

            <CheckboxField
              checked={tiktokRepairDryRun}
              onChange={(e) => setTikTokRepairDryRun(e.target.checked)}
            >
              Dry run repair
            </CheckboxField>

            <p className="muted" style={{ margin: 0 }}>
              Re-fetches TikTok keyword search results and rewrites recent <code>tiktok_keyword_daily</code> rows so
              topic-detail chart counts and clickthrough posts come from the same relevance-filtered set.
            </p>
            <p className="muted" style={{ margin: 0 }}>
              Repairs are limited to the last 30 days because that is the available TikTok keyword-search lookback.
              Entering specific topic IDs overrides the selected scope.
            </p>

            <div className="button-row">
              <button className="button" type="submit">
                Run TikTok Keyword Repair
              </button>
            </div>
          </form>
        </div>
      )}

      <div className="tabs">
        <button className={`tab${tab === "pipeline" ? " is-active" : ""}`} onClick={() => setTab("pipeline")}>
          Daily Pipeline
        </button>
        <button className={`tab${tab === "backfills" ? " is-active" : ""}`} onClick={() => setTab("backfills")}>
          Backfills
        </button>
      </div>

      {jobId && <JobConsole jobId={jobId} onDone={handleJobDone} />}

      {tab === "pipeline" && (
        <div className="card">
          <p className="muted">
            Production reliability now comes from a small split schedule instead of one monolithic nightly full pipeline.
            Kindle and TikTok freshness come from their dedicated Scan + Detect jobs, while discovery scouting and
            refresh/scoring run separately.
          </p>

          <div className="form-grid">
            <label>
              Date
              <input type="date" value={runDate} onChange={(e) => setRunDate(e.target.value)} />
            </label>
          </div>

          <div className="grid grid-2" style={{ marginTop: "1rem" }}>
            <div className="card inner">
              <h4>Discovery Scout</h4>
              <p className="muted">
                Runs Google Trends discovery, Reddit discovery, and topic resolution without waiting on scoring.
              </p>
              <div className="button-row">
                <button
                  className="button"
                  onClick={() => runJob("/api/operations/pipeline", { date: runDate, mode: "discovery" })}
                >
                  Run Discovery Scout
                </button>
              </div>
            </div>
            <div className="card inner">
              <h4>Refresh / Scoring</h4>
              <p className="muted">
                Re-measures tracked topics, refreshes current corroboration from tracked sources, recomputes scores,
                and re-triages pending alerts without rerunning source discovery.
              </p>
              <div className="button-row">
                <button
                  className="button"
                  onClick={() => runJob("/api/operations/pipeline", { date: runDate, mode: "refresh" })}
                >
                  Run Refresh / Scoring
                </button>
              </div>
            </div>
          </div>

          <div className="divider" />
          <h4>Fallback Pipeline Runs</h4>
          <p className="muted">
            Keep these for recovery and one-off maintenance. They are intentionally de-emphasized because the full pipeline
            is the most expensive path to run on Railway.
          </p>
          <div className="button-row">
            <button className="button ghost" onClick={() => runJob("/api/operations/pipeline", { date: runDate, quick: false })}>
              Run Full Pipeline
            </button>
            <button className="button ghost" onClick={() => runJob("/api/operations/pipeline", { date: runDate, quick: true })}>
              Quick (measure + score only)
            </button>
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
                <select
                  value={selectedTopicId ?? ""}
                  onChange={(e) => {
                    const val = Number(e.target.value);
                    setSelectedTopicId(Number.isFinite(val) && val > 0 ? val : null);
                  }}
                >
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
                disabled={singleTopicRequired && !selectedTopicId}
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
            disabled={singleTopicRequired && !selectedTopicId}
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
                disabled={
                  !selectedTopicId ||
                  !rdKeywords.trim() ||
                  !rdSubs.trim()
                }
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
              {scanSkipMessage && (
                <button
                  className="button ghost"
                  onClick={() =>
                    runJob("/api/operations/kindle/scan", {
                      category_id: scanMode === "single" ? scanCatId : null,
                      top_n: scanTopN,
                      force: true,
                    })
                  }
                >
                  Force Re-scan
                </button>
              )}
            </div>
            {scanSkipMessage && (
              <p className="muted" style={{ marginTop: "0.5rem" }}>{scanSkipMessage}. Re-scanning will consume Keepa API tokens for no new data.</p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
