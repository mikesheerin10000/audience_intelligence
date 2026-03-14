import { useEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";

import { postJson } from "../lib/api";

const NOTE_AUTOSAVE_DELAY_MS = 700;
const NOTE_SAVED_STATUS_RESET_MS = 2000;
const BOOK_NOTE_MAX_LENGTH = 10_000;
const visuallyHiddenLabelStyle: CSSProperties = {
  position: "absolute",
  width: 1,
  height: 1,
  padding: 0,
  margin: -1,
  overflow: "hidden",
  clip: "rect(0, 0, 0, 0)",
  whiteSpace: "nowrap",
  border: 0,
};

type NoteSaveState = "idle" | "saving" | "saved" | "error";
type PersistNoteOptions = {
  asinOverride?: string | null;
  keepalive?: boolean;
  updateUi?: boolean;
};

export type BookNoteSaveResponse = {
  note: string | null;
  note_updated_at: string | null;
};

type BookNoteCardProps = {
  asin: string;
  note: string | null;
  onSaved?: (next: BookNoteSaveResponse) => void;
  className?: string;
  style?: CSSProperties;
};

export default function BookNoteCard({
  asin,
  note,
  onSaved,
  className = "card",
  style,
}: BookNoteCardProps) {
  const [noteDraft, setNoteDraft] = useState(note ?? "");
  const [noteSaveState, setNoteSaveState] = useState<NoteSaveState>("idle");
  const noteSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const noteSaveStatusTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latestSaveRequestRef = useRef(0);
  const pendingNoteSaveRef = useRef<string | null>(null);
  const savedNoteRef = useRef(note ?? "");
  const noteDraftRef = useRef(note ?? "");
  const activeAsinRef = useRef<string | null>(asin);
  const isMountedRef = useRef(true);

  useEffect(() => {
    const previousAsin = activeAsinRef.current;
    if (previousAsin && previousAsin !== asin) {
      flushNoteSave({
        asinOverride: previousAsin,
        keepalive: true,
        updateUi: false,
      });
      pendingNoteSaveRef.current = null;
      latestSaveRequestRef.current += 1;
      clearNoteSaveStatusTimer();
      setNoteSaveState("idle");
    }
    activeAsinRef.current = asin;
  }, [asin]);

  useEffect(() => {
    const nextNote = note ?? "";
    const hasLocalEdits = (
      noteDraftRef.current !== savedNoteRef.current
      || pendingNoteSaveRef.current !== null
      || noteSaveTimerRef.current !== null
    );

    // Parent refreshes can re-send the saved note while the user is typing.
    // Preserve the local draft until the editor is back in sync or the user saves.
    if (hasLocalEdits && nextNote !== noteDraftRef.current) {
      return;
    }

    if (
      nextNote === savedNoteRef.current
      && nextNote === noteDraftRef.current
      && pendingNoteSaveRef.current === null
      && noteSaveTimerRef.current === null
    ) {
      return;
    }

    if (noteSaveTimerRef.current) {
      clearTimeout(noteSaveTimerRef.current);
      noteSaveTimerRef.current = null;
    }
    clearNoteSaveStatusTimer();
    pendingNoteSaveRef.current = null;
    savedNoteRef.current = nextNote;
    noteDraftRef.current = nextNote;
    setNoteDraft(nextNote);
    setNoteSaveState("idle");
  }, [asin, note]);

  useEffect(() => {
    return () => {
      isMountedRef.current = false;
      clearNoteSaveStatusTimer();
      flushNoteSave({
        asinOverride: activeAsinRef.current,
        keepalive: true,
        updateUi: false,
      });
    };
  }, []);

  function clearNoteSaveStatusTimer() {
    if (noteSaveStatusTimerRef.current) {
      clearTimeout(noteSaveStatusTimerRef.current);
      noteSaveStatusTimerRef.current = null;
    }
  }

  function shouldPersistNote(nextNote: string) {
    return nextNote !== savedNoteRef.current && nextNote !== pendingNoteSaveRef.current;
  }

  async function persistNote(nextNote: string, options: PersistNoteOptions = {}) {
    const targetAsin = options.asinOverride ?? activeAsinRef.current;
    if (!targetAsin) return;
    const updateUi = options.updateUi ?? true;
    let requestId: number | null = null;

    clearNoteSaveStatusTimer();
    if (updateUi) {
      requestId = latestSaveRequestRef.current + 1;
      latestSaveRequestRef.current = requestId;
      pendingNoteSaveRef.current = nextNote;
      if (isMountedRef.current) {
        setNoteSaveState("saving");
      }
    }

    try {
      const resp = await postJson<BookNoteSaveResponse>(
        `/api/kindle/book/${targetAsin}/note`,
        { note: nextNote },
        options.keepalive ? { keepalive: true } : undefined,
      );
      if (!updateUi) return;
      if (
        requestId == null ||
        requestId !== latestSaveRequestRef.current ||
        targetAsin !== activeAsinRef.current ||
        !isMountedRef.current
      ) {
        return;
      }

      pendingNoteSaveRef.current = null;
      const savedNote = resp.note ?? "";
      savedNoteRef.current = savedNote;
      if (nextNote.trim() === "") {
        noteDraftRef.current = savedNote;
        setNoteDraft(savedNote);
      }
      onSaved?.(resp);
      setNoteSaveState("saved");
      noteSaveStatusTimerRef.current = setTimeout(() => {
        noteSaveStatusTimerRef.current = null;
        if (
          isMountedRef.current &&
          requestId === latestSaveRequestRef.current &&
          targetAsin === activeAsinRef.current
        ) {
          setNoteSaveState("idle");
        }
      }, NOTE_SAVED_STATUS_RESET_MS);
    } catch (_err) {
      if (
        !updateUi ||
        requestId == null ||
        requestId !== latestSaveRequestRef.current ||
        targetAsin !== activeAsinRef.current ||
        !isMountedRef.current
      ) {
        return;
      }
      pendingNoteSaveRef.current = null;
      setNoteSaveState("error");
    }
  }

  function scheduleNoteSave(nextNote: string) {
    if (noteSaveTimerRef.current) clearTimeout(noteSaveTimerRef.current);
    noteSaveTimerRef.current = setTimeout(() => {
      noteSaveTimerRef.current = null;
      if (shouldPersistNote(nextNote)) void persistNote(nextNote);
    }, NOTE_AUTOSAVE_DELAY_MS);
  }

  function flushNoteSave(options: PersistNoteOptions = {}) {
    if (noteSaveTimerRef.current) {
      clearTimeout(noteSaveTimerRef.current);
      noteSaveTimerRef.current = null;
    }
    if (shouldPersistNote(noteDraftRef.current)) {
      void persistNote(noteDraftRef.current, options);
    }
  }

  return (
    <div className={className} style={style}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: "0.75rem",
          marginBottom: "0.5rem",
          flexWrap: "wrap",
        }}
      >
        <h3 style={{ margin: 0 }}>Book notes</h3>
        <span aria-live="polite" className="muted" style={{ fontSize: "0.85rem" }}>
          {noteSaveState === "saving"
            ? "Saving..."
            : noteSaveState === "saved"
              ? "Saved"
              : noteSaveState === "error"
                ? "Save failed"
                : "Auto-saves"}
        </span>
      </div>
      <label htmlFor={`book-note-${asin}`} style={visuallyHiddenLabelStyle}>
        Book notes
      </label>
      <textarea
        id={`book-note-${asin}`}
        value={noteDraft}
        onChange={(event) => {
          const nextValue = event.target.value;
          noteDraftRef.current = nextValue;
          setNoteDraft(nextValue);
          clearNoteSaveStatusTimer();
          setNoteSaveState("idle");
          scheduleNoteSave(nextValue);
        }}
        onBlur={() => flushNoteSave()}
        maxLength={BOOK_NOTE_MAX_LENGTH}
        rows={5}
        placeholder="Add your notes for this book..."
        style={{ width: "100%", resize: "vertical" }}
      />
    </div>
  );
}
