import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
import KindleDiscovery from "./KindleDiscovery";

function jsonResponse(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

let fetchSpy: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  invalidateCache();
  fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);

    if (url.includes("/api/alerts/counts")) return jsonResponse({});
    if (url.includes("/api/alerts?source=kindle")) {
      return jsonResponse({
        items: [
          {
            id: 42,
            source: "kindle",
            status: "new",
            subject_title: "Fourth Wing",
            subject_author: "Rebecca Yarros",
            source_ref: { asin: "B000TEST" },
            topic_id: null,
          },
        ],
      });
    }
    if (url.includes("/api/kindle/categories/history")) {
      return jsonResponse({
        items: [
          { id: 1, category_name: "Fantasy", amazon_node_id: "7588788011", days_with_data: 12 },
        ],
      });
    }
    if (url.includes("/api/kindle/categories")) {
      return jsonResponse({
        items: [
          {
            id: 1,
            amazon_node_id: "7588788011",
            category_name: "Fantasy",
            category_path: "Kindle Store > Literature & Fiction > Fantasy",
            parent_path: "Kindle Store > Literature & Fiction",
            tracked: true,
          },
          {
            id: 2,
            amazon_node_id: "6190491011",
            category_name: "Romance",
            category_path: "Kindle Store > Romance",
            parent_path: "Kindle Store",
            tracked: false,
          },
        ],
      });
    }
    if (url.includes("/api/daily-brief/inbox")) {
      return jsonResponse({
        google_trends: [],
        youtube: [],
      });
    }
    return jsonResponse({});
  });
});

afterEach(() => {
  invalidateCache();
  fetchSpy.mockRestore();
});

async function renderPage() {
  await act(async () => {
    render(
      <MemoryRouter initialEntries={["/kindle/categories"]}>
        <KindleDiscovery />
      </MemoryRouter>,
    );
  });
}

describe("KindleDiscovery", () => {
  it("renders setup-only navigation and explanatory copy", async () => {
    await renderPage();

    expect(await screen.findByRole("navigation", { name: "Breadcrumb" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Manage Kindle categories" })).toBeTruthy();
    expect(screen.getByText(/Keepa API/i)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Inbox" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Warm up Kindle history" })).toBeTruthy();
  });
});
