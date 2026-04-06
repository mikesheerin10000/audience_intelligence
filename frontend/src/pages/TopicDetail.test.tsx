import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
import TopicDetail from "./TopicDetail";
import { useNavigate } from "react-router-dom";

function jsonResponse(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

function buildTopicResponse(overrides: Record<string, unknown> = {}) {
  return {
    id: 3380,
    slug: "fourth-wing",
    display_name: "Fourth Wing",
    description: "Dragon school.",
    category: "Books",
    subcategory: null,
    tags: null,
    status: "active",
    source_config: {
      keepa: {
        asins: {
          A000FIRST: "Fourth Wing",
        },
      },
    },
    first_detected: "2026-03-01T12:00:00+00:00",
    updated_at: "2026-03-14T12:00:00+00:00",
    primary_asin: "A000FIRST",
    book_note: "Lead with adaptation heat",
    book_note_updated_at: "2026-03-14T12:05:00+00:00",
    ai_digest: null,
    ai_corroboration: null,
    current_ai_digest: null,
    current_ai_corroboration: null,
    current_corroboration: null,
    current_corroboration_updated_at: null,
    web_intel_alert_id: null,
    web_intel_summary: null,
    ...overrides,
  };
}

function buildMetricPoint(overrides: Record<string, unknown> = {}) {
  return {
    source: "kindle",
    metric_name: "bsr_A000FIRST",
    snapshot_date: "2026-03-10",
    metric_value: 150,
    metadata: {
      asin: "A000FIRST",
      book_title: "Fourth Wing",
      metric_detail: "best_seller_rank",
    },
    ...overrides,
  };
}

function todayLocalIsoDate() {
  const now = new Date();
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

async function renderTopicDetail(initialEntry = "/topics/3380") {
  let result: ReturnType<typeof render> | undefined;
  await act(async () => {
    result = render(
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route path="/topics/:topicId" element={<TopicDetail />} />
        </Routes>
      </MemoryRouter>,
    );
  });
  return result!;
}

function TopicNavButton({ to, label }: { to: string; label: string }) {
  const navigate = useNavigate();
  return <button onClick={() => navigate(to)}>{label}</button>;
}

function findTopicNoteSaveCall() {
  return (
    fetchSpy.mock.calls as Array<[string | URL | Request, RequestInit | undefined]>
  ).find((call) => {
    const [input, init] = call;
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
    return url.includes("/api/kindle/book/A000FIRST/note") && init?.method === "POST";
  });
}

let fetchSpy: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  invalidateCache();
  sessionStorage.clear();
  fetchSpy = vi.spyOn(globalThis, "fetch");
});

afterEach(() => {
  invalidateCache();
  sessionStorage.clear();
  vi.useRealTimers();
  fetchSpy.mockRestore();
});

