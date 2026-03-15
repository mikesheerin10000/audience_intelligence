import { useEffect, useState } from "react";

import { getJson, postJson } from "../lib/api";
import PageHeader from "../components/PageHeader";

const STATUS_OPTIONS = ["active", "watching", "paused", "archived", "draft"] as const;

export default function Settings() {
  const [tab, setTab] = useState<"weights" | "topics" | "categories">("weights");
  const [weights, setWeights] = useState<Record<string, number>>({});
  const [multipliers, setMultipliers] = useState<Record<string, number>>({});
  const [topics, setTopics] = useState<any[]>([]);
  const [categories, setCategories] = useState<any>(null);
  const [queries, setQueries] = useState<string[]>([]);
  const [refreshKey, setRefreshKey] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getJson<{ source_weights: Record<string, number>; breadth_multipliers: Record<string, number> }>(
      "/api/config/scoring"
    ).then((resp) => {
      setWeights(resp.source_weights);
      setMultipliers(resp.breadth_multipliers);
    }).catch((err) => setError(err instanceof Error ? err.message : "Failed to load scoring config"));
    getJson<{ items: any[] }>("/api/topics/manage")
      .then((resp) => setTopics(resp.items))
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load topics"));
    getJson<{ trend_categories: Record<string, number>; genre_search_queries: string[] }>(
      "/api/config/search-queries"
    ).then((resp) => {
      setCategories(resp.trend_categories);
      setQueries(resp.genre_search_queries);
    }).catch((err) => setError(err instanceof Error ? err.message : "Failed to load search queries"));
  }, [refreshKey]);

  const updateStatus = async (topicId: number, status: string) => {
    try {
      setError(null);
      await postJson(`/api/topics/${topicId}/status`, { status });
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update status");
    }
  };

  const addAlias = async (topicId: number, alias: string) => {
    if (!alias.trim()) return;
    try {
      setError(null);
      await postJson(`/api/topics/${topicId}/aliases`, { alias });
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add alias");
    }
  };

  return (
    <section className="page">
      <PageHeader
        eyebrow="Settings"
        title="Scoring weights, topics, and categories"
        subtitle="Adjust scoring weights, manage topics, and review configured categories."
      />

      {error && (
        <div className="callout error">
          <strong>Update failed.</strong>
          <span>{error}</span>
        </div>
      )}

      <div className="tabs">
        <button className={`tab${tab === "weights" ? " is-active" : ""}`} onClick={() => setTab("weights")}>
          Scoring Weights
        </button>
        <button className={`tab${tab === "topics" ? " is-active" : ""}`} onClick={() => setTab("topics")}>
          Topic Management
        </button>
        <button className={`tab${tab === "categories" ? " is-active" : ""}`} onClick={() => setTab("categories")}>
          Categories
        </button>
      </div>

      {tab === "weights" && (
        <div className="card">
          <h3>Source Weights (read-only)</h3>
          <div className="grid grid-3">
            {Object.entries(weights).map(([source, weight]) => (
              <div key={source} className="metric-card">
                <span>{source.replace("_", " ")}</span>
                <strong>{weight}</strong>
              </div>
            ))}
          </div>

          <div className="divider" />
          <h3>Breadth Multipliers</h3>
          <div className="grid grid-3">
            {Object.entries(multipliers).map(([count, mult]) => (
              <div key={count} className="metric-card">
                <span>{count} platform(s)</span>
                <strong>{mult}x</strong>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "topics" && (
        <div className="card">
          <h3>Topic Management</h3>
          {topics.map((topic) => (
            <details key={topic.id} className="card inner">
              <summary>
                {topic.display_name} ({topic.status})
              </summary>
              <div className="grid grid-2">
                <div>
                  <p className="muted">Slug: {topic.slug}</p>
                  <p className="muted">Category: {topic.category ?? "N/A"}</p>
                  <p className="muted">First detected: {topic.first_detected ?? "N/A"}</p>
                  {topic.aliases?.length ? <p className="muted">Aliases: {topic.aliases.join(", ")}</p> : null}
                </div>
                <div className="form-grid">
                  <label>
                    Status
                    <select
                      defaultValue={topic.status}
                      onChange={(e) => updateStatus(topic.id, e.target.value)}
                    >
                      {STATUS_OPTIONS.map((opt) => (
                        <option key={opt} value={opt}>
                          {opt}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Add alias
                    <AliasInput onAdd={(alias) => addAlias(topic.id, alias)} />
                  </label>
                </div>
              </div>
            </details>
          ))}
        </div>
      )}

      {tab === "categories" && (
        <div className="card">
          <h3>Google Trends Categories</h3>
          {categories && (
            <ul>
              {Object.entries(categories).map(([name, catId]) => (
                <li key={name}>
                  {name}: {String(catId)}
                </li>
              ))}
            </ul>
          )}

          <div className="divider" />
          <h3>YouTube Search Queries</h3>
          <p className="muted">{queries.length} queries configured</p>
          <details>
            <summary>View all queries</summary>
            <ul>
              {queries.map((q) => (
                <li key={q}>{q}</li>
              ))}
            </ul>
          </details>
        </div>
      )}
    </section>
  );
}

function AliasInput({ onAdd }: { onAdd: (alias: string) => void }) {
  const [value, setValue] = useState("");
  return (
    <div className="button-row">
      <input value={value} onChange={(e) => setValue(e.target.value)} placeholder="New alias" />
      <button
        className="button ghost"
        onClick={() => {
          onAdd(value);
          setValue("");
        }}
      >
        Add
      </button>
    </div>
  );
}
