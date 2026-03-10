import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import type { KindleSearchResult, KeepaSearchResult } from "../lib/types";

function statusBadge(result: KindleSearchResult): { label: string; className: string } {
  if (result.watchlist_active === false) {
    return { label: "unwatched", className: "chip muted" };
  }
  if (result.watchlist_active) {
    return { label: "tracked", className: "chip" };
  }
  if (result.alert_status === "dismissed") {
    return { label: "dismissed", className: "chip muted" };
  }
  if (result.alert_status === "promoted") {
    return { label: "tracked", className: "chip" };
  }
  if (result.alert_status) {
    return { label: result.alert_status, className: "chip accent" };
  }
  return { label: "new", className: "chip accent" };
}

function formatViews(n: number | null): string {
  if (n === null || n === undefined) return "";
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M views`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K views`;
  return `${n} views`;
}

const sectionHeaderStyle = {
  padding: "0.4rem 0.75rem",
  fontSize: "0.7rem",
  fontWeight: 600,
  textTransform: "uppercase" as const,
  letterSpacing: "0.05em",
  color: "var(--muted, #888)",
};

export default function BookSearchBar({
  onNavigate,
}: {
  onNavigate?: (topicId: number) => void;
}) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<KindleSearchResult[]>([]);
  const [keepaResults, setKeepaResults] = useState<KeepaSearchResult[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [keepaLoading, setKeepaLoading] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const keepaTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const doSearch = useCallback((q: string) => {
    if (q.trim().length < 2) {
      setResults([]);
      setOpen(false);
      return;
    }
    setLoading(true);
    getJson<{ items: KindleSearchResult[] }>(
      `/api/kindle/search?q=${encodeURIComponent(q.trim())}&limit=20`
    )
      .then((resp) => {
        setResults(resp.items);
        setOpen(true);
      })
      .catch(() => {
        setResults([]);
      })
      .finally(() => setLoading(false));
  }, []);

  const doKeepaSearch = useCallback((q: string) => {
    if (q.trim().length < 3) {
      setKeepaResults([]);
      return;
    }
    setKeepaLoading(true);
    getJson<{ items: KeepaSearchResult[] }>(
      `/api/kindle/search-keepa?q=${encodeURIComponent(q.trim())}&limit=10`
    )
      .then((resp) => {
        setKeepaResults(resp.items);
        setOpen(true);
      })
      .catch(() => {
        setKeepaResults([]);
      })
      .finally(() => setKeepaLoading(false));
  }, []);

  useEffect(() => {
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => doSearch(query), 300);
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [query, doSearch]);

  useEffect(() => {
    if (keepaTimerRef.current) clearTimeout(keepaTimerRef.current);
    keepaTimerRef.current = setTimeout(() => doKeepaSearch(query), 600);
    return () => {
      if (keepaTimerRef.current) clearTimeout(keepaTimerRef.current);
    };
  }, [query, doKeepaSearch]);

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const goToTopic = (topicId: number) => {
    setOpen(false);
    setQuery("");
    setKeepaResults([]);
    if (onNavigate) {
      onNavigate(topicId);
    } else {
      navigate(`/topics/${topicId}`);
    }
  };

  const handleRewatch = async (topicId: number) => {
    await postJson("/api/watchlist/add", { topic_ids: [topicId] });
    doSearch(query);
  };

  const handleTrack = async (result: KindleSearchResult) => {
    if (result.alert_id) {
      const resp = await postJson<{ topic_id: number }>(
        `/api/alerts/${result.alert_id}/promote`,
        { auto_setup: true }
      );
      goToTopic(resp.topic_id);
    } else {
      const resp = await postJson<{ topic_id: number }>("/api/topics", {
        title: result.title,
        category: "Books",
      });
      goToTopic(resp.topic_id);
    }
  };

  const hasLocalResults = results.length > 0;
  const hasKeepaResults = keepaResults.length > 0;
  const showDropdown = open && (hasLocalResults || hasKeepaResults || keepaLoading);

  return (
    <div ref={containerRef} style={{ position: "relative", marginBottom: "1rem" }}>
      <input
        type="text"
        placeholder="Search books by title, author, or ASIN..."
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onFocus={() => {
          if (results.length > 0 || keepaResults.length > 0) setOpen(true);
        }}
        style={{ width: "100%" }}
      />
      {(loading || keepaLoading) && (
        <span
          className="muted"
          style={{ position: "absolute", right: "0.75rem", top: "0.6rem", fontSize: "0.8rem" }}
        >
          searching...
        </span>
      )}
      {showDropdown && (
        <div
          className="card"
          style={{
            position: "absolute",
            top: "100%",
            left: 0,
            right: 0,
            zIndex: 50,
            maxHeight: "24rem",
            overflowY: "auto",
            padding: "0.25rem 0",
            marginTop: "0.25rem",
            boxShadow: "0 4px 16px rgba(0,0,0,0.25)",
          }}
        >
          {hasLocalResults && (
            <>
              <div style={sectionHeaderStyle}>Your Books</div>
              {results.map((r, idx) => {
                const badge = statusBadge(r);
                const isUnwatched = r.watchlist_active === false && r.topic_id;
                const hasTopicId = !!r.topic_id;

                return (
                  <div
                    key={`${r.source}-${r.book_id ?? r.title}-${idx}`}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      padding: "0.5rem 0.75rem",
                      borderBottom: "1px solid var(--border, #333)",
                      gap: "0.5rem",
                    }}
                  >
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontWeight: 600 }}>
                        {r.title}
                        {r.author && (
                          <span className="muted" style={{ fontWeight: 400 }}>
                            {" "} -- {r.author}
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: "0.8rem", display: "flex", gap: "0.5rem", alignItems: "center" }}>
                        <span className={badge.className}>{badge.label}</span>
                        {r.source === "tiktok" && <span className="chip muted">TikTok</span>}
                        {r.total_views ? (
                          <span className="muted">{formatViews(r.total_views)}</span>
                        ) : null}
                        {r.bsr_current ? (
                          <span className="muted">BSR #{Math.round(r.bsr_current).toLocaleString()}</span>
                        ) : null}
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: "0.35rem", flexShrink: 0 }}>
                      {hasTopicId && !isUnwatched && (
                        <button
                          className="button ghost"
                          style={{ fontSize: "0.8rem", padding: "0.2rem 0.5rem" }}
                          onClick={() => goToTopic(r.topic_id!)}
                        >
                          Open Topic
                        </button>
                      )}
                      {isUnwatched && (
                        <button
                          className="button"
                          style={{ fontSize: "0.8rem", padding: "0.2rem 0.5rem" }}
                          onClick={() => handleRewatch(r.topic_id!)}
                        >
                          Re-watch
                        </button>
                      )}
                      {!hasTopicId && (
                        <button
                          className="button"
                          style={{ fontSize: "0.8rem", padding: "0.2rem 0.5rem" }}
                          onClick={() => handleTrack(r)}
                        >
                          Track
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </>
          )}
          {(hasKeepaResults || keepaLoading) && (
            <>
              <div style={sectionHeaderStyle}>Search Amazon</div>
              {keepaLoading && !hasKeepaResults && (
                <div style={{ padding: "0.5rem 0.75rem" }}>
                  <span className="muted" style={{ fontSize: "0.8rem" }}>searching Amazon...</span>
                </div>
              )}
              {keepaResults.map((r, idx) => (
                <div
                  key={`keepa-${r.asin}-${idx}`}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    padding: "0.5rem 0.75rem",
                    borderBottom: "1px solid var(--border, #333)",
                    gap: "0.5rem",
                  }}
                >
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ fontWeight: 600 }}>
                      {r.title}
                      {r.author && (
                        <span className="muted" style={{ fontWeight: 400 }}>
                          {" "} -- {r.author}
                        </span>
                      )}
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: "0.35rem", flexShrink: 0 }}>
                    <button
                      className="button ghost"
                      style={{ fontSize: "0.8rem", padding: "0.2rem 0.5rem" }}
                      onClick={() => {
                        setOpen(false);
                        setQuery("");
                        setKeepaResults([]);
                        navigate(`/book/${r.asin}`);
                      }}
                    >
                      View
                    </button>
                  </div>
                </div>
              ))}
            </>
          )}
        </div>
      )}
      {open && query.trim().length >= 2 && !hasLocalResults && !hasKeepaResults && !loading && !keepaLoading && (
        <div
          className="card"
          style={{
            position: "absolute",
            top: "100%",
            left: 0,
            right: 0,
            zIndex: 50,
            padding: "0.75rem",
            marginTop: "0.25rem",
            boxShadow: "0 4px 16px rgba(0,0,0,0.25)",
          }}
        >
          <p className="muted">No books found for "{query}"</p>
        </div>
      )}
    </div>
  );
}
