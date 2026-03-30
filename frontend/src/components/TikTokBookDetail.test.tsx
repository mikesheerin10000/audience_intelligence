import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import TikTokBookDetail from "./TikTokBookDetail";

vi.mock("./ChartBoundary", () => ({
  default: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock("./LineChart", () => ({
  default: () => null,
}));

const jsonResponse = (body: unknown, status = 200) =>
  Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );

function deferredJsonResponse() {
  let resolve!: (value: Response) => void;
  const promise = new Promise<Response>((res) => {
    resolve = res;
  });
  return {
    promise,
    resolve: (body: unknown, status = 200) =>
      resolve(
        new Response(JSON.stringify(body), {
          status,
          headers: { "Content-Type": "application/json" },
        }),
      ),
  };
}

async function flushDetailLoad() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
  });
}

describe("TikTokBookDetail polling", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    fetchSpy?.mockRestore();
    vi.useRealTimers();
  });

  it("stops polling after the corroboration state becomes ready", async () => {
    let detailRequests = 0;
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      if (url.includes("/api/tiktok/books/detail?")) {
        detailRequests += 1;
        if (detailRequests === 1) {
          return jsonResponse({
            mention: {
              book_title: "Skybound",
              book_author: "N. Ray",
              post_count: 8,
              total_views: 350,
              first_seen: "2026-02-01",
              last_seen: "2026-03-15",
              topic_id: null,
            },
            posts: [],
            kindle_signals: [],
            kindle_matches: [],
            corroboration: null,
            corroboration_state: "pending",
            corroboration_updated_at: "2026-03-28T12:00:00Z",
            corroboration_source_statuses: {
              google_trends: { status: "pending" },
            },
            adaptation_buzz_score: null,
            adaptation_sample_comments: [],
          });
        }

        return jsonResponse({
          mention: {
            book_title: "Skybound",
            book_author: "N. Ray",
            post_count: 8,
            total_views: 350,
            first_seen: "2026-02-01",
            last_seen: "2026-03-15",
            topic_id: null,
          },
          posts: [],
          kindle_signals: [],
          kindle_matches: [],
          corroboration: {
            google_trends: { recent_avg: 48 },
          },
          corroboration_state: "ready",
          corroboration_updated_at: "2026-03-28T12:00:03Z",
          corroboration_source_statuses: {
            google_trends: { status: "matched" },
          },
          adaptation_buzz_score: null,
          adaptation_sample_comments: [],
        });
      }

      throw new Error(`Unexpected fetch: ${url}`);
    });

    render(
      <MemoryRouter>
        <TikTokBookDetail
          bookTitle="Skybound"
          groupIds={[11]}
          onClose={() => undefined}
        />
      </MemoryRouter>,
    );

    await flushDetailLoad();

    expect(screen.getByText("Pending")).toBeTruthy();
    expect(detailRequests).toBe(1);

    await act(async () => {
      vi.advanceTimersByTime(1000);
      await Promise.resolve();
    });
    await flushDetailLoad();

    expect(screen.getByText("48/100 interest")).toBeTruthy();
    expect(detailRequests).toBe(2);

    await act(async () => {
      vi.advanceTimersByTime(5000);
      await Promise.resolve();
    });
    await flushDetailLoad();

    expect(detailRequests).toBe(2);
  });

  it("de-emphasizes Reddit in the book drawer while surfacing Google News corroboration", async () => {
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      if (url.includes("/api/tiktok/books/detail?")) {
        return jsonResponse({
          mention: {
            book_title: "Skybound",
            book_author: "N. Ray",
            post_count: 8,
            total_views: 350,
            first_seen: "2026-02-01",
            last_seen: "2026-03-15",
            topic_id: null,
          },
          posts: [],
          kindle_signals: [],
          kindle_matches: [],
          corroboration: {
            reddit: { recent_posts: 3, unique_subreddits: 2 },
            serpapi_news: { matched_results: 2, unique_sources: 2 },
          },
          corroboration_state: "ready",
          corroboration_updated_at: "2026-03-28T12:00:03Z",
          corroboration_source_statuses: {
            reddit: { status: "matched" },
            serpapi_news: { status: "matched" },
          },
          adaptation_buzz_score: null,
          adaptation_sample_comments: [],
        });
      }

      throw new Error(`Unexpected fetch: ${url}`);
    });

    render(
      <MemoryRouter>
        <TikTokBookDetail
          bookTitle="Skybound"
          groupIds={[11]}
          onClose={() => undefined}
        />
      </MemoryRouter>,
    );

    await flushDetailLoad();

    expect(screen.getByText("Google News")).toBeTruthy();
    expect(screen.getByText("2 matched articles across 2 outlets")).toBeTruthy();
    expect(screen.queryByText("Reddit")).toBeNull();
  });

  it("stops polling and shows a timeout message when corroboration stays pending", async () => {
    let detailRequests = 0;
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      if (url.includes("/api/tiktok/books/detail?")) {
        detailRequests += 1;
        return jsonResponse({
          mention: {
            book_title: "Skybound",
            book_author: "N. Ray",
            post_count: 8,
            total_views: 350,
            first_seen: "2026-02-01",
            last_seen: "2026-03-15",
            topic_id: null,
          },
          posts: [],
          kindle_signals: [],
          kindle_matches: [],
          corroboration: null,
          corroboration_state: "pending",
          corroboration_updated_at: "2026-03-28T12:00:00Z",
          corroboration_source_statuses: {
            google_trends: { status: "pending" },
            reddit: { status: "pending" },
          },
          adaptation_buzz_score: null,
          adaptation_sample_comments: [],
        });
      }

      throw new Error(`Unexpected fetch: ${url}`);
    });

    render(
      <MemoryRouter>
        <TikTokBookDetail
          bookTitle="Skybound"
          groupIds={[11]}
          onClose={() => undefined}
        />
      </MemoryRouter>,
    );

    await flushDetailLoad();

    expect(screen.getAllByText("Pending").length).toBeGreaterThan(0);
    expect(detailRequests).toBe(1);

    for (let poll = 0; poll < 60; poll += 1) {
      await act(async () => {
        vi.advanceTimersByTime(1000);
        await Promise.resolve();
      });
      await flushDetailLoad();
    }

    expect(
      screen.getByText(
        "Corroboration refresh is taking longer than expected. Automatic polling stopped; close and reopen to retry.",
      ),
    ).toBeTruthy();
    expect(detailRequests).toBe(61);

    await act(async () => {
      vi.advanceTimersByTime(5000);
      await Promise.resolve();
    });
    await flushDetailLoad();

    expect(detailRequests).toBe(61);
  });

  it("keeps the loaded drawer content visible during background corroboration polling", async () => {
    let detailRequests = 0;
    const secondResponse = deferredJsonResponse();

    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      if (url.includes("/api/tiktok/books/detail?")) {
        detailRequests += 1;
        if (detailRequests === 1) {
          return jsonResponse({
            mention: {
              book_title: "Skybound",
              book_author: "N. Ray",
              post_count: 8,
              total_views: 350,
              first_seen: "2026-02-01",
              last_seen: "2026-03-15",
              topic_id: null,
            },
            posts: [],
            kindle_signals: [],
            kindle_matches: [],
            corroboration: null,
            corroboration_state: "pending",
            corroboration_updated_at: "2026-03-28T12:00:00Z",
            corroboration_source_statuses: {
              google_trends: { status: "pending" },
            },
            adaptation_buzz_score: null,
            adaptation_sample_comments: [],
          });
        }

        return secondResponse.promise;
      }

      throw new Error(`Unexpected fetch: ${url}`);
    });

    render(
      <MemoryRouter>
        <TikTokBookDetail
          bookTitle="Skybound"
          groupIds={[11, 12]}
          groupOptions={[
            { id: 11, name: "Romantasy" },
            { id: 12, name: "BookTok General" },
          ]}
          onClose={() => undefined}
        />
      </MemoryRouter>,
    );

    await flushDetailLoad();

    expect(screen.getByText("Aggregate activity across 2 contributing groups.")).toBeTruthy();
    expect(screen.getByText("Pending")).toBeTruthy();

    await act(async () => {
      vi.advanceTimersByTime(1000);
      await Promise.resolve();
    });
    await flushDetailLoad();

    expect(detailRequests).toBe(2);
    expect(screen.queryByText("Loading...")).toBeNull();
    expect(screen.getByText("Aggregate activity across 2 contributing groups.")).toBeTruthy();
    expect(screen.getByText("Pending")).toBeTruthy();

    secondResponse.resolve({
      mention: {
        book_title: "Skybound",
        book_author: "N. Ray",
        post_count: 8,
        total_views: 350,
        first_seen: "2026-02-01",
        last_seen: "2026-03-15",
        topic_id: null,
      },
      posts: [],
      kindle_signals: [],
      kindle_matches: [],
      corroboration: {
        google_trends: { recent_avg: 48 },
      },
      corroboration_state: "ready",
      corroboration_updated_at: "2026-03-28T12:00:03Z",
      corroboration_source_statuses: {
        google_trends: { status: "matched" },
      },
      adaptation_buzz_score: null,
      adaptation_sample_comments: [],
    });

    await flushDetailLoad();

    expect(screen.getByText("48/100 interest")).toBeTruthy();
  });

  it("surfaces a subtle warning when a background corroboration refresh fails", async () => {
    let detailRequests = 0;

    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      if (url.includes("/api/tiktok/books/detail?")) {
        detailRequests += 1;
        if (detailRequests === 1) {
          return jsonResponse({
            mention: {
              book_title: "Skybound",
              book_author: "N. Ray",
              post_count: 8,
              total_views: 350,
              first_seen: "2026-02-01",
              last_seen: "2026-03-15",
              topic_id: null,
            },
            posts: [],
            kindle_signals: [],
            kindle_matches: [],
            corroboration: null,
            corroboration_state: "pending",
            corroboration_updated_at: "2026-03-28T12:00:00Z",
            corroboration_source_statuses: {
              google_trends: { status: "pending" },
            },
            adaptation_buzz_score: null,
            adaptation_sample_comments: [],
          });
        }

        return Promise.reject(new Error("network down"));
      }

      throw new Error(`Unexpected fetch: ${url}`);
    });

    render(
      <MemoryRouter>
        <TikTokBookDetail
          bookTitle="Skybound"
          groupIds={[11]}
          onClose={() => undefined}
        />
      </MemoryRouter>,
    );

    await flushDetailLoad();
    expect(screen.getByText("Pending")).toBeTruthy();

    await act(async () => {
      vi.advanceTimersByTime(1000);
      await Promise.resolve();
    });
    await flushDetailLoad();

    expect(detailRequests).toBe(2);
    expect(screen.getByText("Pending")).toBeTruthy();
    expect(
      screen.getByText("Latest background refresh failed. Showing the last successful corroboration snapshot."),
    ).toBeTruthy();
  });
});
