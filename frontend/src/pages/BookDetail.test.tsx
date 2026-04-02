import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
import BookDetail from "./BookDetail";

function jsonResponse(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

function deferredResponse() {
  let resolve!: (value: Response) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<Response>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function buildBookResponse(corroboration: Record<string, unknown> | null = null) {
  return {
    book: {
      id: 1,
      asin: "B000TEST",
      title: "Fourth Wing",
      author: "Rebecca Yarros",
      price: 4.99,
      kindle_unlimited: true,
      star_rating: 4.7,
      review_count: 1200,
      note: null,
      note_updated_at: null,
    },
    categories: [],
    raw_categories: [],
    category_note: null,
    tracking_category: null,
    ai_digest: null,
    corroboration,
    alert: { id: 42, status: "new", topic_id: null },
    latest_snapshot: "2026-03-14",
  };
}

async function renderBookDetail() {
  let result: ReturnType<typeof render> | undefined;
  await act(async () => {
    result = render(
      <MemoryRouter initialEntries={["/book/B000TEST"]}>
        <Routes>
          <Route path="/book/:asin" element={<BookDetail />} />
        </Routes>
      </MemoryRouter>,
    );
  });
  return result!;
}

function findNoteSaveCall() {
  return (
    fetchSpy.mock.calls as Array<[string | URL | Request, RequestInit | undefined]>
  ).find((call) => {
    const [input, init] = call;
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
    return url.includes("/api/kindle/book/B000TEST/note") && init?.method === "POST";
  });
}

let fetchSpy: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  invalidateCache();
  fetchSpy = vi.spyOn(globalThis, "fetch");
});

afterEach(() => {
  invalidateCache();
  vi.useRealTimers();
  fetchSpy.mockRestore();
});

