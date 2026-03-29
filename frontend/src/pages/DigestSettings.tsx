import { useEffect, useState } from "react";
import PageHeader from "../components/PageHeader";
import { getJson, postJson } from "../lib/api";

type DigestConfigResponse = {
  email_address?: string;
  digest_email_enabled?: boolean;
  alert_email_enabled?: boolean;
  frequency?: string;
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
  const [emailAddress, setEmailAddress] = useState("");
  const [digestEmailEnabled, setDigestEmailEnabled] = useState(false);
  const [alertEmailEnabled, setAlertEmailEnabled] = useState(false);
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
        setEmailAddress(cfg.email_address ?? "");
        setDigestEmailEnabled(cfg.digest_email_enabled ?? false);
        setAlertEmailEnabled(cfg.alert_email_enabled ?? false);
        setFrequency(cfg.frequency ?? "daily");
      })
      .catch(() => {});
  }, []);

  const hasEmailAddress = emailAddress.trim().length > 0;

  const handleSave = async () => {
    setSaving(true);
    setSaved(false);
    setSaveError(null);
    try {
      await postJson("/api/digest/config", {
        email_address: emailAddress,
        digest_email_enabled: hasEmailAddress && digestEmailEnabled,
        alert_email_enabled: hasEmailAddress && alertEmailEnabled,
        frequency,
      });
      const updated = await getJson<DigestConfigResponse>("/api/digest/config");
      setEmailAddress(updated.email_address ?? "");
      setDigestEmailEnabled(updated.digest_email_enabled ?? false);
      setAlertEmailEnabled(updated.alert_email_enabled ?? false);
      setFrequency(updated.frequency ?? "daily");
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
      setSendResult({
        generated: false,
        email_sent: false,
        slack_sent: false,
        preview_text: "",
        email_error: e instanceof Error ? e.message : "Failed",
      });
    }
    setSending(false);
  };

  return (
    <div className="page">
      <PageHeader
        eyebrow="Notifications"
        title="Email Notifications"
        subtitle="Manage your personal digest and alert delivery settings."
      />

      <div className="card">
        <h3 style={{ marginBottom: "1rem" }}>Your email settings</h3>
        <div className="form-grid">
          <label htmlFor="digest-email-address">
            <span className="muted" style={{ fontSize: "0.8rem" }}>Email address</span>
            <input
              id="digest-email-address"
              type="email"
              placeholder="producer@studio.com"
              value={emailAddress}
              onChange={(e) => {
                const nextValue = e.target.value;
                setEmailAddress(nextValue);
                if (!nextValue.trim()) {
                  setDigestEmailEnabled(false);
                  setAlertEmailEnabled(false);
                }
              }}
              style={{ width: "100%" }}
            />
          </label>
          <label htmlFor="digest-email-enabled" style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <input
              id="digest-email-enabled"
              type="checkbox"
              checked={digestEmailEnabled}
              disabled={!hasEmailAddress}
              onChange={(e) => setDigestEmailEnabled(e.target.checked)}
            />
            Enable digest emails
          </label>
          <label htmlFor="alert-email-enabled" style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <input
              id="alert-email-enabled"
              type="checkbox"
              checked={alertEmailEnabled}
              disabled={!hasEmailAddress}
              onChange={(e) => setAlertEmailEnabled(e.target.checked)}
            />
            Enable alert and rescue emails
          </label>
          {!hasEmailAddress && (
            <p className="muted" style={{ fontSize: "0.8rem" }}>
              Add an email address first
            </p>
          )}
          <p className="muted" style={{ fontSize: "0.8rem" }}>
            Email delivery is available once the app operator configures SMTP.
          </p>
          <p className="muted" style={{ fontSize: "0.8rem" }}>
            This email address is used for digest delivery and is also used for alert and rescue emails.
          </p>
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
          {sendResult.email_error && <span>Email error: {sendResult.email_error}</span>}
          {sendResult.slack_error && <span>Slack error: {sendResult.slack_error}</span>}
          {!sendResult.email_sent && !sendResult.email_error && !sendResult.slack_error && (
            <span>No email delivery configured. Add an email address above and enable digest emails.</span>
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
              <p style={{ fontWeight: 600, fontSize: "0.85rem", marginBottom: "0.5rem" }}>Plain Text Preview</p>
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
