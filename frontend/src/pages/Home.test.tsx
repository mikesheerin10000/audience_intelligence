import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
import Home from "./Home";

function jsonResponse(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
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
  portfolio_signals: [],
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

beforeEach(() => {
  invalidateCache();
  fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);

    if (url.includes("/api/dashboard/summary")) {
      return jsonResponse(dashboardPayload);
    }
    if (url.includes("/api/watchlist/archived")) {
      return jsonResponse({ items: archivedPayload });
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
      <MemoryRouter initialEntries={["/"]}>
        <Home />
      </MemoryRouter>,
    );
    await Promise.resolve();
    await Promise.resolve();
  });

  expect(screen.getByRole("heading", { name: "Tracked IPs" })).toBeTruthy();
}

function trackedIpOrder() {
  const table = screen.getByRole("table");
  const rows = within(table).getAllByRole("row").slice(1);
  return rows.map((row) => {
    const [nameCell] = within(row).getAllByRole("cell");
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

describe("Home tracked IP controls", () => {
  it("does not show a redundant Discovery link in the dashboard header", async () => {
    await renderPage();

    expect(screen.queryByRole("link", { name: "Discovery" })).toBeNull();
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

  it("filters tracked IPs by search and category and clears back to the full list", async () => {
    await renderPage();

    fireEvent.change(screen.getByRole("searchbox", { name: "Search tracked IPs" }), {
      target: { value: "beta" },
    });

    expect(trackedIpOrder()).toEqual(["Beta Chronicles"]);
    expect(screen.getByText("1 of 3 IPs")).toBeTruthy();

    fireEvent.change(screen.getByRole("searchbox", { name: "Search tracked IPs" }), {
      target: { value: "" },
    });
    fireEvent.change(screen.getByRole("combobox", { name: "Category" }), {
      target: { value: "Fantasy" },
    });

    expect(trackedIpOrder()).toEqual(["Gamma Files", "Alpha Saga"]);
    expect(screen.getByText("2 of 3 IPs")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));

    expect(trackedIpOrder()).toEqual([
      "Beta Chronicles",
      "Gamma Files",
      "Alpha Saga",
    ]);
    expect(screen.getByText("3 IPs")).toBeTruthy();
  });

  it("announces the advanced filter panel state to assistive tech", async () => {
    await renderPage();

    const toggle = screen.getByRole("button", { name: "Advanced filters" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");

    fireEvent.click(toggle);

    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("region", { name: "Advanced tracked IP filters" })).toBeTruthy();
  });

  it("treats the recent-update filter as a calendar-day check and keeps boundary-day rows", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-03-17T12:00:00-05:00"));

    try {
      await renderPage();

      const toggle = screen.getByRole("button", { name: "Advanced filters" });
      fireEvent.click(toggle);

      fireEvent.click(screen.getByRole("checkbox", { name: "Updated in last 7 days" }));

      expect(trackedIpOrder()).toEqual([
        "Beta Chronicles",
        "Gamma Files",
        "Alpha Saga",
      ]);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("Home archived IP controls", () => {
  it("defers archived IP fetch until after the initial dashboard paint", async () => {
    vi.useFakeTimers();
    let archivedFetches = 0;

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);

      if (url.includes("/api/dashboard/summary")) {
        return jsonResponse(dashboardPayload);
      }
      if (url.includes("/api/watchlist/archived")) {
        archivedFetches += 1;
        return jsonResponse({ items: archivedPayload });
      }
      return jsonResponse({});
    });

    try {
      await renderPage();

      expect(archivedFetches).toBe(0);
      expect(screen.queryByRole("heading", { name: "Archived IPs" })).toBeNull();

      await act(async () => {
        vi.advanceTimersByTime(300);
        await Promise.resolve();
      });

      expect(archivedFetches).toBe(1);
      expect(screen.getByRole("heading", { name: "Archived IPs" })).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
  });

  it("filters archived IPs by search and category, sorts them, and clears back to the full list", async () => {
    await renderPage();
    await waitForArchivedSection();

    expect(archivedIpOrder()).toEqual([
      "Zeta Files",
      "Arc Light",
      "Moon Harbor",
    ]);

    fireEvent.change(screen.getByRole("searchbox", { name: "Search archived IPs" }), {
      target: { value: "moon" },
    });

    expect(archivedIpOrder()).toEqual(["Moon Harbor"]);
    expect(screen.getByText("1 of 3 archived IPs")).toBeTruthy();

    fireEvent.change(screen.getByRole("searchbox", { name: "Search archived IPs" }), {
      target: { value: "" },
    });
    fireEvent.change(screen.getByRole("combobox", { name: "Archived category" }), {
      target: { value: "Fantasy" },
    });

    expect(archivedIpOrder()).toEqual([
      "Zeta Files",
      "Moon Harbor",
    ]);

    fireEvent.click(screen.getByRole("button", { name: "Clear archived filters" }));

    fireEvent.change(screen.getByRole("combobox", { name: "Archived sort by" }), {
      target: { value: "za" },
    });

    expect(archivedIpOrder()).toEqual([
      "Zeta Files",
      "Moon Harbor",
      "Arc Light",
    ]);
    expect(screen.getByText("3 archived IPs")).toBeTruthy();
  });

  it("keeps archived actions available on filtered rows", async () => {
    await renderPage();
    await waitForArchivedSection();

    fireEvent.change(screen.getByRole("searchbox", { name: "Search archived IPs" }), {
      target: { value: "arc" },
    });

    const archived = archivedSection();
    expect(within(archived).getByRole("button", { name: "View" })).toBeTruthy();
    expect(within(archived).getByRole("button", { name: "Re-watch" })).toBeTruthy();
  });
});

describe("Home agent findings", () => {
  it("handles dashboard payloads that omit findings arrays", async () => {
    const partialPayload = {
      topics: [],
      portfolio_signals: [],
      new_discoveries: [
        {
          topic_id: null,
          display_name: "New Book",
          headline: "New Book (+80%)",
          source: "kindle",
          signal_level: "Early but rising",
          asin: "B000TEST",
        },
      ],
      new_alert_count: 1,
      summary_line: "Tracking 0 IPs / 1 new alert this week",
    };

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/dashboard/summary")) return jsonResponse(partialPayload);
      if (url.includes("/api/watchlist/archived")) return jsonResponse({ items: archivedPayload });
      return jsonResponse({});
    });

    await act(async () => {
      render(<MemoryRouter initialEntries={["/"]}><Home /></MemoryRouter>);
      await Promise.resolve();
      await Promise.resolve();
    });

    const link = await screen.findByRole("link", { name: /New Book/i });
    expect(link.getAttribute("href")).toBe("/book/B000TEST");
    expect(screen.getByRole("heading", { name: "Agent Findings" })).toBeTruthy();
  });

  it("shows Agent Findings section when findings exist", async () => {
    const findingsPayload = {
      ...dashboardPayload,
      agent_findings: [
        {
          id: 99,
          source: "kindle",
          subject_title: "Hot Book",
          subject_author: "Famous Author",
          corroboration_score: 82,
          triage_status: "high",
          triage_reasons: ["Google Trends avg=70", "Reddit 20 posts"],
          improvement: 1.2,
          detected_date: "2026-03-20",
          topic_id: null,
          ai_digest: "Strong surge across platforms.",
          web_intel_summary: "Trade coverage and fan buzz are both climbing.",
        },
      ],
      high_alert_count: 1,
    };

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/dashboard/summary")) return jsonResponse(findingsPayload);
      if (url.includes("/api/watchlist/archived")) return jsonResponse({ items: archivedPayload });
      return jsonResponse({});
    });

    await act(async () => {
      render(<MemoryRouter initialEntries={["/"]}><Home /></MemoryRouter>);
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getByRole("heading", { name: "Agent Findings" })).toBeTruthy();
    expect(screen.getByText("Hot Book -- Famous Author")).toBeTruthy();
    expect(screen.getByText("High confidence")).toBeTruthy();
    expect(screen.getByText("Internal score 82/100")).toBeTruthy();
    expect(screen.getByText(/AI Brief:/)).toBeTruthy();
    expect(screen.getByText("Strong surge across platforms.")).toBeTruthy();
    expect(screen.getByText(/Web Intelligence:/)).toBeTruthy();
    expect(screen.getByText("Trade coverage and fan buzz are both climbing.")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "View all in Kindle alerts" })).toBeNull();
  });

  it("paginates Agent Findings when the list exceeds one page", async () => {
    const findingsPayload = {
      ...dashboardPayload,
      agent_findings: Array.from({ length: 11 }, (_, index) => ({
        id: 200 + index,
        source: "kindle",
        subject_title: `Paged Finding ${index + 1}`,
        subject_author: "Author",
        corroboration_score: 80 - index,
        triage_status: "high",
        triage_reasons: ["Google Trends avg=70"],
        improvement: 1.0,
        detected_date: "2026-03-20",
        topic_id: null,
        ai_digest: null,
        web_intel_summary: null,
      })),
      high_alert_count: 11,
    };

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/dashboard/summary")) return jsonResponse(findingsPayload);
      if (url.includes("/api/watchlist/archived")) return jsonResponse({ items: archivedPayload });
      return jsonResponse({});
    });

    await act(async () => {
      render(<MemoryRouter initialEntries={["/"]}><Home /></MemoryRouter>);
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getByText("Paged Finding 1 -- Author")).toBeTruthy();
    expect(screen.getByText("Paged Finding 10 -- Author")).toBeTruthy();
    expect(screen.queryByText("Paged Finding 11 -- Author")).toBeNull();
    expect(screen.getByText("Showing 1-10 of 11")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Page 1" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Page 2" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Go to Agent Findings page" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Page 2" }));

    expect(screen.queryByText("Paged Finding 1 -- Author")).toBeNull();
    expect(screen.getByText("Paged Finding 11 -- Author")).toBeTruthy();
    expect(screen.getByText("Showing 11-11 of 11")).toBeTruthy();
  });

  it("sorts Agent Findings independently from Review Queue", async () => {
    const mixedPayload = {
      ...dashboardPayload,
      agent_findings: [
        {
          id: 1,
          source: "kindle",
          subject_title: "Low Score Newer",
          subject_author: "Author",
          corroboration_score: 20,
          triage_status: "high",
          triage_reasons: [],
          improvement: 0.5,
          detected_date: "2026-03-30",
          topic_id: null,
          ai_digest: null,
          web_intel_summary: null,
        },
        {
          id: 2,
          source: "kindle",
          subject_title: "High Score Older",
          subject_author: "Author",
          corroboration_score: 90,
          triage_status: "high",
          triage_reasons: [],
          improvement: 1.5,
          detected_date: "2026-03-01",
          topic_id: null,
          ai_digest: null,
          web_intel_summary: null,
        },
      ],
      review_queue: [
        {
          id: 3,
          source: "tiktok_book",
          subject_title: "Queue Older",
          subject_author: "Author",
          corroboration_score: 50,
          triage_status: "medium",
          triage_reasons: [],
          improvement: 0.4,
          detected_date: "2026-03-10",
          topic_id: null,
          ai_digest: null,
          web_intel_summary: null,
          asin: null,
          group_ids: [1],
          book_title: "Queue Older",
        },
        {
          id: 4,
          source: "tiktok_book",
          subject_title: "Queue Newer",
          subject_author: "Author",
          corroboration_score: 30,
          triage_status: "medium",
          triage_reasons: [],
          improvement: 0.8,
          detected_date: "2026-03-29",
          topic_id: null,
          ai_digest: null,
          web_intel_summary: null,
          asin: null,
          group_ids: [1],
          book_title: "Queue Newer",
        },
      ],
      high_alert_count: 2,
      review_alert_count: 2,
    };

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/dashboard/summary")) return jsonResponse(mixedPayload);
      if (url.includes("/api/watchlist/archived")) return jsonResponse({ items: archivedPayload });
      return jsonResponse({});
    });

    await act(async () => {
      render(<MemoryRouter initialEntries={["/"]}><Home /></MemoryRouter>);
      await Promise.resolve();
      await Promise.resolve();
    });

    const findingsSort = screen.getByRole("combobox", { name: "Sort Agent Findings by" });
    const reviewSort = screen.getByRole("combobox", { name: "Sort Review Queue by" });

    expect(screen.getAllByText(/Author$/)[0]?.textContent).toContain("High Score Older -- Author");
    expect(screen.getAllByText(/Author$/)[2]?.textContent).toContain("Queue Older -- Author");

    fireEvent.change(findingsSort, { target: { value: "newest" } });

    expect(screen.getAllByText(/Author$/)[0]?.textContent).toContain("Low Score Newer -- Author");
    expect((reviewSort as HTMLSelectElement).value).toBe("score");
    expect(screen.getAllByText(/Author$/)[2]?.textContent).toContain("Queue Older -- Author");
  });

  it("explains agent findings and summary terms with a direct about-the-data link", async () => {
    const findingsPayload = {
      ...dashboardPayload,
      summary_line: "Tracking 3 IPs / 1 heating up / 1 cooling off / 1 high-confidence finding",
      agent_findings: [
        {
          id: 99,
          source: "kindle",
          subject_title: "Hot Book",
          subject_author: "Famous Author",
          corroboration_score: 82,
          triage_status: "high",
          triage_reasons: ["Google Trends avg=70", "Reddit 20 posts"],
          improvement: 1.2,
          detected_date: "2026-03-20",
          topic_id: null,
          ai_digest: "Strong surge across platforms.",
          web_intel_summary: "Trade coverage and fan buzz are both climbing.",
        },
      ],
      high_alert_count: 1,
    };

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/dashboard/summary")) return jsonResponse(findingsPayload);
      if (url.includes("/api/watchlist/archived")) return jsonResponse({ items: archivedPayload });
      return jsonResponse({});
    });

    await act(async () => {
      render(<MemoryRouter initialEntries={["/"]}><Home /></MemoryRouter>);
      await Promise.resolve();
      await Promise.resolve();
    });

    const link = screen.getByRole("link", { name: "About the Data" });
    const explainer = link.closest("p");
    expect(explainer?.textContent).toContain(
      "Agent Findings are books or IP the agent detected from strong Kindle or TikTok signals",
    );
    expect(explainer?.textContent).toContain("AI Brief summarizes the full corroboration picture.");
    expect(explainer?.textContent).toContain(
      "cooling off means a tracked IP's composite score is down at least 20% vs roughly a week ago.",
    );
    expect(link.getAttribute("href")).toBe("/about-the-data#dashboard-signals");
  });

  it("shows empty state message when no findings", async () => {
    await renderPage();

    expect(screen.getByRole("heading", { name: "Agent Findings" })).toBeTruthy();
    expect(
      screen.getByText(/No high-confidence signals detected in the last 30 days/)
    ).toBeTruthy();
  });

  it("shows a medium-confidence review queue with discovery deep links", async () => {
    const reviewPayload = {
      ...dashboardPayload,
      review_queue: [
        {
          id: 44,
          source: "tiktok_book",
          subject_title: "Skybound",
          subject_author: "N. Ray",
          corroboration_score: 38,
          triage_status: "medium",
          triage_reasons: ["origin TikTok spike", "Google Trends avg=45"],
          improvement: 1.1,
          detected_date: "2026-03-21",
          topic_id: null,
          ai_digest: null,
          asin: null,
          group_ids: [11, 12],
          book_title: "Skybound",
        },
      ],
      review_alert_count: 1,
    };

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/dashboard/summary")) return jsonResponse(reviewPayload);
      if (url.includes("/api/watchlist/archived")) return jsonResponse({ items: archivedPayload });
      return jsonResponse({});
    });

    await act(async () => {
      render(<MemoryRouter initialEntries={["/"]}><Home /></MemoryRouter>);
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getByRole("heading", { name: "Review Queue" })).toBeTruthy();
    const link = screen.getByRole("link", { name: "Skybound -- N. Ray" });
    expect(link.getAttribute("href")).toContain("/tiktok?");
    expect(link.getAttribute("href")).toContain("book_title=Skybound");
    expect(link.getAttribute("href")).toContain("group_id=11");
    expect(link.getAttribute("href")).toContain("group_id=12");
    expect(link.getAttribute("href")).toContain("triage_status=medium");
  });

  it("shows the Kindle alerts footer link under Review Queue when Kindle candidates exist", async () => {
    const reviewPayload = {
      ...dashboardPayload,
      review_queue: [
        {
          id: 77,
          source: "kindle",
          subject_title: "Queued Kindle Book",
          subject_author: "A. Author",
          corroboration_score: 24,
          triage_status: "medium",
          triage_reasons: ["origin Kindle spike", "TikTok 19 posts"],
          improvement: 0.9,
          detected_date: "2026-03-21",
          topic_id: null,
          ai_digest: null,
          asin: "B000TEST",
          group_ids: null,
          book_title: null,
        },
      ],
      review_alert_count: 1,
    };

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/dashboard/summary")) return jsonResponse(reviewPayload);
      if (url.includes("/api/watchlist/archived")) return jsonResponse({ items: archivedPayload });
      return jsonResponse({});
    });

    await act(async () => {
      render(<MemoryRouter initialEntries={["/"]}><Home /></MemoryRouter>);
      await Promise.resolve();
      await Promise.resolve();
    });

    const link = screen.getByRole("link", { name: "View all in Kindle alerts" });
    expect(link.getAttribute("href")).toBe("/kindle?triage_status=medium");
  });

  it("paginates Review Queue when medium candidates exceed one page", async () => {
    const reviewPayload = {
      ...dashboardPayload,
      review_queue: Array.from({ length: 11 }, (_, index) => ({
        id: 500 + index,
        source: "tiktok_book",
        subject_title: `Review Candidate ${index + 1}`,
        subject_author: "Author",
        corroboration_score: 40 - index,
        triage_status: "medium",
        triage_reasons: ["origin TikTok spike"],
        improvement: 0.8,
        detected_date: "2026-03-21",
        topic_id: null,
        ai_digest: null,
        web_intel_summary: null,
        asin: null,
        group_ids: [11],
        book_title: `Review Candidate ${index + 1}`,
      })),
      review_alert_count: 11,
    };

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/dashboard/summary")) return jsonResponse(reviewPayload);
      if (url.includes("/api/watchlist/archived")) return jsonResponse({ items: archivedPayload });
      return jsonResponse({});
    });

    await act(async () => {
      render(<MemoryRouter initialEntries={["/"]}><Home /></MemoryRouter>);
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getByText("Review Candidate 1 -- Author")).toBeTruthy();
    expect(screen.getByText("Review Candidate 10 -- Author")).toBeTruthy();
    expect(screen.queryByText("Review Candidate 11 -- Author")).toBeNull();
    expect(screen.getByText("Showing 1-10 of 11")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Page 1" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Page 2" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Go to Review Queue page" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Page 2" }));

    expect(screen.queryByText("Review Candidate 1 -- Author")).toBeNull();
    expect(screen.getByText("Review Candidate 11 -- Author")).toBeTruthy();
    expect(screen.getByText("Showing 11-11 of 11")).toBeTruthy();
  });

  it("hydrates missing web intel summaries in the background after the dashboard renders", async () => {
    let resolveRefresh: ((value: Response) => void) | null = null;
    const findingsPayload = {
      ...dashboardPayload,
      agent_findings: [
        {
          id: 99,
          source: "kindle",
          subject_title: "Hot Book",
          subject_author: "Famous Author",
          corroboration_score: 82,
          triage_status: "high",
          triage_reasons: ["Google Trends avg=70", "Reddit 20 posts"],
          improvement: 1.2,
          detected_date: "2026-03-20",
          topic_id: null,
          ai_digest: null,
          web_intel_summary: null,
        },
      ],
      review_queue: [
        {
          id: 44,
          source: "tiktok_book",
          subject_title: "Skybound",
          subject_author: "N. Ray",
          corroboration_score: 38,
          triage_status: "medium",
          triage_reasons: ["origin TikTok spike", "Google Trends avg=45"],
          improvement: 1.1,
          detected_date: "2026-03-21",
          topic_id: null,
          ai_digest: null,
          web_intel_summary: null,
          asin: null,
          group_ids: [11, 12],
          book_title: "Skybound",
        },
      ],
      high_alert_count: 1,
      review_alert_count: 1,
    };

    fetchSpy.mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      if (url.includes("/api/dashboard/summary")) return jsonResponse(findingsPayload);
      if (url.includes("/api/dashboard/findings/web-intel") && method === "POST") {
        return new Promise((resolve) => {
          resolveRefresh = resolve;
        });
      }
      if (url.includes("/api/watchlist/archived")) return jsonResponse({ items: archivedPayload });
      return jsonResponse({});
    });

    await act(async () => {
      render(<MemoryRouter initialEntries={["/"]}><Home /></MemoryRouter>);
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getAllByText("Web Intelligence loading...")).toHaveLength(2);

    const flushRefresh =
      resolveRefresh ??
      ((_response: Response) => {
        throw new Error("Expected dashboard web intelligence refresh resolver");
      });
    flushRefresh(
      new Response(
        JSON.stringify({
          items: [
            {
              alert_id: 99,
              status: "ready",
              web_intel_summary: "Hot Book is breaking into broader online conversation.",
            },
            {
              alert_id: 44,
              status: "ready",
              web_intel_summary: "Skybound is starting to show crossover buzz beyond TikTok.",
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
        screen.getByText("Hot Book is breaking into broader online conversation."),
      ).toBeTruthy();
      expect(
        screen.getByText("Skybound is starting to show crossover buzz beyond TikTok."),
      ).toBeTruthy();
    });
  });
});
