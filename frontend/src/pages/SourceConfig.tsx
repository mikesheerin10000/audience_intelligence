import { useEffect, useState } from "react";

import { getJson, postJson } from "../lib/api";
import PageHeader from "../components/PageHeader";

export default function SourceConfig() {
  const [coverage, setCoverage] = useState<{ items: any[]; labels: string[] } | null>(null);
  const [topics, setTopics] = useState<any[]>([]);
  const [selectedSlug, setSelectedSlug] = useState<string | null>(null);
  const [yamlText, setYamlText] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    getJson<{ items: any[]; labels: string[] }>("/api/source-config/coverage").then(setCoverage).catch((e) => setError(e instanceof Error ? e.message : "Failed to load coverage"));
    getJson<{ items: any[] }>("/api/source-config/topics").then((resp) => {
      setTopics(resp.items);
      if (resp.items.length) setSelectedSlug(resp.items[0].slug);
    }).catch((e) => setError(e instanceof Error ? e.message : "Failed to load topics"));
  }, []);

  useEffect(() => {
    if (!selectedSlug) return;
    setYamlText("");
    setError(null);
    getJson<{ yaml_text: string }>(`/api/source-config/topic/${selectedSlug}`)
      .then((resp) => setYamlText(resp.yaml_text))
      .catch((e) => {
        setYamlText("");
        setError(e instanceof Error ? e.message : `Failed to load config for ${selectedSlug}`);
      });
  }, [selectedSlug]);

  const [error, setError] = useState<string | null>(null);

  const handleSave = async () => {
    setMessage(null);
    setError(null);
    try {
      await postJson("/api/source-config/topic", { yaml_text: yamlText });
      setMessage("Saved and synced.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save config");
    }
  };

  const handleExport = async () => {
    setError(null);
    try {
      const resp = await postJson<{ path: string }>("/api/source-config/export");
      setMessage(`Exported to ${resp.path}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to export config");
    }
  };

  return (
    <section className="page">
      <PageHeader
        eyebrow="Source Config"
        title="Coverage matrix and per-topic configuration"
        subtitle="Green = data, orange = configured, gray = not configured."
        actions={
          <button className="button ghost" onClick={handleExport}>
            Export All from DB
          </button>
        }
      />

      {error && (
        <div className="callout error">
          <strong>Error.</strong>
          <span>{error}</span>
        </div>
      )}
      {message && <div className="callout">{message}</div>}

      {coverage && (
        <div className="card">
          <h3>Coverage Matrix</h3>
          <div className="table">
            <div className="table-row table-head">
              <span>Topic</span>
              {coverage.labels.map((label) => (
                <span key={label}>{label}</span>
              ))}
            </div>
            {coverage.items.map((row) => (
              <div key={row.topic_id} className="table-row">
                <span>{row.topic}</span>
                {coverage.labels.map((label) => {
                  const value = row.sources[label];
                  const cls =
                    value === "Data" ? "data" : value === "Configured" ? "configured" : "none";
                  return (
                    <span key={`${row.topic_id}-${label}`} className={`status ${cls}`}>
                      {value}
                    </span>
                  );
                })}
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="card">
        <h3>Topic Config Editor</h3>
        <label>
          Select topic
          <select value={selectedSlug ?? ""} onChange={(e) => setSelectedSlug(e.target.value)}>
            {topics.map((topic) => (
              <option key={topic.slug} value={topic.slug}>
                {topic.display_name} ({topic.topic_id})
              </option>
            ))}
          </select>
        </label>
        <textarea value={yamlText} onChange={(e) => setYamlText(e.target.value)} rows={18} />
        <div className="button-row">
          <button className="button" onClick={handleSave}>
            Save & Sync to DB
          </button>
        </div>
      </div>
    </section>
  );
}
