import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
import TopicDetail from "./TopicDetail";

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
    ...overrides,
  };
}

async function renderTopicDetail() {
  let result: ReturnType<typeof render> | undefined;
  await act(async () => {
    result = render(
      <MemoryRouter initialEntries={["/topics/3380"]}>
        <Routes>
          <Route path="/topics/:topicId" element={<TopicDetail />} />
        </Routes>
      </MemoryRouter>,
    );
  });
  return result!;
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
  fetchSpy = vi.spyOn(globalThis, "fetch");
});

afterEach(() => {
  invalidateCache();
  vi.useRealTimers();
  fetchSpy.mockRestore();
});

describe("TopicDetail book notes", () => {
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
});
