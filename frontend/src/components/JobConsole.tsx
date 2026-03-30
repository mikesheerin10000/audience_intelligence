import { useEffect, useRef, useState } from "react";

import { ApiError, getJson, postJson } from "../lib/api";
import type { JobStatus } from "../lib/types";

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
      } catch (err) {
        if (!active) return;
        if (err instanceof ApiError && err.status === 404) {
          const missingMessage = "Job no longer exists on the server.";
          const missingStatus: JobStatus = {
            id: jobId,
            label: status?.label ?? "Running job",
            status: "error",
            returncode: null,
            started_at: status?.started_at ?? Date.now() / 1000,
            ended_at: Date.now() / 1000,
            lines: [...lines, missingMessage],
            line_count: cursorRef.current + 1,
            command_index: status?.command_index ?? 0,
            command_total: status?.command_total ?? 0,
            stage: "Missing job",
            progress_current: null,
            progress_total: null,
            progress_message: missingMessage,
            eta_seconds: null,
          };
          setLines((prev) => (prev.includes(missingMessage) ? prev : [...prev, missingMessage]));
          setStatus(missingStatus);
          onUpdateRef.current?.(missingStatus);
          onDoneRef.current?.(missingStatus);
          return;
        }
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