describe("BookDetail Instagram corroboration", () => {
  it("does not show a manual Refresh Instagram action when corroboration is missing", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(buildBookResponse({ reddit: { recent_posts: 2 } }));
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    expect(await screen.findByRole("heading", { name: "Fourth Wing" })).toBeTruthy();
    expect(screen.queryByText("Instagram corroboration")).toBeNull();
    expect(screen.queryByRole("button", { name: "Refresh Instagram" })).toBeNull();
  });

  it("renders Instagram as a Kindle corroboration source when it is present in the payload", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(
          buildBookResponse({
            reddit: { recent_posts: 2, unique_subreddits: 1 },
            instagram: {
              status: "ready",
              generated_hashtags: ["fourthwing", "rebeccayarros"],
              summary: {
                sample_post_count: 2,
                total_likes: 3400,
                total_comments: 120,
                unique_creators: 2,
              },
            },
          }),
        );
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    expect(await screen.findByRole("heading", { name: "Fourth Wing" })).toBeTruthy();
    fireEvent.click(screen.getByText(/Corroboration \(1 source\)/));

    expect(screen.getByText("Instagram")).toBeTruthy();
    expect(screen.queryByText("Reddit")).toBeNull();
  });

  it("hides Reddit from the primary book corroboration list while showing Google News", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(
          buildBookResponse({
            reddit: { recent_posts: 2, unique_subreddits: 1 },
            serpapi_news: {
              matched_results: 2,
              unique_sources: 2,
              items: [
                {
                  title: "Fourth Wing keeps climbing",
                  source: "Book Riot",
                  date: "2026-03-29",
                  snippet: "Momentum is still building for the novel.",
                },
              ],
            },
          }),
        );
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    expect(await screen.findByRole("heading", { name: "Fourth Wing" })).toBeTruthy();
    fireEvent.click(screen.getByText(/Corroboration \(1 source\)/));

    expect(screen.getByText("Google News")).toBeTruthy();
    expect(screen.queryByText("Reddit")).toBeNull();
    expect(screen.getByText(/Book Riot/)).toBeTruthy();
  });

  it("renders AI Brief separately and excludes it from generic corroboration counts", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(
          buildBookResponse({
            ai_digest: {
              summary: "**AI Brief:** Readers are treating this as the next crossover fantasy hit.",
            },
            reddit: { recent_posts: 2, unique_subreddits: 1 },
            serpapi_news: {
              matched_results: 2,
              unique_sources: 2,
              items: [
                {
                  title: "Fourth Wing keeps climbing",
                  source: "Book Riot",
                  date: "2026-03-29",
                  snippet: "Momentum is still building for the novel.",
                },
              ],
            },
          }),
        );
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    expect(await screen.findByRole("heading", { name: "Fourth Wing" })).toBeTruthy();
    expect(
      screen.getByText("Readers are treating this as the next crossover fantasy hit."),
    ).toBeTruthy();
    expect(screen.getByText(/Corroboration \(1 source\)/)).toBeTruthy();

    fireEvent.click(screen.getByText(/Corroboration \(1 source\)/));

    expect(screen.getByText("Google News")).toBeTruthy();
    expect(screen.queryByText("Reddit")).toBeNull();
  });

  it("renders clickable TikTok corroboration posts instead of a summary-only row", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(
          buildBookResponse({
            tiktok: {
              recent_posts: 20,
              total_views: 1087666,
              unique_creators: 20,
              top_posts: [
                {
                  id: "7350000000000000001",
                  author: "booktokreader",
                  desc: "Maybe It's Fate by Heidi McLaughlin",
                  views: 542000,
                  likes: 48100,
                },
              ],
            },
          }),
        );
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    expect(await screen.findByRole("heading", { name: "Fourth Wing" })).toBeTruthy();
    fireEvent.click(screen.getByText(/Corroboration \(1 source\)/));

    const postLink = screen.getByRole("link", { name: /@booktokreader/i });
    expect(postLink.getAttribute("href")).toBe(
      "https://www.tiktok.com/@booktokreader/video/7350000000000000001",
    );
    expect(screen.getByText(/542\.0K views/i)).toBeTruthy();
  });

  it("renders AI Brief prose without raw JSON and counts visible corroboration sources", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(
          buildBookResponse({
            ai_digest: { summary: "AI Brief: Reddit is doing most of the work." },
            reddit: { recent_posts: 12, unique_subreddits: 4 },
            serpapi_news: {
              matched_results: 3,
              unique_sources: 2,
              items: [],
            },
          }),
        );
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    expect(await screen.findByText("AI Brief")).toBeTruthy();
    expect(screen.getByText("Based on 1 corroboration source.")).toBeTruthy();
    expect(
      screen.getByText("Google News found 3 matched articles across 2 outlets."),
    ).toBeTruthy();
    expect(screen.queryByText(/\"summary\"/i)).toBeNull();
    expect(screen.queryByText(/Reddit is doing most of the work/i)).toBeNull();
  });

  it("hides stale zero-only Google Trends from the visible corroboration count", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(
          buildBookResponse({
            reddit: { recent_posts: 2, unique_subreddits: 1 },
            google_trends: {
              recent_avg: 0,
              data_points: 1,
              latest_date: "2026-01-01",
            },
            serpapi_news: {
              matched_results: 2,
              unique_sources: 2,
              items: [],
            },
          }),
        );
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    expect(await screen.findByRole("heading", { name: "Fourth Wing" })).toBeTruthy();
    fireEvent.click(screen.getByText(/Corroboration \(1 source\)/));

    expect(screen.getByText("Google News")).toBeTruthy();
    expect(screen.queryByText("Google Trends")).toBeNull();
    expect(screen.queryByText("Reddit")).toBeNull();
  });

  it("renders Instagram empty-state copy instead of raw JSON", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(
          buildBookResponse({
            instagram: {
              status: "empty",
              generated_hashtags: ["maybeitsfate", "heidimclaughlin"],
              matched_hashtags: [],
              summary: {
                sample_post_count: 0,
                total_likes: 0,
                total_comments: 0,
                unique_creators: 0,
              },
              top_posts: [],
              refreshed_at: "2026-03-30T03:35:43.003506+00:00",
              source_api: "ensembledata_instagram_search",
            },
          }),
        );
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    expect(await screen.findByRole("heading", { name: "Fourth Wing" })).toBeTruthy();
    fireEvent.click(screen.getByText(/Corroboration \(1 source\)/));

    expect(screen.getByText("No meaningful Instagram signal found")).toBeTruthy();
    expect(screen.queryByText(/generated_hashtags/i)).toBeNull();
    expect(screen.queryByText(/source_api/i)).toBeNull();
  });

  it("renders cleaned categories without exposing raw Amazon nodes", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse({
          ...buildBookResponse({ reddit: { recent_posts: 2 } }),
          categories: [
            {
              category_id: 101,
              category_name: "Contemporary Romance",
              data_points: 2,
              note: "Amazon labels this category inconsistently, so we show the more specific category name here.",
              timeline: [
                { snapshot_date: "2026-03-01", bsr: 120, price: 4.99 },
                { snapshot_date: "2026-03-02", bsr: 110, price: 4.99 },
              ],
            },
          ],
          raw_categories: [
            {
              category_id: 101,
              amazon_node_id: "13354",
              category_name: "Contemporary",
              resolved_name: "Contemporary Romance",
              visible_in_default: true,
              data_points: 2,
              note: "Amazon labels this category inconsistently, so we show the more specific category name here.",
              timeline: [
                { snapshot_date: "2026-03-01", bsr: 120, price: 4.99 },
                { snapshot_date: "2026-03-02", bsr: 110, price: 4.99 },
              ],
            },
            {
              category_id: 103,
              amazon_node_id: "8917424011",
              category_name: "cat_8917424011",
              resolved_name: null,
              visible_in_default: false,
              data_points: 1,
              note: "Amazon node 8917424011 could not be resolved to a stable human label and is hidden by default.",
              timeline: [
                { snapshot_date: "2026-03-02", bsr: 200, price: 4.99 },
              ],
            },
          ],
          category_note:
            "Amazon/Keepa sometimes returns overlapping or raw category nodes. We clean those up here so you see the clearest category view.",
        });
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    expect(await screen.findByText(/we clean those up here/i)).toBeTruthy();
    expect(screen.getByText("Contemporary Romance")).toBeTruthy();
    expect(screen.getByText(/more specific category name here/i)).toBeTruthy();
    expect(screen.queryByText(/Show raw Amazon category nodes/i)).toBeNull();
    expect(screen.queryByText("cat_8917424011")).toBeNull();
  });
});