describe("TopicDetail book notes", () => {
  it("renders persisted topic web intel when present", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({
          ai_digest: "Audience demand is broadening beyond romance-core readers.",
          web_intel_alert_id: 24819,
          web_intel_summary: "Trade coverage and reader chatter are both picking up.",
        }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    const aiBrief = await screen.findByText("Audience demand is broadening beyond romance-core readers.");
    const webIntel = await screen.findByText("Trade coverage and reader chatter are both picking up.");

    expect(screen.getByText(/AI Brief/)).toBeTruthy();
    expect(await screen.findByText(/Web Intelligence/)).toBeTruthy();
    expect(webIntel).toBeTruthy();
    expect(
      aiBrief.compareDocumentPosition(webIntel) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("counts corroboration sources consistently for topic AI Briefs", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({
          ai_digest: "AI Brief: Google Search is surfacing durable reader interest.",
          ai_corroboration: {
            serpapi_organic: {
              matched_results: 5,
              unique_domains: 3,
              items: [],
            },
          },
        }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    expect(await screen.findByText("AI Brief")).toBeTruthy();
    expect(screen.getByText("Based on 1 corroboration source.")).toBeTruthy();
    expect(
      screen.getByText("Google Search is surfacing durable reader interest."),
    ).toBeTruthy();
  });

  it("renders current corroboration and Goodreads evidence for tracked topics", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({
          ai_digest: "Goodreads shows 9,412 reviews and 512,881 ratings with an average rating of 4.58.",
          current_ai_digest: "Goodreads shows 9,412 reviews and 512,881 ratings with an average rating of 4.58.",
          current_ai_corroboration: {
            goodreads: {
              total_reviews: 9412,
              total_ratings: 512881,
              avg_rating: 4.58,
            },
          },
          ai_corroboration: {
            web_intel: {
              buzz_summary: "Historical promotion snapshot.",
            },
          },
          current_corroboration: {
            goodreads: {
              total_reviews: 9412,
              total_ratings: 512881,
              avg_rating: 4.58,
            },
            google_trends: {
              recent_avg: 58,
            },
          },
          current_corroboration_updated_at: `${todayLocalIsoDate()}T12:00:00`,
        }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    expect(await screen.findByText("Current corroboration")).toBeTruthy();
    expect(screen.getByText("Refreshed today")).toBeTruthy();
    expect(screen.getByText("Goodreads")).toBeTruthy();
    expect(screen.getByText("Reviews:")).toBeTruthy();
    expect(screen.getByText("512,881")).toBeTruthy();
  });

  it("keeps the historical alert AI brief fields separate from the current AI brief", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({
          ai_digest: "Historical promotion snapshot.",
          ai_corroboration: {
            web_intel: {
              buzz_summary: "Historical promotion snapshot.",
            },
          },
          current_ai_digest: "Current tracked corroboration summary.",
          current_ai_corroboration: {
            google_trends: {
              recent_avg: 58,
            },
          },
          current_corroboration: {
            google_trends: {
              recent_avg: 58,
            },
          },
          current_corroboration_updated_at: "2026-04-05T02:20:00+00:00",
        }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    expect(await screen.findByText("Current tracked corroboration summary.")).toBeTruthy();
    expect(screen.queryByText("Historical promotion snapshot.")).toBeNull();
  });

  it("shows a friendlier archived-topic message when detail history was pruned", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(
          { detail: "Archived topic has no usable detail history" },
          404,
        );
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      return jsonResponse({ items: [] });
    });

    await renderTopicDetail();

    expect(await screen.findByText("Archived topic detail unavailable.")).toBeTruthy();
    expect(
      screen.getByText("This archived topic no longer has retained detail history."),
    ).toBeTruthy();
  });

  it("hydrates topic web intel in the background when the topic links to an alert", async () => {
    let resolveRefresh: ((value: Response) => void) | null = null;

    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/dashboard/findings/web-intel") && method === "POST") {
        return new Promise((resolve) => {
          resolveRefresh = resolve;
        });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({
          web_intel_alert_id: 24819,
          web_intel_summary: null,
        }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    expect(await screen.findByText("Web Intelligence loading...")).toBeTruthy();

    const flushRefresh =
      resolveRefresh ??
      ((_response: Response) => {
        throw new Error("Expected topic web intelligence refresh resolver");
      });
    flushRefresh(
      new Response(
        JSON.stringify({
          items: [
            {
              alert_id: 24819,
              status: "ready",
              web_intel_summary: "Trade coverage and reader chatter are both picking up.",
            },
          ],
        }),
        {
          status: 200,
          headers: { "Content-Type": "application/json" },
        },
      ),
    );

    await waitFor(() => {
      expect(
        screen.getByText("Trade coverage and reader chatter are both picking up."),
      ).toBeTruthy();
    });
  });

  it("labels linked alert corroboration as a promotion snapshot", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/alerts/24819")) {
        return jsonResponse({
          id: 24819,
          topic_id: 3380,
          corroboration: {
            google_trends: { recent_avg: 48 },
            serpapi_news: { matched_results: 2, unique_sources: 2, items: [] },
          },
        });
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({
          web_intel_alert_id: 24819,
          web_intel_summary: "Still relevant.",
        }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail("/topics/3380?alert_id=24819");

    expect(await screen.findByText("Promotion snapshot")).toBeTruthy();
    expect(
      screen.getByText("Original corroboration captured when this finding was reviewed."),
    ).toBeTruthy();
  });

  it("shows the topic update time instead of a future latest-signal date", async () => {
    // relativeDate() extracts the YYYY-MM-DD prefix, then creates a local-time
    // Date from it and compares to new Date(). Use local dates so the day-diff
    // is always exactly 1, regardless of timezone.
    const now = new Date();
    const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
    const pad = (n: number) => String(n).padStart(2, "0");
    const updatedAt = `${yesterday.getFullYear()}-${pad(yesterday.getMonth() + 1)}-${pad(yesterday.getDate())}T12:00:00Z`;
    const future = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 13);
    const futureSignalDate = `${future.getFullYear()}-${pad(future.getMonth() + 1)}-${pad(future.getDate())}`;

    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({
          items: [
            {
              source: "google_trends",
              metric_name: "interest",
              metric_value: 72,
              snapshot_date: futureSignalDate,
            },
          ],
        });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({
          updated_at: updatedAt,
        }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    expect(await screen.findByText("Updated: 1d ago")).toBeTruthy();
    expect(screen.queryByText(`Updated: ${futureSignalDate}`)).toBeNull();
  });

  it("renders the linked book note editor and auto-saves edits", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse());
      }
      if (url.includes("/api/kindle/book/A000FIRST/note") && init?.method === "POST") {
        return jsonResponse({
          note: "Updated topic page note",
          note_updated_at: "2026-03-14T12:06:00+00:00",
        });
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    const textarea = await screen.findByLabelText("Book notes") as HTMLTextAreaElement;
    expect(textarea.value).toBe("Lead with adaptation heat");

    fireEvent.change(textarea, { target: { value: "Updated topic page note" } });

    await waitFor(() => {
      const noteCall = findTopicNoteSaveCall();
      expect(noteCall).toBeTruthy();
      expect(screen.getByText("Saved")).toBeTruthy();
    }, { timeout: 2000 });

    expect(findTopicNoteSaveCall()?.[1]).toMatchObject({
      method: "POST",
      body: JSON.stringify({ note: "Updated topic page note" }),
    });
  });

  it("hides the note editor when the topic has no linked book asin", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({
          source_config: { reddit: { queries: ["fourth wing"] } },
          primary_asin: null,
          book_note: null,
          book_note_updated_at: null,
        }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    await screen.findByRole("heading", { name: "Fourth Wing" });
    expect(screen.queryByLabelText("Book notes")).toBeNull();
    expect(screen.queryByText("Auto-saves")).toBeNull();
  });

  it("renders full linked-alert corroboration with a cleaned AI Brief instead of only Google Search evidence", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/alerts/24819") && init?.method !== "POST") {
        return jsonResponse({
          id: 24819,
          topic_id: 3380,
          corroboration: {
            ai_digest: {
              summary: "**AI Brief:** Readers are expanding this beyond core romantasy fandom.",
            },
            serpapi_organic: {
              matched_results: 7,
              unique_domains: 3,
              best_position: 2,
              items: [
                {
                  domain: "goodreads.com",
                  title: "Fourth Wing review roundup",
                  link: "https://www.goodreads.com/en/book/show/61431922",
                  snippet: "Readers are still driving discovery for the book.",
                  position: 2,
                  date: "2026-03-29",
                },
              ],
            },
            tiktok: {
              recent_posts: 20,
              total_views: 1087666,
              unique_creators: 20,
              top_posts: [
                {
                  id: "7350000000000000001",
                  author: "booktokreader",
                  desc: "Fourth Wing keeps showing up in recommendation videos",
                  views: 542000,
                  likes: 48100,
                },
              ],
            },
            reddit: {
              recent_posts: 2,
              unique_subreddits: 1,
            },
          },
        });
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({ ai_digest: null }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail("/topics/3380?alert_id=24819");

    expect(
      await screen.findByText("Readers are expanding this beyond core romantasy fandom."),
    ).toBeTruthy();
    fireEvent.click(await screen.findByText(/Corroboration \(2 sources\)/));

    expect(await screen.findByText("Google Search")).toBeTruthy();
    expect(screen.getByText("TikTok")).toBeTruthy();
    expect(screen.getByText("Matched pages:")).toBeTruthy();
    expect(screen.getByText("Domains:")).toBeTruthy();
    expect(screen.getByText("Best rank:")).toBeTruthy();
    expect(screen.getByText("goodreads.com")).toBeTruthy();
    expect(screen.queryByText("Reddit")).toBeNull();
  });

  it("does not render an empty corroboration card when all linked-alert sources are hidden", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/alerts/24819") && init?.method !== "POST") {
        return jsonResponse({
          id: 24819,
          topic_id: 3380,
          corroboration: {
            ai_digest: {
              summary: "**AI Brief:** Readers are expanding this beyond core romantasy fandom.",
            },
            reddit: {
              recent_posts: 2,
              unique_subreddits: 1,
            },
          },
        });
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({ ai_digest: null }));
      }
      return jsonResponse({});
    });

    const view = await renderTopicDetail("/topics/3380?alert_id=24819");

    expect(
      await screen.findByText("Readers are expanding this beyond core romantasy fandom."),
    ).toBeTruthy();
    expect(screen.queryByText(/Corroboration \(/)).toBeNull();
    expect(view.container.querySelector(".card:empty")).toBeNull();
  });
});

