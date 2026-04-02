import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
import type { KindleSearchResult } from "../lib/types";
import BookSearchBar from "./BookSearchBar";

function jsonResponse(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

function deferredJson() {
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

const baseResult: KindleSearchResult = {
  book_id: 1,
  asin: null,
  title: "Alpha Saga",
  author: "A. Writer",
  kindle_unlimited: false,
  alert_id: null,
  alert_status: null,
  detected_date: null,
  bsr_current: 1200,
  bsr_improvement: 0.2,
  topic_id: 101,
  watchlist_active: false,
  source: "kindle",
  total_views: null,
  post_count: null,
  category: "Fantasy",
};

let fetchSpy: ReturnType<typeof vi.spyOn>;
const requests: Array<{ method: string; url: string; body: unknown }> = [];
let currentResults: KindleSearchResult[];

function normalizeUrl(url: string) {
  if (!url.startsWith("http://") && !url.startsWith("https://")) return url;
  const parsed = new URL(url);
  return `${parsed.pathname}${parsed.search}`;
}

beforeEach(() => {
  invalidateCache();
  requests.length = 0;
  currentResults = [structuredClone(baseResult)];
  fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : null;
    requests.push({
      method,
      url: normalizeUrl(url),
      body,
    });

    if (url.includes("/api/kindle/search")) {
      return jsonResponse({ items: currentResults });
    }
    if (url.includes("/api/watchlist/add")) {
      const topicIds = (body as { topic_ids?: number[] } | null)?.topic_ids ?? [];
      currentResults = currentResults.map((result) =>
        result.topic_id != null && topicIds.includes(result.topic_id)
          ? { ...result, watchlist_active: true }
          : result,
      );
      return jsonResponse({ ok: true });
    }
    return jsonResponse({});
  });
});

afterEach(() => {
  invalidateCache();
  fetchSpy.mockRestore();
});

async function renderSearchBar() {
  render(
    <MemoryRouter initialEntries={["/kindle"]}>
      <BookSearchBar />
    </MemoryRouter>,
  );

  fireEvent.change(screen.getByPlaceholderText("Search books by title, author, or ASIN..."), {
    target: { value: "al" },
  });

  await act(async () => {
    await new Promise((resolve) => window.setTimeout(resolve, 350));
  });

  await waitFor(() => {
    expect(screen.getByText("Alpha Saga")).toBeTruthy();
  });
}

describe("BookSearchBar", () => {
  it("switches a re-watched result out of the unwatched state before a delayed refresh resolves", async () => {
    const delayedRefresh = deferredJson();
    const staleResults = [structuredClone(baseResult)];
    let searchRequests = 0;
    fetchSpy.mockRestore();
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? "GET";
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : null;
      requests.push({
        method,
        url: normalizeUrl(url),
        body,
      });

      if (url.includes("/api/kindle/search")) {
        searchRequests += 1;
        if (searchRequests === 1) return jsonResponse({ items: currentResults });
        return delayedRefresh.promise;
      }
      if (url.includes("/api/watchlist/add")) {
        const topicIds = (body as { topic_ids?: number[] } | null)?.topic_ids ?? [];
        currentResults = currentResults.map((result) =>
          result.topic_id != null && topicIds.includes(result.topic_id)
            ? { ...result, watchlist_active: true }
            : result,
        );
        return jsonResponse({ ok: true });
      }
      return jsonResponse({});
    });

    await renderSearchBar();

    fireEvent.click(screen.getByRole("button", { name: "Re-watch" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/watchlist/add",
        body: { topic_ids: [101] },
      });
    });
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: "Re-watch" })).toBeNull();
    });
    expect(screen.getByRole("button", { name: "Open Topic" })).toBeTruthy();

    await act(async () => {
      delayedRefresh.resolve({ items: staleResults });
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(screen.queryByRole("button", { name: "Re-watch" })).toBeNull();
    });
    expect(screen.getByRole("button", { name: "Open Topic" })).toBeTruthy();
  });
});
