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
    },
    categories: [],
    corroboration,
    alert: { id: 42, status: "new", topic_id: null },
    latest_snapshot: "2026-03-14",
  };
}

async function renderBookDetail() {
  await act(async () => {
    render(
      <MemoryRouter initialEntries={["/book/B000TEST"]}>
        <Routes>
          <Route path="/book/:asin" element={<BookDetail />} />
        </Routes>
      </MemoryRouter>,
    );
  });
}

let fetchSpy: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  invalidateCache();
  fetchSpy = vi.spyOn(globalThis, "fetch");
});

afterEach(() => {
  invalidateCache();
  fetchSpy.mockRestore();
});

describe("BookDetail Instagram corroboration", () => {
  it("shows a load button when Instagram corroboration is missing", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(buildBookResponse({ reddit: { recent_posts: 2 } }));
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    expect(await screen.findByRole("heading", { name: "Fourth Wing" })).toBeTruthy();
    expect(
      await screen.findByRole("button", { name: "Load Instagram corroboration" }),
    ).toBeTruthy();
  });

  it("shows loading copy and disables the button during refresh", async () => {
    const refresh = deferredResponse();
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(buildBookResponse({ reddit: { recent_posts: 2 } }));
      }
      if (url.includes("/api/kindle/book/B000TEST/instagram/refresh") && init?.method === "POST") {
        return refresh.promise;
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    fireEvent.click(
      await screen.findByRole("button", { name: "Load Instagram corroboration" }),
    );

    expect(screen.getByText("Generating hashtags and searching Instagram...")).toBeTruthy();
    expect(
      (screen.getByRole("button", { name: "Loading Instagram..." }) as HTMLButtonElement).disabled,
    ).toBe(true);

    refresh.resolve(
      new Response(
        JSON.stringify({
          instagram: {
            status: "ready",
            generated_hashtags: ["fourthwing"],
            matched_hashtags: [],
            summary: {
              sample_post_count: 0,
              total_likes: 0,
              total_comments: 0,
              unique_creators: 0,
            },
            top_posts: [],
            refreshed_at: "2026-03-14T12:00:00+00:00",
            source_api: "ensembledata_instagram_search",
          },
          corroboration: {
            reddit: { recent_posts: 2 },
            instagram: {
              status: "ready",
              generated_hashtags: ["fourthwing"],
              matched_hashtags: [],
              summary: {
                sample_post_count: 0,
                total_likes: 0,
                total_comments: 0,
                unique_creators: 0,
              },
              top_posts: [],
              refreshed_at: "2026-03-14T12:00:00+00:00",
              source_api: "ensembledata_instagram_search",
            },
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    await waitFor(() => {
      expect(screen.queryByText("Generating hashtags and searching Instagram...")).toBeNull();
    });
  });

  it("renders Instagram details after a successful refresh", async () => {
    fetchSpy.mockImplementation((input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/kindle/book/B000TEST/summary")) {
        return jsonResponse(buildBookResponse({ reddit: { recent_posts: 2 } }));
      }
      if (url.includes("/api/kindle/book/B000TEST/instagram/refresh") && init?.method === "POST") {
        return jsonResponse({
          instagram: {
            status: "ready",
            generated_hashtags: ["fourthwing", "rebeccayarros"],
            matched_hashtags: [
              { hashtag: "fourthwing", media_count: 120000, sample_post_count: 2 },
            ],
            summary: {
              sample_post_count: 2,
              total_likes: 3400,
              total_comments: 120,
              unique_creators: 2,
            },
            top_posts: [
              {
                id: "ig-1",
                author: "readername",
                caption: "Fourth Wing shelf post",
                likes: 2200,
                comments: 60,
              },
            ],
            refreshed_at: "2026-03-14T12:00:00+00:00",
            source_api: "ensembledata_instagram_search",
          },
          corroboration: {
            reddit: { recent_posts: 2 },
            instagram: {
              status: "ready",
              generated_hashtags: ["fourthwing", "rebeccayarros"],
              matched_hashtags: [
                { hashtag: "fourthwing", media_count: 120000, sample_post_count: 2 },
              ],
              summary: {
                sample_post_count: 2,
                total_likes: 3400,
                total_comments: 120,
                unique_creators: 2,
              },
              top_posts: [
                {
                  id: "ig-1",
                  author: "readername",
                  caption: "Fourth Wing shelf post",
                  likes: 2200,
                  comments: 60,
                },
              ],
              refreshed_at: "2026-03-14T12:00:00+00:00",
              source_api: "ensembledata_instagram_search",
            },
          },
        });
      }
      return jsonResponse({});
    });

    await renderBookDetail();

    fireEvent.click(
      await screen.findByRole("button", { name: "Load Instagram corroboration" }),
    );

    expect(await screen.findByText("Generated hashtags")).toBeTruthy();
    expect(screen.getAllByText("#fourthwing").length).toBeGreaterThan(0);
    expect(screen.getByText("#rebeccayarros")).toBeTruthy();
    expect(screen.getByText("Sample posts")).toBeTruthy();
    expect(screen.getByText("readername")).toBeTruthy();
  });
});