describe("TopicDetail Kindle BSR grouping", () => {
  it("shows one default overall Kindle chart and tucks other editions behind a disclosure", async () => {
    const metricItems = [
      buildMetricPoint({
        metric_name: "bsr_A000FIRST",
        snapshot_date: "2026-03-09",
        metric_value: 220,
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST",
        snapshot_date: "2026-03-10",
        metric_value: 150,
      }),
      buildMetricPoint({
        metric_name: "bsr_B000SECOND",
        snapshot_date: "2026-03-09",
        metric_value: 280,
        metadata: {
          asin: "B000SECOND",
          book_title: "Fourth Wing Special Edition",
          metric_detail: "best_seller_rank",
        },
      }),
      buildMetricPoint({
        metric_name: "bsr_B000SECOND",
        snapshot_date: "2026-03-10",
        metric_value: 200,
        metadata: {
          asin: "B000SECOND",
          book_title: "Fourth Wing Special Edition",
          metric_detail: "best_seller_rank",
        },
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST_cat_100",
        snapshot_date: "2026-03-09",
        metric_value: 10,
        metadata: {
          asin: "A000FIRST",
          category_id: "100",
          category_name: "Contemporary",
          metric_detail: "subcategory_bsr",
        },
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST_cat_100",
        snapshot_date: "2026-03-10",
        metric_value: 8,
        metadata: {
          asin: "A000FIRST",
          category_id: "100",
          category_name: "Contemporary",
          metric_detail: "subcategory_bsr",
        },
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST_cat_200",
        snapshot_date: "2026-03-09",
        metric_value: 6,
        metadata: {
          asin: "A000FIRST",
          category_id: "200",
          category_name: "Romantic Comedy",
          metric_detail: "subcategory_bsr",
        },
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST_cat_200",
        snapshot_date: "2026-03-10",
        metric_value: 5,
        metadata: {
          asin: "A000FIRST",
          category_id: "200",
          category_name: "Romantic Comedy",
          metric_detail: "subcategory_bsr",
        },
      }),
    ];

    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: metricItems });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse());
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    const kindleRegion = await screen.findByRole("region", { name: "Kindle signal charts" });
    expect(within(kindleRegion).getByText("Overall Kindle Store rank")).toBeTruthy();
    expect(within(kindleRegion).getByText("Category ranks")).toBeTruthy();
    const otherEditionsButton = within(kindleRegion).getByRole("button", { name: "Other editions (1)" });
    expect(otherEditionsButton).toBeTruthy();
    expect(otherEditionsButton.getAttribute("aria-expanded")).toBe("false");
    expect(otherEditionsButton.getAttribute("aria-controls")).toBeTruthy();
    expect(screen.queryByText("Fourth Wing Special Edition (B000SECOND)")).toBeNull();
    expect(within(kindleRegion).getByText("Kindle BSR -- Contemporary")).toBeTruthy();
    expect(within(kindleRegion).getByText("Kindle BSR -- Romantic Comedy")).toBeTruthy();
    expect(screen.getByRole("combobox", { name: "Signal time range" })).toBeTruthy();

    fireEvent.click(otherEditionsButton);
    expect(otherEditionsButton.getAttribute("aria-expanded")).toBe("true");
  });

  it("merges duplicate category labels and excludes Kindle Store from category ranks", async () => {
    const metricItems = [
      buildMetricPoint({
        metric_name: "bsr_A000FIRST",
        snapshot_date: "2026-02-01",
        metric_value: 150,
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST",
        snapshot_date: "2026-02-02",
        metric_value: 120,
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST_cat_10",
        snapshot_date: "2026-02-01",
        metric_value: 4000,
        metadata: {
          asin: "A000FIRST",
          category_id: "10",
          category_name: "Sports",
          metric_detail: "subcategory_bsr",
        },
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST_cat_10",
        snapshot_date: "2026-02-02",
        metric_value: 3800,
        metadata: {
          asin: "A000FIRST",
          category_id: "10",
          category_name: "Sports",
          metric_detail: "subcategory_bsr",
        },
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST_cat_11",
        snapshot_date: "2026-02-02",
        metric_value: 40,
        metadata: {
          asin: "A000FIRST",
          category_id: "11",
          category_name: "Sports",
          metric_detail: "subcategory_bsr",
        },
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST_cat_11",
        snapshot_date: "2026-02-03",
        metric_value: 3,
        metadata: {
          asin: "A000FIRST",
          category_id: "11",
          category_name: "Sports",
          metric_detail: "subcategory_bsr",
        },
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST_cat_12",
        snapshot_date: "2026-02-01",
        metric_value: 220,
        metadata: {
          asin: "A000FIRST",
          category_id: "12",
          category_name: "Kindle Store",
          metric_detail: "subcategory_bsr",
        },
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST_cat_12",
        snapshot_date: "2026-02-02",
        metric_value: 180,
        metadata: {
          asin: "A000FIRST",
          category_id: "12",
          category_name: "Kindle Store",
          metric_detail: "subcategory_bsr",
        },
      }),
    ];

    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: metricItems });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse());
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    expect(await screen.findByText("Category ranks")).toBeTruthy();
    expect(screen.getAllByText("Kindle BSR -- Sports")).toHaveLength(1);
    expect(screen.queryByText("Kindle BSR -- Kindle Store")).toBeNull();
  });

  it("falls back deterministically when no primary asin is present", async () => {
    const metricItems = [
      buildMetricPoint({
        metric_name: "bsr_Z000SECOND",
        snapshot_date: "2026-03-09",
        metric_value: 240,
        metadata: {
          asin: "Z000SECOND",
          book_title: "Fourth Wing Collector Edition",
          metric_detail: "best_seller_rank",
        },
      }),
      buildMetricPoint({
        metric_name: "bsr_Z000SECOND",
        snapshot_date: "2026-03-10",
        metric_value: 180,
        metadata: {
          asin: "Z000SECOND",
          book_title: "Fourth Wing Collector Edition",
          metric_detail: "best_seller_rank",
        },
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST",
        snapshot_date: "2026-03-09",
        metric_value: 220,
      }),
      buildMetricPoint({
        metric_name: "bsr_A000FIRST",
        snapshot_date: "2026-03-10",
        metric_value: 150,
      }),
    ];

    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({ items: metricItems });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({ items: [] });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({
          source_config: {
            keepa: {
              asins: {
                Z000SECOND: "Fourth Wing Collector Edition",
                A000FIRST: "Fourth Wing",
              },
            },
          },
          primary_asin: null,
          book_note: null,
          book_note_updated_at: null,
        }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    expect(await screen.findByText("Overall Kindle Store rank")).toBeTruthy();
    expect(screen.getAllByText("Overall Kindle Store rank")).toHaveLength(1);
    expect(screen.getByText("Other editions (1)")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Other editions (1)" }));

    expect(await screen.findByText("Fourth Wing Collector Edition (Z000SECOND)")).toBeTruthy();
    expect(screen.queryByText("Fourth Wing (A000FIRST)")).toBeNull();
  });

  it("resets the other editions disclosure when navigating between topics", async () => {
    const metricsByTopic: Record<string, unknown[]> = {
      "3380": [
        buildMetricPoint({
          metric_name: "bsr_A000FIRST",
          snapshot_date: "2026-03-09",
          metric_value: 220,
        }),
        buildMetricPoint({
          metric_name: "bsr_A000FIRST",
          snapshot_date: "2026-03-10",
          metric_value: 150,
        }),
        buildMetricPoint({
          metric_name: "bsr_B000SECOND",
          snapshot_date: "2026-03-09",
          metric_value: 280,
          metadata: {
            asin: "B000SECOND",
            book_title: "Fourth Wing Special Edition",
            metric_detail: "best_seller_rank",
          },
        }),
        buildMetricPoint({
          metric_name: "bsr_B000SECOND",
          snapshot_date: "2026-03-10",
          metric_value: 200,
          metadata: {
            asin: "B000SECOND",
            book_title: "Fourth Wing Special Edition",
            metric_detail: "best_seller_rank",
          },
        }),
      ],
      "3381": [
        buildMetricPoint({
          metric_name: "bsr_C000THIRD",
          snapshot_date: "2026-03-09",
          metric_value: 320,
          metadata: {
            asin: "C000THIRD",
            book_title: "Iron Flame",
            metric_detail: "best_seller_rank",
          },
        }),
        buildMetricPoint({
          metric_name: "bsr_C000THIRD",
          snapshot_date: "2026-03-10",
          metric_value: 240,
          metadata: {
            asin: "C000THIRD",
            book_title: "Iron Flame",
            metric_detail: "best_seller_rank",
          },
        }),
        buildMetricPoint({
          metric_name: "bsr_D000FOURTH",
          snapshot_date: "2026-03-09",
          metric_value: 440,
          metadata: {
            asin: "D000FOURTH",
            book_title: "Iron Flame Deluxe Edition",
            metric_detail: "best_seller_rank",
          },
        }),
        buildMetricPoint({
          metric_name: "bsr_D000FOURTH",
          snapshot_date: "2026-03-10",
          metric_value: 360,
          metadata: {
            asin: "D000FOURTH",
            book_title: "Iron Flame Deluxe Edition",
            metric_detail: "best_seller_rank",
          },
        }),
      ],
    };

    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const match = url.match(/\/api\/topics\/(\d+)/);
      const topicId = match?.[1];
      if (topicId && url.includes(`/api/topics/${topicId}/metrics`)) {
        return jsonResponse({ items: metricsByTopic[topicId] ?? [] });
      }
      if (topicId && url.includes(`/api/topics/${topicId}/latest-signals`)) {
        return jsonResponse({ items: [] });
      }
      if (topicId && url.includes(`/api/topics/${topicId}/watchlist`)) {
        return jsonResponse({ is_active: false });
      }
      if (topicId && url.includes(`/api/topics/${topicId}/interpretations`)) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (topicId && url.endsWith(`/api/topics/${topicId}`) && init?.method !== "POST") {
        if (topicId === "3381") {
          return jsonResponse(buildTopicResponse({
            id: 3381,
            slug: "iron-flame",
            display_name: "Iron Flame",
            primary_asin: "C000THIRD",
            source_config: {
              keepa: {
                asins: {
                  C000THIRD: "Iron Flame",
                  D000FOURTH: "Iron Flame Deluxe Edition",
                },
              },
            },
            book_note: null,
            book_note_updated_at: null,
          }));
        }
        return jsonResponse(buildTopicResponse());
      }
      return jsonResponse({});
    });

    render(
      <MemoryRouter initialEntries={["/topics/3380"]}>
        <Routes>
          <Route
            path="/topics/:topicId"
            element={(
              <>
                <TopicNavButton to="/topics/3381" label="Go to second topic" />
                <TopicDetail />
              </>
            )}
          />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByText("Overall Kindle Store rank")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Other editions (1)" }));
    expect(await screen.findByText("Fourth Wing Special Edition (B000SECOND)")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Go to second topic" }));

    expect(await screen.findByRole("heading", { name: "Iron Flame" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Other editions (1)" })).toBeTruthy();
    expect(screen.queryByText("Iron Flame Deluxe Edition (D000FOURTH)")).toBeNull();
  });
});

describe("TopicDetail source visibility", () => {
  it("shows only sources that are configured or already have data", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({
          items: [
            buildMetricPoint({
              source: "kindle",
              metric_name: "bsr_A000FIRST",
            }),
            buildMetricPoint({
              source: "tiktok",
              metric_name: "posts_per_day",
              metric_value: 7,
              metadata: null,
            }),
            buildMetricPoint({
              source: "google_trends",
              metric_name: "interest_over_time",
              metric_value: 12,
              metadata: null,
            }),
          ],
        });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({
          items: [
            buildMetricPoint({
              source: "kindle",
              metric_name: "bsr_A000FIRST",
            }),
            buildMetricPoint({
              source: "tiktok",
              metric_name: "posts_per_day",
              metric_value: 7,
              metadata: null,
            }),
            buildMetricPoint({
              source: "google_trends",
              metric_name: "interest_over_time",
              metric_value: 12,
              metadata: null,
            }),
          ],
        });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({
          source_config: {
            keepa: {
              asins: {
                A000FIRST: "Fourth Wing",
              },
            },
            reddit: {
              broader: ["Fantasy"],
              keywords: ["Fourth Wing"],
            },
            goodreads: {
              book_id: "123",
              title: "Fourth Wing",
            },
          },
        }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    expect((await screen.findAllByText("Kindle")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("TikTok").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Google Trends").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Reddit").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Goodreads").length).toBeGreaterThan(0);

    expect(screen.queryByText("YouTube")).toBeNull();
    expect(screen.queryByText("Wikipedia")).toBeNull();
    expect(screen.queryByText("AO3")).toBeNull();
    expect(screen.queryByText("Tumblr")).toBeNull();
    expect(screen.queryByText("Amazon Reviews")).toBeNull();
    expect(screen.queryByText("Bluesky")).toBeNull();
    expect(screen.queryByText("Open Library")).toBeNull();
    expect(screen.queryByText("TMDB")).toBeNull();
    expect(screen.queryByText("Google Books")).toBeNull();
    expect(screen.queryByText("Arctic Shift")).toBeNull();
    expect(screen.queryByText("Instagram")).toBeNull();
    expect(screen.queryByText("Threads")).toBeNull();
  });

  it("hides empty configured sources and stale zero-only Google Trends snapshots", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({
          items: [
            buildMetricPoint({
              source: "google_trends",
              metric_name: "interest_over_time",
              metric_value: 0,
              snapshot_date: "2026-01-01",
              metadata: null,
            }),
          ],
        });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({
          items: [
            buildMetricPoint({
              source: "google_trends",
              metric_name: "interest_over_time",
              metric_value: 0,
              snapshot_date: "2026-01-01",
              metadata: null,
            }),
          ],
        });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({
          source_config: {
            keepa: {},
            google_trends: {},
            goodreads: {
              book_id: "",
              title: "",
            },
          },
          primary_asin: null,
          book_note: null,
          book_note_updated_at: null,
        }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    expect(await screen.findByRole("heading", { name: "Fourth Wing" })).toBeTruthy();
    expect(screen.queryByText("Google Trends")).toBeNull();
    expect(screen.queryByText("Goodreads")).toBeNull();
    expect(screen.queryByText("Kindle")).toBeNull();
    expect(screen.queryByText(/sources configured/i)).toBeNull();
    expect(screen.queryByText(/Showing configured sources and any sources that already have collected data/i)).toBeTruthy();
  });

  it("uses Goodreads fallback metrics when sampled review velocity is unavailable", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/topics/3380/metrics")) {
        return jsonResponse({
          items: [
            buildMetricPoint({
              source: "goodreads",
              metric_name: "total_reviews",
              snapshot_date: "2026-03-09",
              metric_value: 88,
              metadata: { book_id: "123", title: "Fourth Wing" },
            }),
            buildMetricPoint({
              source: "goodreads",
              metric_name: "total_reviews",
              snapshot_date: "2026-03-10",
              metric_value: 91,
              metadata: { book_id: "123", title: "Fourth Wing" },
            }),
          ],
        });
      }
      if (url.includes("/api/topics/3380/latest-signals")) {
        return jsonResponse({
          items: [
            buildMetricPoint({
              source: "goodreads",
              metric_name: "total_reviews",
              metric_value: 91,
              snapshot_date: "2026-03-10",
              metadata: { book_id: "123", title: "Fourth Wing" },
            }),
          ],
        });
      }
      if (url.includes("/api/topics/3380/watchlist")) {
        return jsonResponse({ is_active: false });
      }
      if (url.includes("/api/topics/3380/interpretations")) {
        return jsonResponse({ interpretations: {} });
      }
      if (url.includes("/api/watchlist/mark-seen") && init?.method === "POST") {
        return jsonResponse({});
      }
      if (url.endsWith("/api/topics/3380") && init?.method !== "POST") {
        return jsonResponse(buildTopicResponse({
          source_config: {
            goodreads: {
              book_id: "123",
              title: "Fourth Wing",
            },
          },
        }));
      }
      return jsonResponse({});
    });

    await renderTopicDetail();

    expect((await screen.findAllByText("Goodreads")).length).toBeGreaterThan(0);
    expect(screen.getByText("total reviews")).toBeTruthy();
    expect(screen.getByText("91")).toBeTruthy();
    expect(screen.queryByText("No trend data yet.")).toBeNull();
  });
});
