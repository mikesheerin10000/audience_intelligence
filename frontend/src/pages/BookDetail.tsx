import { useEffect, useRef, useState } from "react";
import { useParams, useNavigate, useLocation } from "react-router-dom";
import { getJson, postJson } from "../lib/api";
import { CORR_SOURCE_LABELS } from "../lib/format";
import type { BookCategory, BookFullResponse } from "../lib/types";
import Breadcrumb from "../components/Breadcrumb";
import LineChart from "../components/LineChart";
import ChartBoundary from "../components/ChartBoundary";

const NOTE_AUTOSAVE_DELAY_MS = 700;
const NOTE_SAVED_STATUS_RESET_MS = 2000;
const BOOK_NOTE_MAX_LENGTH = 10_000;
const visuallyHiddenLabelStyle = {
  position: "absolute",
  width: 1,
  height: 1,
  padding: 0,
  margin: -1,
  overflow: "hidden",
  clip: "rect(0, 0, 0, 0)",
  whiteSpace: "nowrap",
  border: 0,
} as const;

type NoteSaveState = "idle" | "saving" | "saved" | "error";
type PersistNoteOptions = {
  asinOverride?: string | null;
  keepalive?: boolean;
  updateUi?: boolean;
};

export default function BookDetail() {
  const { asin } = useParams<{ asin: string }>();
  const navigate = useNavigate();
  const location = useLocation();
  const [data, setData] = useState<BookFullResponse & { latest_snapshot?: string | null } | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [instagramLoading, setInstagramLoading] = useState(false);
  const [instagramError, setInstagramError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [acting, setActing] = useState(false);
  const [noteDraft, setNoteDraft] = useState("");
  const [noteSaveState, setNoteSaveState] = useState<NoteSaveState>("idle");
  const noteSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const noteSaveStatusTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latestSaveRequestRef = useRef(0);
  const pendingNoteSaveRef = useRef<string | null>(null);
  const savedNoteRef = useRef("");
  const noteDraftRef = useRef("");
  const activeAsinRef = useRef<string | null>(asin ?? null);
  const isMountedRef = useRef(true);

  const navState = (location.state as { returnTo?: string; returnLabel?: string } | null) ?? null;
  const isSafeReturnTo = (value: string | undefined): value is string =>
    !!value && value.startsWith("/") && !value.startsWith("//");

  useEffect(() => {
    if (!asin) return;
    setLoading(true);
    setError(null);
    getJson<BookFullResponse & { latest_snapshot?: string | null }>(`/api/kindle/book/${asin}/summary`)
      .then(setData)
      .catch(() => {
        return getJson<BookFullResponse>(`/api/kindle/book/${asin}/full`)
          .then(setData);
      })
      .catch((err) => setError(err.message || "Failed to load book details"))
      .finally(() => setLoading(false));
  }, [asin]);

  useEffect(() => {
    const nextAsin = asin ?? null;
    const previousAsin = activeAsinRef.current;
    if (previousAsin && previousAsin !== nextAsin) {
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
    activeAsinRef.current = nextAsin;
  }, [asin]);

  useEffect(() => {
    if (!data) return;
    const nextNote = data.book.note ?? "";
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
  }, [data?.book.id]);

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
      const resp = await postJson<{ note: string | null; note_updated_at: string | null }>(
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
      setData((prev) => (
        prev
          ? {
            ...prev,
            book: {
              ...prev.book,
              note: resp.note,
              note_updated_at: resp.note_updated_at,
            },
          }
          : prev
      ));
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

  async function handleRefreshKeepa() {
    if (!asin || refreshing) return;
    setRefreshing(true);
    try {
      const fresh = await getJson<BookFullResponse>(`/api/kindle/book/${asin}/full?refresh=true`);
      setData({ ...fresh, latest_snapshot: new Date().toISOString().slice(0, 10) });
    } catch (err: any) {
      setError(err.message || "Refresh failed");
    } finally {
      setRefreshing(false);
    }
  }

  async function handleTrack() {
    if (!data || acting) return;
    setActing(true);
    try {
      if (data.alert?.topic_id) {
        navigate(`/topics/${data.alert.topic_id}`);
      } else if (data.alert) {
        const res = await postJson<{ topic_id: number; job_id?: string | null }>(
          `/api/alerts/${data.alert.id}/promote`,
          { auto_setup: true }
        );
        const params = res.job_id ? `?job_id=${res.job_id}` : "";
        navigate(`/topics/${res.topic_id}${params}`);
      } else {
        const res = await postJson<{ topic_id: number }>("/api/topics", { title: data.book.title, category: "Books" });
        navigate(`/topics/${res.topic_id}`);
      }
    } catch (err: any) {
      setError(err.message || "Track action failed");
    } finally {
      setActing(false);
    }
  }

  async function handleDismiss() {
    if (!data?.alert || acting) return;
    setActing(true);
    try {
      await postJson(`/api/alerts/${data.alert.id}/status`, { status: "dismissed" });
      setData((prev) => (
        prev
          ? {
            ...prev,
            alert: prev.alert ? { ...prev.alert, status: "dismissed" } : prev.alert,
          }
          : prev
      ));
    } catch (err: any) {
      setError(err.message || "Dismiss action failed");
    } finally {
      setActing(false);
    }
  }

  async function handleRefreshInstagram() {
    if (!asin || instagramLoading) return;
    setInstagramLoading(true);
    setInstagramError(null);
    try {
      const resp = await postJson<{
        instagram: Record<string, unknown>;
        corroboration?: Record<string, unknown>;
      }>(`/api/kindle/book/${asin}/instagram/refresh`, {});
      setData((prev) => {
        if (!prev) return prev;
        const nextCorroboration = resp.corroboration ?? {
          ...(prev.corroboration || {}),
          instagram: resp.instagram,
        };
        return {
          ...prev,
          corroboration: nextCorroboration,
        };
      });
    } catch (err: any) {
      setInstagramError(err.message || "Instagram refresh failed");
    } finally {
      setInstagramLoading(false);
    }
  }

  if (loading) {
    return (
      <div style={{ padding: "2rem" }}>
        <h2>Loading book details...</h2>
        <p className="muted">This may take 5-10 seconds while we gather data from multiple sources.</p>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div style={{ padding: "2rem" }}>
        <h2>Error</h2>
        <p style={{ color: "var(--color-danger, #e53e3e)" }}>{error || "Book not found"}</p>
        <button className="button ghost" onClick={() => navigate(isSafeReturnTo(navState?.returnTo) ? navState.returnTo : "/kindle")}>Go back</button>
      </div>
    );
  }

  const {
    book,
    categories,
    category_note: categoryNote,
    corroboration,
    alert,
  } = data;
  const instagramCorroboration = isRecord(corroboration)
    ? asRecord(corroboration.instagram)
    : null;

  return (
    <div style={{ padding: "1.5rem", maxWidth: 960 }}>
      <Breadcrumb crumbs={[
        { label: navState?.returnLabel ?? "Kindle", to: isSafeReturnTo(navState?.returnTo) ? navState.returnTo : "/kindle" },
        { label: book.title },
      ]} />
      <h2 style={{ marginBottom: "0.25rem" }}>{book.title}</h2>
      {book.author && <p className="muted" style={{ margin: "0 0 0.75rem" }}>{book.author}</p>}

      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginBottom: "1rem" }}>
        {book.price != null && <span className="chip">${book.price.toFixed(2)}</span>}
        {book.kindle_unlimited && <span className="chip" style={{ background: "#FF9900", color: "#000" }}>KU</span>}
        {book.star_rating != null && <span className="chip">{book.star_rating.toFixed(1)} stars</span>}
        {book.review_count != null && <span className="chip">{book.review_count.toLocaleString()} reviews</span>}
      </div>

      {/* Actions */}
      <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", marginBottom: "1.5rem" }}>
        <button className="button" onClick={handleTrack} disabled={acting}>
          {acting ? "Working..." : alert?.topic_id ? "Open Topic" : "Track"}
        </button>
        <button className="button ghost" onClick={handleRefreshKeepa} disabled={refreshing}>
          {refreshing ? "Refreshing..." : "Refresh from Keepa"}
        </button>
        {alert && alert.status !== "dismissed" && (
          <button className="button ghost" onClick={handleDismiss} disabled={acting}>
            Dismiss
          </button>
        )}
        {alert?.status === "dismissed" && <span className="chip muted">Dismissed</span>}
        {data.latest_snapshot && (
          <span className="chip muted" style={{ fontSize: "0.8rem" }}>
            Data as of {data.latest_snapshot}
          </span>
        )}
      </div>

      <div className="card" style={{ padding: "1rem", marginBottom: "1.5rem" }}>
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
        <label
          htmlFor="book-note"
          style={visuallyHiddenLabelStyle}
        >
          Book notes
        </label>
        <textarea
          id="book-note"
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

      {/* BSR Charts */}
      {categories.length > 0 && (
        <div style={{ marginBottom: "1.5rem" }}>
          <h3 style={{ marginBottom: "0.75rem" }}>BSR by Category</h3>
          {categoryNote && (
            <p className="muted" style={{ margin: "0 0 0.75rem" }}>
              {categoryNote}
            </p>
          )}
          <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
            {categories.map((cat) => (
              <CategoryChartCard
                key={cat.category_id}
                title={cat.category_name}
                subtitle={cat.note ?? null}
                dataPoints={cat.data_points}
                timeline={cat.timeline}
              />
            ))}
          </div>
        </div>
      )}

      <InstagramCorroborationCard
        instagram={instagramCorroboration}
        loading={instagramLoading}
        error={instagramError}
        onRefresh={handleRefreshInstagram}
      />

      {/* Corroboration */}
      {corroboration && Object.keys(corroboration).length > 0 && (
        <CorroborationSection corroboration={corroboration} />
      )}
    </div>
  );
}

type CategoryChartCardProps = {
  title: string;
  subtitle?: string | null;
  dataPoints: number;
  timeline: BookCategory["timeline"];
};

function CategoryChartCard({
  title,
  subtitle = null,
  dataPoints,
  timeline,
}: CategoryChartCardProps) {
  const labels = timeline.map((point) => point.snapshot_date);
  const values = timeline.map((point) => point.bsr);
  const allPositive = values.every((value) => value > 0);

  return (
    <div className="card" style={{ padding: "1rem" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: "0.5rem", gap: "1rem" }}>
        <strong>{title}</strong>
        <span className="muted" style={{ fontSize: "0.8rem", whiteSpace: "nowrap" }}>
          {dataPoints} data points
        </span>
      </div>
      {subtitle && (
        <p className="muted" style={{ margin: "0 0 0.5rem", fontSize: "0.85rem" }}>
          {subtitle}
        </p>
      )}
      <ChartBoundary>
        <LineChart
          labels={labels}
          series={[{ label: "BSR", data: values, borderColor: "#FF9900" }]}
          yReverse
          yLog={allPositive}
          height={220}
        />
      </ChartBoundary>
    </div>
  );
}

function CorroborationSection({ corroboration }: { corroboration: Record<string, unknown> }) {
  const sources = Object.entries(corroboration).filter(
    ([key]) => key !== "spiking_categories" && key !== "instagram",
  );
  if (sources.length === 0) return null;

  return (
    <details style={{ marginBottom: "1.5rem" }}>
      <summary style={{ cursor: "pointer", fontWeight: 600, marginBottom: "0.5rem" }}>
        Corroboration ({sources.length} {sources.length === 1 ? "source" : "sources"})
      </summary>
      <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
        {sources.map(([key, val]) => {
          const label = CORR_SOURCE_LABELS[key] || key;
          const d = val as Record<string, unknown>;
          return (
            <div key={key} className="card" style={{ padding: "0.5rem 0.75rem" }}>
              <strong style={{ fontSize: "0.85rem" }}>{label}</strong>
              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginTop: "0.2rem", fontSize: "0.85rem" }}>
                {key === "google_trends" && (
                  <>
                    {d.recent_avg != null && <span>Recent avg: <strong>{Number(d.recent_avg).toFixed(0)}</strong></span>}
                    {d.data_points != null && <span className="muted">{String(d.data_points)} data points</span>}
                  </>
                )}
                {key === "wikipedia" && (
                  <>
                    {d.avg_daily_views != null && <span>Avg daily views: <strong>{Number(d.avg_daily_views).toLocaleString()}</strong></span>}
                    {d.total_views != null && <span>Total (30d): <strong>{Number(d.total_views).toLocaleString()}</strong></span>}
                  </>
                )}
                {key === "reddit" && (
                  <>
                    {d.recent_posts != null && <span>Recent posts: <strong>{String(d.recent_posts)}</strong></span>}
                    {d.unique_subreddits != null && <span>Subreddits: <strong>{String(d.unique_subreddits)}</strong></span>}
                  </>
                )}
                {key === "tiktok" && (
                  <>
                    {d.recent_posts != null && <span>Recent posts: <strong>{String(d.recent_posts)}</strong></span>}
                    {d.total_views != null && <span>Total views: <strong>{Number(d.total_views).toLocaleString()}</strong></span>}
                    {d.unique_creators != null && <span>Creators: <strong>{String(d.unique_creators)}</strong></span>}
                  </>
                )}
                {!["google_trends", "wikipedia", "reddit", "tiktok", "kindle"].includes(key) && (
                  <pre style={{ fontSize: "0.75rem", whiteSpace: "pre-wrap", margin: 0 }}>
                    {JSON.stringify(d, null, 2)}
                  </pre>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </details>
  );
}

type InstagramCorroborationCardProps = {
  instagram: Record<string, unknown> | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
};

function InstagramCorroborationCard({
  instagram,
  loading,
  error,
  onRefresh,
}: InstagramCorroborationCardProps) {
  const status = typeof instagram?.status === "string" ? instagram.status : null;
  const generatedHashtags = toStringList(instagram?.generated_hashtags);
  const matchedHashtags = toRecordList(instagram?.matched_hashtags);
  const topPosts = toRecordList(instagram?.top_posts);
  const summary = asRecord(instagram?.summary);
  const refreshedAt =
    typeof instagram?.refreshed_at === "string" ? instagram.refreshed_at : null;

  return (
    <div className="card" style={{ padding: "1rem", marginBottom: "1.5rem" }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          gap: "1rem",
          alignItems: "flex-start",
          flexWrap: "wrap",
        }}
      >
        <div>
          <h3 style={{ margin: 0 }}>Instagram corroboration</h3>
          <p className="muted" style={{ margin: "0.35rem 0 0" }}>
            Book-specific Instagram evidence generated from exact-match hashtags.
          </p>
        </div>
        <button className="button ghost" onClick={onRefresh} disabled={loading}>
          {loading
            ? "Loading Instagram..."
            : instagram
              ? "Refresh Instagram"
              : "Load Instagram corroboration"}
        </button>
      </div>

      {loading && (
        <p className="muted" style={{ marginTop: "0.75rem" }}>
          Generating hashtags and searching Instagram...
        </p>
      )}

      {error && (
        <div className="callout error" style={{ marginTop: "0.75rem" }}>
          <strong>Instagram refresh failed.</strong>
          <span>{error}</span>
        </div>
      )}

      {!loading && !instagram && !error && (
        <p className="muted" style={{ marginTop: "0.75rem" }}>
          Load Instagram corroboration when you want book-specific supporting evidence.
        </p>
      )}

      {status === "unavailable" && (
        <p className="muted" style={{ marginTop: "0.75rem" }}>
          Instagram corroboration is unavailable in this environment.
        </p>
      )}

      {status === "empty" && (
        <p className="muted" style={{ marginTop: "0.75rem" }}>
          No meaningful Instagram signal was found for the generated hashtags.
        </p>
      )}

      {status === "error" && !error && (
        <p className="muted" style={{ marginTop: "0.75rem" }}>
          Instagram corroboration could not be refreshed right now. Try again.
        </p>
      )}

      {instagram && status === "ready" && (
        <div style={{ marginTop: "0.9rem", display: "flex", flexDirection: "column", gap: "0.9rem" }}>
          {generatedHashtags.length > 0 && (
            <div>
              <strong style={{ fontSize: "0.85rem" }}>Generated hashtags</strong>
              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem", marginTop: "0.45rem" }}>
                {generatedHashtags.map((tag) => (
                  <span key={tag} className="chip muted">#{tag}</span>
                ))}
              </div>
            </div>
          )}

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
              gap: "0.5rem",
            }}
          >
            <MetricTile
              label="Sample posts"
              value={summary && summary.sample_post_count != null ? String(summary.sample_post_count) : "--"}
            />
            <MetricTile
              label="Total likes"
              value={summary && summary.total_likes != null ? Number(summary.total_likes).toLocaleString() : "--"}
            />
            <MetricTile
              label="Total comments"
              value={summary && summary.total_comments != null ? Number(summary.total_comments).toLocaleString() : "--"}
            />
            <MetricTile
              label="Creators"
              value={summary && summary.unique_creators != null ? String(summary.unique_creators) : "--"}
            />
          </div>

          {matchedHashtags.length > 0 && (
            <div>
              <strong style={{ fontSize: "0.85rem" }}>Matched hashtags</strong>
              <div style={{ display: "flex", flexDirection: "column", gap: "0.4rem", marginTop: "0.45rem" }}>
                {matchedHashtags.map((item, index) => (
                  <div
                    key={`${String(item.hashtag || "hashtag")}-${index}`}
                    className="card inner"
                    style={{ padding: "0.6rem 0.75rem" }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", gap: "1rem", flexWrap: "wrap" }}>
                      <strong>#{String(item.hashtag || "")}</strong>
                      <span className="muted" style={{ fontSize: "0.85rem" }}>
                        {Number(item.media_count || 0).toLocaleString()} media · {String(item.sample_post_count || 0)} sampled posts
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {topPosts.length > 0 && (
            <div>
              <strong style={{ fontSize: "0.85rem" }}>Top posts</strong>
              <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem", marginTop: "0.45rem" }}>
                {topPosts.map((post, index) => (
                  <div
                    key={`${String(post.id || "post")}-${index}`}
                    className="card inner"
                    style={{ padding: "0.75rem" }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", gap: "1rem", flexWrap: "wrap" }}>
                      <strong>{String(post.author || "Unknown creator")}</strong>
                      <span className="muted" style={{ fontSize: "0.85rem" }}>
                        {Number(post.likes || 0).toLocaleString()} likes · {Number(post.comments || 0).toLocaleString()} comments
                      </span>
                    </div>
                    {typeof post.caption === "string" && post.caption.length > 0 && (
                      <p style={{ margin: "0.45rem 0 0", fontSize: "0.9rem" }}>
                        {String(post.caption)}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {refreshedAt && (
            <p className="muted" style={{ margin: 0, fontSize: "0.8rem" }}>
              Last checked {refreshedAt}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function MetricTile({ label, value }: { label: string; value: string }) {
  return (
    <div className="card inner" style={{ padding: "0.65rem 0.75rem" }}>
      <div className="muted" style={{ fontSize: "0.75rem", marginBottom: "0.2rem" }}>
        {label}
      </div>
      <strong>{value}</strong>
    </div>
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return isRecord(value) ? value : null;
}

function toStringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === "string");
}

function toRecordList(value: unknown): Record<string, unknown>[] {
  if (!Array.isArray(value)) return [];
  return value.filter(isRecord);
}
