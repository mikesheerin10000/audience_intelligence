import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
import WatchlistPortfolio from "./WatchlistPortfolio";

const mockNavigate = vi.fn();

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual<typeof import("react-router-dom")>("react-router-dom");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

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

const dashboardPayload = {
  topics: [
    {
      id: 1,
      display_name: "Alpha Saga",
      category: "Fantasy",
      subcategory: "Epic Fantasy",
      composite_score: 61,
      platform_count: 3,
      active_sources: 2,
      score_change_pct: 0.12,
      momentum: "Growing (+12%)",
      best_bsr: null,
      bsr_label: "No BSR data",
      last_updated: "2026-03-10",
    },
    {
      id: 3,
      display_name: "Gamma Files",
      category: "Fantasy",
      subcategory: "Paranormal",
      composite_score: 74,
      platform_count: 5,
      active_sources: 4,
      score_change_pct: 1.6,
      momentum: "Surging (+160%)",
      best_bsr: 3200,
      bsr_label: "#3,200 -- Strong",
      last_updated: "2026-03-15",
    },
    {
      id: 2,
      display_name: "Beta Chronicles",
      category: "Romance",
      subcategory: "Contemporary",
      composite_score: 92,
      platform_count: 4,
      active_sources: 5,
      score_change_pct: 0.03,
      momentum: "Steady",
      best_bsr: 950,
      bsr_label: "#950 -- Top seller",
      last_updated: "2026-03-16",
    },
  ],
  portfolio_signals: [
    {
      topic_id: 3,
      display_name: "Gamma Files",
      headline: "Gamma Files -- Reddit: 5 -> 25 (5.0x)",
      source: "reddit",
      signal_level: "Breakout signal",
      current_val: 25,
      prior_val: 5,
      ratio: 5.0,
    },
  ],
  new_discoveries: [],
  new_alert_count: 0,
  agent_findings: [],
  review_queue: [],
  high_alert_count: 0,
  review_alert_count: 0,
  summary_line: "Tracking 3 IPs",
};

const archivedPayload = [
  { id: 101, display_name: "Zeta Files", category: "Fantasy" },
  { id: 102, display_name: "Arc Light", category: "Romance" },
  { id: 103, display_name: "Moon Harbor", category: "Fantasy" },
];

let fetchSpy: ReturnType<typeof vi.spyOn>;
const requests: Array<{ method: string; url: string; body: unknown }> = [];
let currentDashboard: typeof dashboardPayload;
let currentArchived = structuredClone(archivedPayload);

function normalizeUrl(url: string) {
  if (!url.startsWith("http://") && !url.startsWith("https://")) return url;
  const parsed = new URL(url);
  return `${parsed.pathname}${parsed.search}`;
}

beforeEach(() => {
  invalidateCache();
  mockNavigate.mockReset();
  requests.length = 0;
  currentDashboard = structuredClone(dashboardPayload);
  currentArchived = structuredClone(archivedPayload);
  fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : null;
    requests.push({
      method: init?.method ?? "GET",
      url: normalizeUrl(url),
      body,
    });

    if (url.includes("/api/dashboard/summary")) {
      return jsonResponse(currentDashboard);
    }
    if (url.includes("/api/watchlist/archived")) {
      return jsonResponse({ items: currentArchived });
    }
    if (url.includes("/api/watchlist/remove")) {
      const topicIds = (body as { topic_ids?: number[] } | null)?.topic_ids ?? [];
      currentDashboard.topics = currentDashboard.topics.filter((topic) => !topicIds.includes(topic.id));
      return jsonResponse({ ok: true });
    }
    if (url.includes("/api/watchlist/add")) {
      const topicIds = (body as { topic_ids?: number[] } | null)?.topic_ids ?? [];
      currentArchived = currentArchived.filter((topic) => !topicIds.includes(topic.id));
      return jsonResponse({ ok: true });
    }
    if (url.includes("/api/topics/") && url.includes("/watchlist")) {
      const topicId = Number(url.match(/\/api\/topics\/(\d+)\/watchlist/)?.[1] ?? NaN);
      currentArchived = currentArchived.filter((topic) => topic.id !== topicId);
      return jsonResponse({ ok: true });
    }
    return jsonResponse({});
  });
});

