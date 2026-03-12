import { useEffect, useRef, useState } from "react";

import { getJson, postJson } from "../lib/api";

export type JobStatus = {
  id: string;
  label: string;
  status: string;
  returncode: number | null;
  started_at: number;
  ended_at: number | null;
  lines: string[];
  line_count: number;
  command_index: number;
  command_total: number;
  stage: string | null;
  progress_current: number | null;
  progress_total: number | null;
  progress_message: string | null;
  eta_seconds: number | null;
};

type JobConsoleProps = {
  jobId: string | null;
  onDone?: (status: JobStatus) => void;
  onUpdate?: (status: JobStatus) => void;
};

const TERMINAL_STATUSES = ["complete", "error", "cancelled"];

export default function JobConsole({ jobId, onDone, onUpdate }: JobConsoleProps) {
  const [lines, setLines] = useState<string[]>([]);
  const [status, setStatus] = useState<JobStatus | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const cursorRef = useRef(0);
  const onDoneRef = useRef(onDone);
  const onUpdateRef = useRef(onUpdate);

  useEffect(() => {
    onDoneRef.current = onDone;
  }, [onDone]);

  useEffect(() => {
    onUpdateRef.current = onUpdate;
  }, [onUpdate]);

  useEffect(() => {
    if (!jobId) return;
    cursorRef.current = 0;
    setLines([]);
    setStatus(null);
    setCancelling(false);
  }, [jobId]);

  useEffect(() => {
    if (!jobId) return;
    let active = true;
    let delay = 1000;

    const poll = async () => {
      try {
        const resp = await getJson<JobStatus>(`/api/jobs/${jobId}?from_line=${cursorRef.current}`);
        if (!active) return;
        cursorRef.current = resp.line_count;
        if (resp.lines.length) {
          setLines((prev) => [...prev, ...resp.lines]);
          delay = 1000;
        }
        setStatus(resp);
        onUpdateRef.current?.(resp);
        if (TERMINAL_STATUSES.includes(resp.status)) {
          onDoneRef.current?.(resp);
          return;
        }
      } catch {
        if (!active) return;
      }
      delay = Math.min(delay * 1.5, 10000);
      setTimeout(poll, delay);
    };

    poll();
    return () => {
      active = false;
    };
  }, [jobId]);

  const handleCancel = async () => {
    if (!jobId) return;
    setCancelling(true);
    try {
      await postJson(`/api/jobs/${jobId}/cancel`);
    } catch {
      setCancelling(false);
    }
  };

  if (!jobId) return null;

  const isRunning = !status || !TERMINAL_STATUSES.includes(status.status);
  const progressText =
    status?.progress_current != null && status?.progress_total != null
      ? `${status.progress_current}/${status.progress_total}`
      : status?.command_total != null && status.command_total > 1
        ? `${status.command_index}/${status.command_total}`
        : null;
  const stageText = status?.stage ?? null;

  return (
    <div className="job-console">
      <div className="job-console-header">
        <div style={{ display: "grid", gap: "0.15rem" }}>
          <strong>{status?.label ?? "Running job"}</strong>
          {(stageText || progressText) && (
            <span style={{ fontSize: "0.78rem", opacity: 0.85 }}>
              {stageText ?? "Running"}
              {progressText ? ` • ${progressText}` : ""}
            </span>
          )}
        </div>
        <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
          {isRunning && (
            <button
              className="button ghost"
              style={{ padding: "0.15rem 0.5rem", fontSize: "0.8rem" }}
              onClick={handleCancel}
              disabled={cancelling}
            >
              {cancelling ? "Stopping..." : "Stop"}
            </button>
          )}
          <span className={`status-tag ${status?.status ?? ""}`}>{status?.status ?? "running"}</span>
        </div>
      </div>
      <div className="job-console-body">
        {lines.map((line, idx) => (
          <div key={`${idx}-${line}`} className="job-line">
            {line}
          </div>
        ))}
        {!lines.length && <div className="job-line muted">Waiting for output...</div>}
      </div>
    </div>
  );
}