describe("BookDetail track", () => {
  it("passes the backend tracking category when creating a new topic", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse({
          ...buildBookResponse(null),
          alert: null,
          tracking_category: "Romance",
          categories: [
            { category_id: 2, category_name: "Fantasy", data_points: 12, timeline: [] },
            { category_id: 5, category_name: "Romance", data_points: 10, timeline: [] },
          ],
        });
      }
      if (url.includes("/api/topics") && init?.method === "POST") {
        return jsonResponse({ topic_id: 99 });
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    fireEvent.click(await screen.findByRole("button", { name: "Track" }));

    await waitFor(() => {
      const topicsCall = (fetchSpy.mock.calls as Array<[string | URL | Request, RequestInit | undefined]>).find(([input, init]) => {
        const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
        return url.includes("/api/topics") && init?.method === "POST";
      });
      expect(topicsCall).toBeTruthy();
      expect(JSON.parse(topicsCall![1]!.body as string)).toMatchObject({ category: "Romance" });
    });
  });

  it("falls back to 'Books' when no Kindle categories are present", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse({ ...buildBookResponse(null), alert: null, tracking_category: null, categories: [] });
      }
      if (url.includes("/api/topics") && init?.method === "POST") {
        return jsonResponse({ topic_id: 99 });
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    fireEvent.click(await screen.findByRole("button", { name: "Track" }));

    await waitFor(() => {
      const topicsCall = (fetchSpy.mock.calls as Array<[string | URL | Request, RequestInit | undefined]>).find(([input, init]) => {
        const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
        return url.includes("/api/topics") && init?.method === "POST";
      });
      expect(topicsCall).toBeTruthy();
      expect(JSON.parse(topicsCall![1]!.body as string)).toMatchObject({ category: "Books" });
    });
  });
});