afterEach(() => {
  invalidateCache();
  vi.useRealTimers();
  fetchSpy.mockRestore();
});

async function renderPage() {
  await act(async () => {
    render(
      <MemoryRouter initialEntries={["/watchlist"]}>
        <WatchlistPortfolio />
      </MemoryRouter>,
    );
    await Promise.resolve();
    await Promise.resolve();
  });

  expect(screen.getByRole("heading", { name: "Watchlist / Portfolio" })).toBeTruthy();
}

function trackedIpOrder() {
  const table = screen.getByRole("table");
  const rows = within(table).getAllByRole("row").slice(1);
  return rows.map((row) => {
    const [, nameCell] = within(row).getAllByRole("cell");
    return nameCell.textContent?.trim() ?? "";
  });
}

function archivedSection() {
  return screen.getByRole("heading", { name: "Archived IPs" }).closest("section") as HTMLElement;
}

async function waitForArchivedSection() {
  await waitFor(() => {
    expect(screen.getByRole("heading", { name: "Archived IPs" })).toBeTruthy();
  });
}

function archivedIpOrder() {
  return Array.from(
    archivedSection().querySelectorAll(".list-title"),
    (node) => node.textContent?.trim() ?? "",
  );
}

describe("WatchlistPortfolio", () => {
  it("shows Portfolio Signals at the top with tracked and archived IP sections below", async () => {
    await renderPage();
    await waitForArchivedSection();

    const portfolioSection = screen.getByRole("heading", { name: "Portfolio Signals" }).closest("section") as HTMLElement;
    const headings = screen.getAllByRole("heading", { level: 2 }).map((node) => node.textContent);
    expect(headings).toEqual(["Portfolio Signals", "Tracked IPs", "Archived IPs"]);
    expect(within(portfolioSection).getByText("Gamma Files")).toBeTruthy();
    expect(within(portfolioSection).getByText(/Breakout signal/)).toBeTruthy();
  });

  it("shows highest score first by default and can switch to momentum sort", async () => {
    await renderPage();

    expect(trackedIpOrder()).toEqual([
      "Beta Chronicles",
      "Gamma Files",
      "Alpha Saga",
    ]);

    fireEvent.change(screen.getByRole("combobox", { name: "Sort by" }), {
      target: { value: "momentum" },
    });

    expect(trackedIpOrder()).toEqual([
      "Gamma Files",
      "Alpha Saga",
      "Beta Chronicles",
    ]);
  });

  it("loads and shows archived IPs", async () => {
    await renderPage();
    await waitForArchivedSection();

    expect(archivedIpOrder()).toEqual(["Zeta Files", "Arc Light", "Moon Harbor"]);
  });

  it("keeps archived loading lazy but makes that wait visible", async () => {
    vi.useFakeTimers();
    const delayedArchived = deferredJson();

    fetchSpy.mockRestore();
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : null;
      requests.push({
        method: init?.method ?? "GET",
        url: normalizeUrl(url),
        body,
      });

      if (url.includes("/api/dashboard/summary")) {
        return jsonResponse(currentDashboard);
      }
      if (url.includes("/api/watchlist/archived")) {
        return delayedArchived.promise;
      }
      return jsonResponse({});
    });

    await renderPage();

    expect(screen.queryByRole("heading", { name: "Archived IPs" })).toBeNull();

    await act(async () => {
      vi.advanceTimersByTime(250);
      await Promise.resolve();
    });

    expect(screen.getByRole("heading", { name: "Archived IPs" })).toBeTruthy();
    expect(screen.getByText("Loading archived IPs...")).toBeTruthy();

    await act(async () => {
      delayedArchived.resolve({ items: currentArchived });
      await Promise.resolve();
    });

    expect(screen.getByText("Zeta Files")).toBeTruthy();
  });

  it("bulk-unwatches selected tracked IPs", async () => {
    await renderPage();

    const table = screen.getByRole("table");
    const checkboxes = within(table).getAllByRole("checkbox", { name: /select topic/i });
    fireEvent.click(checkboxes[0]);
    fireEvent.click(checkboxes[1]);
    fireEvent.click(screen.getByRole("button", { name: "Unwatch selected" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/watchlist/remove",
        body: { topic_ids: [2, 3] },
      });
    });
  });

  it("unwatches a single tracked IP from its row without navigating", async () => {
    await renderPage();

    const row = screen.getByRole("row", { name: /gamma files/i });
    fireEvent.click(within(row).getByRole("button", { name: "Unwatch Gamma Files" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/watchlist/remove",
        body: { topic_ids: [3] },
      });
    });
    expect(mockNavigate).not.toHaveBeenCalled();
  });

  it("removes a tracked IP row before a delayed watchlist refresh resolves", async () => {
    const delayedSummary = deferredJson();
    const staleDashboard = structuredClone(dashboardPayload);
    let summaryRequests = 0;
    fetchSpy.mockRestore();
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : null;
      requests.push({
        method: init?.method ?? "GET",
        url: normalizeUrl(url),
        body,
      });

      if (url.includes("/api/dashboard/summary")) {
        summaryRequests += 1;
        if (summaryRequests === 1) return jsonResponse(currentDashboard);
        return delayedSummary.promise;
      }
      if (url.includes("/api/watchlist/archived")) {
        return jsonResponse({ items: currentArchived });
      }
      if (url.includes("/api/watchlist/remove")) {
        const topicIds = (body as { topic_ids?: number[] } | null)?.topic_ids ?? [];
        currentDashboard.topics = currentDashboard.topics.filter((topic) => !topicIds.includes(topic.id));
        return jsonResponse({ ok: true });
      }
      return jsonResponse({});
    });

    await renderPage();

    const row = screen.getByRole("row", { name: /gamma files/i });
    fireEvent.click(within(row).getByRole("button", { name: "Unwatch Gamma Files" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/watchlist/remove",
        body: { topic_ids: [3] },
      });
    });
    await waitFor(() => {
      expect(screen.queryByRole("row", { name: /gamma files/i })).toBeNull();
    });

    await act(async () => {
      delayedSummary.resolve(staleDashboard);
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(screen.queryByRole("row", { name: /gamma files/i })).toBeNull();
    });
  });

  it("bulk-rewatches selected archived IPs", async () => {
    await renderPage();
    await waitForArchivedSection();

    const section = archivedSection();
    const checkboxes = within(section).getAllByRole("checkbox", { name: /select archived topic/i });
    fireEvent.click(checkboxes[0]);
    fireEvent.click(checkboxes[1]);
    fireEvent.click(within(section).getByRole("button", { name: "Re-watch selected" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/watchlist/add",
        body: { topic_ids: [101, 102] },
      });
    });
  });

  it("removes an archived IP before a delayed rewatch refresh resolves", async () => {
    const delayedArchived = deferredJson();
    const staleArchived = structuredClone(archivedPayload);
    let archivedRequests = 0;
    fetchSpy.mockRestore();
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : null;
      requests.push({
        method: init?.method ?? "GET",
        url: normalizeUrl(url),
        body,
      });

      if (url.includes("/api/dashboard/summary")) {
        return jsonResponse(currentDashboard);
      }
      if (url.includes("/api/watchlist/archived")) {
        archivedRequests += 1;
        if (archivedRequests === 1) return jsonResponse({ items: currentArchived });
        return delayedArchived.promise;
      }
      if (url.includes("/api/topics/") && url.includes("/watchlist")) {
        const topicId = Number(url.match(/\/api\/topics\/(\d+)\/watchlist/)?.[1] ?? NaN);
        currentArchived = currentArchived.filter((topic) => topic.id !== topicId);
        return jsonResponse({ ok: true });
      }
      return jsonResponse({});
    });

    await renderPage();
    await waitForArchivedSection();

    const section = archivedSection();
    const item = within(section).getByText("Zeta Files").closest(".list-item") as HTMLElement;
    fireEvent.click(within(item).getByRole("button", { name: "Re-watch" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/topics/101/watchlist",
        body: { active: true },
      });
    });
    await waitFor(() => {
      expect(within(section).queryByText("Zeta Files")).toBeNull();
    });

    await act(async () => {
      delayedArchived.resolve({ items: staleArchived });
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(within(section).queryByText("Zeta Files")).toBeNull();
    });
  });
});
