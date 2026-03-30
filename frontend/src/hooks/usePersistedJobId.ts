import { useCallback, useEffect, useState } from "react";

const JOB_STORAGE_PREFIX = "active-job-console:";

function canUseSessionStorage(): boolean {
  return typeof window !== "undefined" && typeof window.sessionStorage !== "undefined";
}

function storageKey(key: string): string {
  return `${JOB_STORAGE_PREFIX}${key}`;
}

function readStoredJobId(key: string): string | null {
  if (!canUseSessionStorage()) return null;
  try {
    const raw = window.sessionStorage.getItem(storageKey(key));
    return raw && raw.trim() ? raw : null;
  } catch {
    return null;
  }
}

function writeStoredJobId(key: string, jobId: string | null): void {
  if (!canUseSessionStorage()) return;
  try {
    const fullKey = storageKey(key);
    if (jobId && jobId.trim()) {
      window.sessionStorage.setItem(fullKey, jobId);
    } else {
      window.sessionStorage.removeItem(fullKey);
    }
  } catch {}
}

export function usePersistedJobId(key: string) {
  const [jobId, setJobIdState] = useState<string | null>(() => readStoredJobId(key));

  useEffect(() => {
    setJobIdState(readStoredJobId(key));
  }, [key]);

  const setJobId = useCallback((nextJobId: string | null) => {
    setJobIdState(nextJobId);
    writeStoredJobId(key, nextJobId);
  }, [key]);

  return [jobId, setJobId] as const;
}
