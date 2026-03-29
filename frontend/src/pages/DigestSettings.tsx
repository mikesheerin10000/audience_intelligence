import { useEffect, useState } from "react";
import { getJson, postJson } from "../lib/api";
import PageHeader from "../components/PageHeader";

type DigestConfigResponse = {
  email_enabled: boolean;
  email_to: string;
  slack_enabled: boolean;
  slack_webhook_source: "db" | "env" | "none";
  frequency: string;
};

type DigestPreview = {
  text: string;
  html: string;
  data: {
    date: string;
    topic_count: number;
    movers: Array<{
      name: string;
      score: number;
      change_pct: number;
      direction: string;
      platforms: number;
    }>;
    new_alerts: Array<{
      source: string;
      subject_title: string;
      subject_author: string | null;
      improvement: number | null;
    }>;
  };
};

type SendResult = {
  generated: boolean;
  email_sent: boolean;
  slack_sent: boolean;
  email_error?: string;
  slack_error?: string;
  preview_text: string;
};

export default function DigestSettings() {
  const [emailEnabled, setEmailEnabled] = useState(false);
  const [emailTo, setEmailTo] = useState("");
  const [slackEnabled, setSlackEnabled] = useState(false);
  const [webhookSource, setWebhookSource] = useState<"db" | "env" | "none">("none");
  const [newWebhookUrl, setNewWebhookUrl] = useState("");
  const [clearWebhook, setClearWebhook] = useState(false);
  const [frequency, setFrequency] = useState("daily");

  const [preview, setPreview] = useState<DigestPreview | null>(null);
  const [sendResult, setSendResult] = useState<SendResult | null>(null);
  const [saving, setSaving] = useState(false);
  const [sending, setSending] = useState(false);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);

  useEffect(() => {
    getJson<DigestConfigResponse>("/api/digest/config")
      .then((cfg) => {
        setEmailEnabled(cfg.email_enabled);
        setEmailTo(cfg.email_to);
        setSlackEnabled(cfg.slack_enabled);
        setWebhookSource(cfg.slack_webhook_source);
        setFrequency(cfg.frequency);
      })
      .catch(() => {});
  }, []);

  const handleSave = async () => {
    setSaving(true);
    setSaved(false);
    setSaveError(null);
    try {
      let webhookValue: string | null = null;
      if (newWebhookUrl) {
        webhookValue = newWebhookUrl;
      } else if (clearWebhook) {
        webhookValue = "";
      }
      await postJson("/api/digest/config", {
        email_enabled: emailEnabled,
        email_to: emailTo,
        slack_enabled: slackEnabled,
        slack_webhook_url: webhookValue,
        frequency,
      });
      setNewWebhookUrl("");
      setClearWebhook(false);
      const updated = await getJson<DigestConfigResponse>("/api/digest/config");
      setWebhookSource(updated.slack_webhook_source);
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to save settings");
    }
    setSaving(false);
  };

  const handlePreview = async () => {
    setLoadingPreview(true);
    setPreviewError(null);
    try {
      const data = await getJson<DigestPreview>("/api/digest/preview");
      setPreview(data);
    } catch (err) {
      setPreviewError(err instanceof Error ? err.message : "Failed to load preview");
    }
    setLoadingPreview(false);
  };

  const handleSend = async () => {
    setSending(true);
    setSendResult(null);
    try {
      const result = await postJson<SendResult>("/api/digest/send?force=true");
      setSendResult(result);
    } catch (e) {
      setSendResult({ generated: false, email_sent: false, slack_sent: false, preview_text: "", email_error: e instanceof Error ? e.message : "Failed" });
    }
    setSending(false);
  };

  return (
    <div className="page">
      <PageHeader
        eyebrow="Notifications"
        title="Daily Digest"
        subtitle="Get a daily or weekly summary of your tracked IPs delivered via email or Slack."
      />

      <div className="grid grid-2">
        <div className="card">
          <h3 style={{ marginBottom: "1rem" }}>Email Digest</h3>
          <div className="form-grid">
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <input
                type="checkbox"
                checked={emailEnabled}
                onChange={(e) => setEmailEnabled(e.target.checked)}
              />
              Enable email digest
            </label>
            <label>
              <span className="muted" style={{ fontSize: "0.8rem" }}>Send to</span>
              <input
                type="email"
                placeholder="producer@studio.com"
                value={emailTo}
                onChange={(e) => setEmailTo(e.target.value)}
                style={{ width: "100%" }}
              />
            </label>
            <p className="muted" style={{ fontSize: "0.8rem" }}>
              Requires SMTP_HOST, SMTP_USER, SMTP_PASS in .env
            </p>
            <p className="muted" style={{ fontSize: "0.8rem" }}>
              This email address is used for digest delivery and as the default destination for alert and rescue emails.
            </p>
          </div>
        </div>

        <div className="card">
          <h3 style={{ marginBottom: "1rem" }}>Slack Digest</h3>
          <div className="form-grid">
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <input
                type="checkbox"
                checked={slackEnabled}
                onChange={(e) => setSlackEnabled(e.target.checked)}
              />
              Enable Slack digest
            </label>
            <label>
              <span className="muted" style={{ fontSize: "0.8rem" }}>Webhook URL</span>
              <input
                type="url"
                placeholder={webhookSource !== "none" ? "Enter new URL to replace" : "https://hooks.slack.com/services/..."}
                value={newWebhookUrl}
                onChange={(e) => { setNewWebhookUrl(e.target.value); setClearWebhook(false); }}
                disabled={clearWebhook}
                style={{ width: "100%", opacity: clearWebhook ? 0.5 : 1 }}
              />
            </label>
            <p className="muted" style={{ fontSize: "0.8rem" }}>
              {clearWebhook
                ? "Webhook will be removed on save."
                : webhookSource === "db"
                  ? "Saved in database. Leave blank to keep, or paste a new URL to replace."
                  : webhookSource === "env"
                    ? "Set via SLACK_WEBHOOK_URL env var. Save a URL here to override, or manage in .env."
                    : "Create an incoming webhook in your Slack workspace settings."}
            </p>
            {webhookSource === "db" && !clearWebhook && !newWebhookUrl && (
              <button
                className="button ghost"
                style={{ fontSize: "0.8rem", padding: "0.3rem 0.8rem" }}
                onClick={() => setClearWebhook(true)}
              >
                Remove saved webhook
              </button>
            )}
            {clearWebhook && (
              <button
                className="button ghost"
                style={{ fontSize: "0.8rem", padding: "0.3rem 0.8rem" }}
                onClick={() => setClearWebhook(false)}
              >
                Cancel removal
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="card">
        <div style={{ display: "flex", alignItems: "center", gap: "1rem" }}>
          <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <span style={{ fontWeight: 600 }}>Frequency</span>
            <select
              value={frequency}
              onChange={(e) => setFrequency(e.target.value)}
              style={{ padding: "0.4rem 0.6rem", borderRadius: 10, border: "1px solid var(--border)" }}
            >
              <option value="daily">Daily</option>
              <option value="weekly">Weekly (Monday)</option>
            </select>
          </label>
          <button className="button" onClick={handleSave} disabled={saving}>
            {saving ? "Saving..." : saved ? "Saved" : "Save Settings"}
          </button>
          <button className="button ghost" onClick={handlePreview} disabled={loadingPreview}>
            {loadingPreview ? "Loading..." : "Preview Digest"}
          </button>
          <button className="button ghost" onClick={handleSend} disabled={sending}>
            {sending ? "Sending..." : "Send Now"}
          </button>
        </div>
      </div>

      {saveError && (
        <div className="callout error">
          <strong>Save failed.</strong>
          <span>{saveError}</span>
        </div>
      )}

      {previewError && (
        <div className="callout error">
          <strong>Preview failed.</strong>
          <span>{previewError}</span>
        </div>
      )}

      {sendResult && (
        <div className={`callout ${sendResult.email_error || sendResult.slack_error ? "warning" : ""}`}>
          <strong>Digest {sendResult.generated ? "generated" : "failed"}</strong>
          {sendResult.email_sent && <span>Email sent successfully.</span>}
          {sendResult.slack_sent && <span>Slack message sent successfully.</span>}
          {sendResult.email_error && <span>Email error: {sendResult.email_error}</span>}
          {sendResult.slack_error && <span>Slack error: {sendResult.slack_error}</span>}
          {!sendResult.email_sent && !sendResult.slack_sent && !sendResult.email_error && !sendResult.slack_error && (
            <span>No delivery channels configured. Enable email or Slack above and save.</span>
          )}
        </div>
      )}

      {preview && (
        <div className="card">
          <h3 style={{ marginBottom: "1rem" }}>Digest Preview</h3>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "1.5rem" }}>
            <div>
              <p style={{ fontWeight: 600, fontSize: "0.85rem", marginBottom: "0.5rem" }}>Email Preview</p>
              <iframe
                title="Digest email preview"
                sandbox=""
                srcDoc={preview.html}
                style={{
                  border: "1px solid var(--border)",
                  borderRadius: 12,
                  width: "100%",
                  minHeight: 400,
                  background: "white",
                }}
              />
            </div>
            <div>
              <p style={{ fontWeight: 600, fontSize: "0.85rem", marginBottom: "0.5rem" }}>Slack / Plain Text Preview</p>
              <pre style={{
                background: "#0f172a",
                color: "#e2e8f0",
                padding: "1rem",
                borderRadius: 12,
                fontSize: "0.8rem",
                whiteSpace: "pre-wrap",
                maxHeight: 400,
                overflow: "auto",
              }}>
                {preview.text}
              </pre>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
