import { useEffect, useState } from "react";
import { getJson } from "../lib/api";

type SourceInfo = { last_date: string | null; last_capture: string | null };
type HealthData = { status: string; sources: Record<string, SourceInfo> };
const BACKEND_STATUS_CACHE_KEY = "audience-intelligence.backend-status-cache";
const BACKEND_STATUS_CACHE_TTL_MS = 60_000;

function getCachedHealth(): HealthData | null {
  try {
    const raw = sessionStorage.getItem(BACKEND_STATUS_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { health?: HealthData; cachedAt?: number };
    if (!parsed.health || typeof parsed.cachedAt !== "number") return null;
    if (Date.now() - parsed.cachedAt > BACKEND_STATUS_CACHE_TTL_MS) {
      sessionStorage.removeItem(BACKEND_STATUS_CACHE_KEY);
      return null;
    }
    return parsed.health;
  } catch {
    return null;
  }
}

function writeCachedHealth(health: HealthData) {
  try {
    sessionStorage.setItem(
      BACKEND_STATUS_CACHE_KEY,
      JSON.stringify({ health, cachedAt: Date.now() }),
    );
  } catch {
    // Ignore storage failures; the live refresh still updates UI.
  }
}

function clearCachedHealth() {
  try {
    sessionStorage.removeItem(BACKEND_STATUS_CACHE_KEY);
  } catch {
    // Ignore storage failures.
  }
}

function daysSince(dateStr: string | null): number {
  if (!dateStr) return Infinity;
  const parsed = new Date(dateStr + "T00:00:00");
  if (isNaN(parsed.getTime())) return Infinity;
  const now = new Date();
  const todayLocal = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.floor((todayLocal.getTime() - parsed.getTime()) / 86400000);
}

function freshnessLabel(lastDate: string | null): string {
  const diff = daysSince(lastDate);
  if (!isFinite(diff)) return "no data";
  if (diff <= 0) return "today";
  if (diff === 1) return "1d ago";
  if (diff <= 7) return `${diff}d ago`;
  return "stale";
}

function isStale(lastDate: string | null): boolean {
  return daysSince(lastDate) > 3;
}

const SOURCE_LABELS: Record<string, string> = {
  kindle: "Kindle",
  tiktok: "TikTok",
  instagram: "Instagram",
  google_trends: "Trends",
  reddit: "Reddit",
  wikipedia: "Wikipedia",
  youtube: "YouTube",
  threads: "Threads",
};

export default function BackendStatus() {
  const [health, setHealth] = useState<HealthData | null>(() => getCachedHealth());
  const [connected, setConnected] = useState<boolean | null>(() =>
    getCachedHealth() ? true : null,
  );

  useEffect(() => {
    let cancelled = false;
    const check = () => {
      getJson<HealthData>("/api/health/sources")
        .then((data) => {
          if (!cancelled) {
            setConnected(true);
            setHealth(data);
            writeCachedHealth(data);
          }
        })
        .catch(() => {
          if (!cancelled) {
            clearCachedHealth();
            setConnected(false);
            setHealth(null);
          }
        });
    };
    check();
    const interval = setInterval(check, 60000);
    return () => { cancelled = true; clearInterval(interval); };
  }, []);

  if (connected === null) {
    return (
      <div className="status-pill" style={{ opacity: 0.5 }}>
        <span className="status-dot" style={{ background: "#95a5a6", boxShadow: "none" }} />
        Checking...
      </div>
    );
  }

  if (!connected) {
    return (
      <div className="status-pill" style={{ background: "rgba(231,76,60,0.12)", color: "#c0392b" }}>
        <span className="status-dot" style={{ background: "#e74c3c", boxShadow: "0 0 12px rgba(231,76,60,0.8)" }} />
        Backend offline
      </div>
    );
  }

  const sources = health?.sources ?? {};
  const entries = Object.entries(sources)
    .filter(([key]) => SOURCE_LABELS[key])
    .sort(([a], [b]) => a.localeCompare(b));

  const staleCount = entries.filter(([, v]) => isStale(v.last_date)).length;

  return (
    <div>
      <div className="status-pill">
        <span className="status-dot" />
        Connected
      </div>
      {entries.length > 0 && (
        <div style={{ marginTop: "0.4rem", display: "flex", flexWrap: "wrap", gap: "0.2rem 0.5rem", fontSize: "0.7rem", color: "var(--ink-muted)" }}>
          {entries.map(([key, info]) => (
            <span key={key} style={{ opacity: isStale(info.last_date) ? 0.5 : 1 }}>
              {SOURCE_LABELS[key]}: {freshnessLabel(info.last_date)}
            </span>
          ))}
        </div>
      )}
      {staleCount > 0 && (
        <p style={{ margin: "0.3rem 0 0", fontSize: "0.7rem", color: "var(--warning-text)" }}>
          {staleCount} source{staleCount > 1 ? "s" : ""} stale
        </p>
      )}
    </div>
  );
}