describe("BookDetail notes", () => {
  it("renders the existing note and auto-saves edits after debounce", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse({
          ...buildBookResponse({ reddit: { recent_posts: 2 } }),
          book: {
            ...buildBookResponse().book,
            note: "Start with the TV adaptation angle",
            note_updated_at: "2026-03-14T12:00:00+00:00",
          },
        });
      }
      if (url.includes("/api/kindle/book/B000TEST/note") && init?.method === "POST") {
        return jsonResponse({
          note: "Updated note for producers",
          note_updated_at: "2026-03-14T12:01:00+00:00",
        });
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    const textarea = await screen.findByLabelText("Book notes") as HTMLTextAreaElement;
    expect(textarea.value).toBe("Start with the TV adaptation angle");

    fireEvent.change(textarea, { target: { value: "Updated note for producers" } });

    await waitFor(() => {
      const noteCall = findNoteSaveCall();
      expect(noteCall).toBeTruthy();
      expect(screen.getByText("Saved")).toBeTruthy();
    }, { timeout: 2000 });

    expect(findNoteSaveCall()?.[1]).toMatchObject({
      method: "POST",
      body: JSON.stringify({ note: "Updated note for producers" }),
    });
  });

  it("flushes pending note edits on blur before the debounce window expires", async () => {
    const saveResponse = deferredResponse();

    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(buildBookResponse({ reddit: { recent_posts: 2 } }));
      }
      if (url.includes("/api/kindle/book/B000TEST/note") && init?.method === "POST") {
        return saveResponse.promise;
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    const textarea = await screen.findByLabelText("Book notes") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "Blur should flush this immediately" } });
    fireEvent.blur(textarea);

    await waitFor(() => {
      const noteCall = findNoteSaveCall();
      expect(noteCall).toBeTruthy();
    });

    await act(async () => {
      saveResponse.resolve(
        new Response(
          JSON.stringify({
            note: "Blur should flush this immediately",
            note_updated_at: "2026-03-14T12:02:00+00:00",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
      await Promise.resolve();
    });
  });

  it("keeps the local draft and shows save failed when the latest note write errors", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(buildBookResponse({ reddit: { recent_posts: 2 } }));
      }
      if (url.includes("/api/kindle/book/B000TEST/note") && init?.method === "POST") {
        return Promise.resolve(new Response("boom", { status: 500 }));
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    const textarea = await screen.findByLabelText("Book notes") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "Keep this text after a failure" } });

    await waitFor(() => {
      expect(screen.getByText("Save failed")).toBeTruthy();
    }, { timeout: 2000 });
    expect(textarea.value).toBe("Keep this text after a failure");
  });

  it("flushes pending note edits on unmount before the debounce window expires", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(buildBookResponse({ reddit: { recent_posts: 2 } }));
      }
      if (url.includes("/api/kindle/book/B000TEST/note") && init?.method === "POST") {
        return jsonResponse({
          note: "Persist this before leaving",
          note_updated_at: "2026-03-14T12:03:00+00:00",
        });
      }
      return jsonResponse({});
    });

    const view = await renderBookDetail();

    const textarea = await screen.findByLabelText("Book notes") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "Persist this before leaving" } });

    view.unmount();

    await waitFor(() => {
      const noteCall = findNoteSaveCall();
      expect(noteCall).toBeTruthy();
      expect(noteCall?.[1]).toMatchObject({
        method: "POST",
        body: JSON.stringify({ note: "Persist this before leaving" }),
      });
    });
  });

  it("resets the saved note indicator back to idle after a short delay", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(buildBookResponse({ reddit: { recent_posts: 2 } }));
      }
      if (url.includes("/api/kindle/book/B000TEST/note") && init?.method === "POST") {
        return jsonResponse({
          note: "Temporary saved state",
          note_updated_at: "2026-03-14T12:04:00+00:00",
        });
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    const textarea = await screen.findByLabelText("Book notes") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "Temporary saved state" } });

    await waitFor(() => {
      expect(screen.getByText("Saved")).toBeTruthy();
    }, { timeout: 2000 });

    await waitFor(() => {
      expect(screen.getByText("Auto-saves")).toBeTruthy();
    }, { timeout: 3500 });
  });

  it("preserves an unsaved local draft when refreshed book data changes the note prop", async () => {
    const refreshResponse = deferredResponse();

    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse({
          ...buildBookResponse({ reddit: { recent_posts: 2 } }),
          book: {
            ...buildBookResponse().book,
            note: "Existing saved note",
            note_updated_at: "2026-03-14T12:05:00+00:00",
          },
        });
      }
      if (url.includes("/api/kindle/book/B000TEST/full?refresh=true")) {
        return refreshResponse.promise;
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    const textarea = await screen.findByLabelText("Book notes") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "Local unsaved draft" } });

    fireEvent.click(screen.getByRole("button", { name: "Refresh from Keepa API" }));
    expect(screen.getByRole("button", { name: "Refreshing..." })).toBeTruthy();

    await act(async () => {
      refreshResponse.resolve(
        new Response(
          JSON.stringify({
            ...buildBookResponse({ reddit: { recent_posts: 2 } }),
            book: {
              ...buildBookResponse().book,
              note: "Remote refreshed note",
              note_updated_at: "2026-03-14T12:06:00+00:00",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Refresh from Keepa API" })).toBeTruthy();
    });

    expect((screen.getByLabelText("Book notes") as HTMLTextAreaElement).value).toBe(
      "Local unsaved draft",
    );
  });

  it("uses Keepa refresh without issuing manual Instagram refresh requests", async () => {
    const keepaRefresh = deferredResponse();
    const requests: Array<{ url: string; method: string }> = [];

    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      requests.push({ url, method });
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(buildBookResponse({ reddit: { recent_posts: 2 } }));
      }
      if (url.includes("/api/kindle/book/B000TEST/full?refresh=true")) {
        return keepaRefresh.promise;
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    fireEvent.click(await screen.findByRole("button", { name: "Refresh from Keepa API" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Refreshing..." })).toBeTruthy();
    });

    await act(async () => {
      keepaRefresh.resolve(
        new Response(JSON.stringify(buildBookResponse({ reddit: { recent_posts: 2 } })), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
      await Promise.resolve();
    });

    expect(
      requests.some(
        (request) =>
          request.url.includes("/api/kindle/book/B000TEST/full?refresh=true") &&
          request.method === "GET",
      ),
    ).toBe(true);
    expect(
      requests.some(
        (request) =>
          request.url.includes("/api/alerts/42/refresh-instagram") &&
          request.method === "POST",
      ),
    ).toBe(false);
  });
});
