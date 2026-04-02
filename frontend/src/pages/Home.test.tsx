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
  topics: [],
  portfolio_signals: [],
  new_discoveries: [
    {
      topic_id: null,
      display_name: "Fresh Paperback",
      headline: "Fresh Paperback (+80%)",
      source: "kindle",
      category: "Romantic Suspense",
      signal_level: "Early but rising",
      asin: "B000TEST",
    },
    {
      topic_id: null,
      display_name: "Tok Hit",
      headline: "Tok Hit",
      source: "tiktok_book",
      signal_level: "New signal",
      book_title: "Tok Hit",
      group_ids: [11, 22],
    },
  ],
  new_alert_count: 2,
  agent_findings: [
    {
      id: 10,
      source: "kindle",
      subject_title: "Alpha Signal",
      subject_author: "A. Writer",
      corroboration_score: 78.2,
      triage_status: "high",
      status: "promoted",
      triage_reasons: ["broad corroboration"],
      improvement: 0.92,
      detected_date: "2026-03-30",
      topic_id: 101,
      ai_digest: "Worth reviewing first.",
      asin: "B001ALPHA",
      category: "Romantic Suspense",
    },
    {
      id: 11,
      source: "kindle",
      subject_title: "Gamma Signal",
      subject_author: "G. Writer",
      corroboration_score: 66.3,
      triage_status: "high",
      status: "promoted",
      triage_reasons: ["repeat corroboration"],
      improvement: 0.65,
      detected_date: "2026-03-28",
      topic_id: 102,
      ai_digest: "Also already tracked.",
      asin: "B001GAMMA",
      category: "Dark Fantasy",
    },
  ],
  review_queue: [
    {
      id: 20,
      source: "tiktok_book",
      subject_title: "Beta Watch",
      subject_author: "B. Author",
      corroboration_score: 54.1,
      triage_status: "high",
      status: "new",
      triage_reasons: ["needs review"],
      improvement: 0.48,
      detected_date: "2026-03-29",
      topic_id: null,
      ai_digest: "Interesting, but not ready to promote.",
      asin: null,
      book_title: "Beta Watch",
      group_ids: [7],
    },
    {
      id: 21,
      source: "kindle",
      subject_title: "Delta Queue",
      subject_author: "D. Author",
      corroboration_score: 49.4,
      triage_status: "medium",
      status: "new",
      triage_reasons: ["already linked"],
      improvement: 0.31,
      detected_date: "2026-03-27",
      topic_id: 202,
      ai_digest: "Has an existing topic but is not active.",
      asin: "B00DELTA",
      category: "Psychological Thriller",
    },
  ],
  high_alert_count: 5,
  review_alert_count: 2,
  summary_line: "Tracking 12 IPs / 5 high-signal alerts",
};

let fetchSpy: ReturnType<typeof vi.spyOn>;
const requests: Array<{ method: string; url: string; body: unknown }> = [];
let currentDashboard: typeof dashboardPayload;

function normalizeUrl(url: string) {
  if (!url.startsWith("http://") && !url.startsWith("https://")) return url;
  const parsed = new URL(url);
  return `${parsed.pathname}${parsed.search}`;
}

beforeEach(() => {
  invalidateCache();
  requests.length = 0;
  currentDashboard = structuredClone(dashboardPayload);
  fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : null;
    requests.push({
      method,
      url: normalizeUrl(url),
      body,
    });

    if (url.includes("/api/dashboard/summary")) {
      return jsonResponse(currentDashboard);
    }
    if (url.includes("/api/watchlist/remove")) {
      const topicIds = (body as { topic_ids?: number[] } | null)?.topic_ids ?? [];
      currentDashboard.agent_findings = currentDashboard.agent_findings.filter(
        (finding) => !topicIds.includes(finding.topic_id ?? -1),
      );
      return jsonResponse({ ok: true });
    }
    if (url.includes("/api/dashboard/agent-findings/mark-seen")) {
      const alertIds = (body as { alert_ids?: number[] } | null)?.alert_ids ?? [];
      currentDashboard.agent_findings = currentDashboard.agent_findings.filter(
        (finding) => !alertIds.includes(finding.id),
      );
      return jsonResponse({
        ok: true,
        items: alertIds.map((alertId) => {
          const finding = dashboardPayload.agent_findings.find((item) => item.id === alertId);
          return {
            alert_id: alertId,
            topic_id: finding?.topic_id ?? null,
            previous_last_seen_alert_id: null,
            previous_last_seen_detected_date: null,
          };
        }),
      });
    }
    if (url.includes("/api/dashboard/agent-findings/undo-seen")) {
      const items = (body as { items?: Array<{ alert_id?: number }> } | null)?.items ?? [];
      const alertIds = items
        .map((item) => item.alert_id ?? null)
        .filter((alertId): alertId is number => alertId != null);
      const restored = dashboardPayload.agent_findings.filter((finding) => alertIds.includes(finding.id));
      currentDashboard.agent_findings = [...restored, ...currentDashboard.agent_findings];
      return jsonResponse({ ok: true });
    }
    if (url.includes("/api/alerts/20/promote")) {
      currentDashboard.review_queue = currentDashboard.review_queue.filter((finding) => finding.id !== 20);
      return jsonResponse({ topic_id: 303, job_id: null });
    }
    if (url.includes("/api/alerts/20/status")) {
      if ((body as { status?: string } | null)?.status === "dismissed") {
        currentDashboard.review_queue = currentDashboard.review_queue.filter((finding) => finding.id !== 20);
      }
      return jsonResponse({ ok: true });
    }
    if (url.includes("/api/alerts/21/status")) {
      const nextStatus = (body as { status?: string } | null)?.status;
      if (nextStatus === "new" || nextStatus === "dismissed") {
        currentDashboard.review_queue = currentDashboard.review_queue.filter((finding) => finding.id !== 21);
      }
      return jsonResponse({ ok: true });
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

  await waitFor(() => {
    expect(screen.getByRole("heading", { name: "Inbox" })).toBeTruthy();
  });
}

describe("Home Inbox", () => {
  it("surfaces source queue links and only triage-first sections", async () => {
    await renderPage();

    expect(screen.getByRole("link", { name: "Kindle alerts" }).getAttribute("href")).toBe("/kindle");
    expect(screen.getByRole("link", { name: "TikTok alerts" }).getAttribute("href")).toBe("/tiktok");
    const findingsSection = screen.getByRole("heading", { name: "Agent Findings" }).closest("section") as HTMLElement;
    expect(within(findingsSection).getByText("2 findings")).toBeTruthy();

    const headings = screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent?.trim());
    expect(headings).toEqual(["Agent Findings", "Review Queue", "New Discoveries"]);

    expect(screen.queryByRole("heading", { name: "Portfolio Signals" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Tracked IPs" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Archived IPs" })).toBeNull();
  });

  it("keeps review queue below Agent Findings with distinct explanatory copy", async () => {
    await renderPage();

    const findingsSection = screen.getByRole("heading", { name: "Agent Findings" }).closest("section") as HTMLElement;
    const reviewSection = screen.getByRole("heading", { name: "Review Queue" }).closest("section") as HTMLElement;

    expect(
      within(findingsSection).getByText(/list of promoted findings the agent already added to Watchlist \/ Portfolio/i),
    ).toBeTruthy();
    expect(
      within(findingsSection).getByText(/use seen to clear a title from inbox while keeping it on watchlist/i),
    ).toBeTruthy();
    expect(
      within(findingsSection).getByText(/internal rank is a relative ordering signal based on corroboration quality, not a probability/i),
    ).toBeTruthy();
    expect(
      within(reviewSection).getByText(/actionable alerts that have not been promoted yet/i),
    ).toBeTruthy();
  });

  it("routes new discoveries into primary source review flows", async () => {
    await renderPage();

    expect(screen.getByRole("link", { name: /Fresh Paperback/i }).getAttribute("href")).toBe("/book/B000TEST");
    expect(screen.getByRole("link", { name: "Tok Hit" }).getAttribute("href")).toBe(
      "/tiktok?book_title=Tok+Hit&source=inbox&view=discoveries&group_id=11&group_id=22",
    );
  });

  it("uses the canonical TikTok book title in discovery deep links even when the inbox copy is decorated", async () => {
    currentDashboard.new_discoveries = [
      {
        topic_id: null,
        display_name: "Tok Hit is back on BookTok",
        headline: "Tok Hit is back on BookTok",
        source: "tiktok_book",
        signal_level: "New signal",
        book_title: "Tok Hit",
        group_ids: [11],
      },
    ];

    await renderPage();

    expect(
      screen
        .getByRole("link", { name: "Tok Hit is back on BookTok" })
        .getAttribute("href"),
    ).toBe("/tiktok?book_title=Tok+Hit&source=inbox&view=discoveries&group_id=11");
  });

  it("shows Kindle categories on dashboard cards", async () => {
    await renderPage();

    const findingsSection = screen.getByRole("heading", { name: "Agent Findings" }).closest("section") as HTMLElement;
    const reviewSection = screen.getByRole("heading", { name: "Review Queue" }).closest("section") as HTMLElement;
    const discoveriesSection = screen.getByRole("heading", { name: "New Discoveries" }).closest("section") as HTMLElement;

    expect(within(findingsSection).getAllByText("Romantic Suspense").length).toBeGreaterThan(0);
    expect(within(reviewSection).getByText("Psychological Thriller")).toBeTruthy();
    expect(within(discoveriesSection).getAllByText("Romantic Suspense").length).toBeGreaterThan(0);
  });

  it("adds category controls for Agent Findings and New Discoveries", async () => {
    await renderPage();

    const agentFindingsSection = screen.getByRole("heading", { name: "Agent Findings" }).closest("section") as HTMLElement;
    const discoveriesSection = screen.getByRole("heading", { name: "New Discoveries" }).closest("section") as HTMLElement;

    const agentFindingsSort = within(agentFindingsSection).getByRole("combobox", {
      name: "Sort Agent Findings by",
    });
    expect(
      Array.from(agentFindingsSort.querySelectorAll("option")).some(
        (option) => option.textContent === "Category A-Z",
      ),
    ).toBe(true);

    const agentFindingsFilter = within(agentFindingsSection).getByRole("combobox", {
      name: "Filter Agent Findings by category",
    });
    fireEvent.change(agentFindingsFilter, { target: { value: "Dark Fantasy" } });
    expect(within(agentFindingsSection).getByText("Gamma Signal -- G. Writer")).toBeTruthy();
    expect(within(agentFindingsSection).queryByText("Alpha Signal -- A. Writer")).toBeNull();

    const discoveriesSort = within(discoveriesSection).getByRole("combobox", {
      name: "Sort New Discoveries by",
    });
    expect(
      Array.from(discoveriesSort.querySelectorAll("option")).some(
        (option) => option.textContent === "Category A-Z",
      ),
    ).toBe(true);

    const discoveriesFilter = within(discoveriesSection).getByRole("combobox", {
      name: "Filter New Discoveries by category",
    });
    fireEvent.change(discoveriesFilter, { target: { value: "Romantic Suspense" } });
    expect(within(discoveriesSection).getByText(/Fresh Paperback/i)).toBeTruthy();
    expect(within(discoveriesSection).queryByText("Tok Hit")).toBeNull();
  });

  it("bulk-unwatches selected Agent Findings", async () => {
    await renderPage();

    const section = screen.getByRole("heading", { name: "Agent Findings" }).closest("section") as HTMLElement;
    const checkboxes = within(section).getAllByRole("checkbox", { name: /select finding/i });
    fireEvent.click(checkboxes[0]);
    fireEvent.click(checkboxes[1]);
    fireEvent.click(within(section).getByRole("button", { name: "Unwatch selected" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/watchlist/remove",
        body: { topic_ids: [101, 102] },
      });
    });
  });

  it("bulk-marks selected Agent Findings seen", async () => {
    await renderPage();

    const section = screen.getByRole("heading", { name: "Agent Findings" }).closest("section") as HTMLElement;
    const checkboxes = within(section).getAllByRole("checkbox", { name: /select finding/i });
    fireEvent.click(checkboxes[0]);
    fireEvent.click(checkboxes[1]);
    fireEvent.click(within(section).getByRole("button", { name: "Seen selected" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/dashboard/agent-findings/mark-seen",
        body: { alert_ids: [10, 11] },
      });
    });
    await waitFor(() => {
      expect(within(section).queryByText("Alpha Signal -- A. Writer")).toBeNull();
      expect(within(section).queryByText("Gamma Signal -- G. Writer")).toBeNull();
    });
    expect(screen.getByText(/2 removed from agent findings\. still on watchlist/i)).toBeTruthy();
  });

  it("unwatches a single Agent Findings card and refreshes it out of Inbox", async () => {
    await renderPage();

    const section = screen.getByRole("heading", { name: "Agent Findings" }).closest("section") as HTMLElement;
    const card = within(section).getByText("Alpha Signal -- A. Writer").closest(".agent-finding-card") as HTMLElement;
    fireEvent.click(within(card).getByRole("button", { name: "Unwatch Alpha Signal -- A. Writer" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/watchlist/remove",
        body: { topic_ids: [101] },
      });
    });
    await waitFor(() => {
      expect(within(section).queryByText("Alpha Signal -- A. Writer")).toBeNull();
    });
  });

  it("marks a single Agent Findings card seen without unwatching it", async () => {
    await renderPage();

    const section = screen.getByRole("heading", { name: "Agent Findings" }).closest("section") as HTMLElement;
    const card = within(section).getByText("Alpha Signal -- A. Writer").closest(".agent-finding-card") as HTMLElement;
    fireEvent.click(within(card).getByRole("button", { name: "Seen Alpha Signal -- A. Writer" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/dashboard/agent-findings/mark-seen",
        body: { alert_ids: [10] },
      });
    });
    await waitFor(() => {
      expect(within(section).queryByText("Alpha Signal -- A. Writer")).toBeNull();
    });
    expect(screen.getByText(/removed from agent findings\. still on watchlist/i)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Undo" })).toBeTruthy();
  });

  it("undoes Seen for an Agent Finding and restores it to Inbox", async () => {
    await renderPage();

    const section = screen.getByRole("heading", { name: "Agent Findings" }).closest("section") as HTMLElement;
    const card = within(section).getByText("Alpha Signal -- A. Writer").closest(".agent-finding-card") as HTMLElement;
    fireEvent.click(within(card).getByRole("button", { name: "Seen Alpha Signal -- A. Writer" }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Undo" })).toBeTruthy();
    });
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/dashboard/agent-findings/undo-seen",
        body: {
          items: [
            {
              alert_id: 10,
              topic_id: 101,
              previous_last_seen_alert_id: null,
              previous_last_seen_detected_date: null,
            },
          ],
        },
      });
    });
    await waitFor(() => {
      expect(within(section).getByText("Alpha Signal -- A. Writer")).toBeTruthy();
    });
  });

  it("keeps earlier seen items undoable when another card is marked seen", async () => {
    await renderPage();

    const section = screen.getByRole("heading", { name: "Agent Findings" }).closest("section") as HTMLElement;
    const alphaCard = within(section).getByText("Alpha Signal -- A. Writer").closest(".agent-finding-card") as HTMLElement;
    fireEvent.click(within(alphaCard).getByRole("button", { name: "Seen Alpha Signal -- A. Writer" }));

    await waitFor(() => {
      expect(within(section).queryByText("Alpha Signal -- A. Writer")).toBeNull();
    });

    const gammaCard = within(section).getByText("Gamma Signal -- G. Writer").closest(".agent-finding-card") as HTMLElement;
    fireEvent.click(within(gammaCard).getByRole("button", { name: "Seen Gamma Signal -- G. Writer" }));

    await waitFor(() => {
      expect(within(section).queryByText("Gamma Signal -- G. Writer")).toBeNull();
    });
    expect(screen.getByText(/2 removed from agent findings\. still on watchlist/i)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Undo" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/dashboard/agent-findings/undo-seen",
        body: {
          items: [
            {
              alert_id: 10,
              topic_id: 101,
              previous_last_seen_alert_id: null,
              previous_last_seen_detected_date: null,
            },
            {
              alert_id: 11,
              topic_id: 102,
              previous_last_seen_alert_id: null,
              previous_last_seen_detected_date: null,
            },
          ],
        },
      });
    });
    await waitFor(() => {
      expect(within(section).getByText("Alpha Signal -- A. Writer")).toBeTruthy();
      expect(within(section).getByText("Gamma Signal -- G. Writer")).toBeTruthy();
    });
  });

  it("removes a single Agent Findings card before a delayed inbox refresh resolves", async () => {
    const delayedRefresh = deferredJson();
    const staleDashboard = structuredClone(dashboardPayload);
    let summaryRequests = 0;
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

      if (url.includes("/api/dashboard/summary")) {
        summaryRequests += 1;
        if (summaryRequests === 1) return jsonResponse(currentDashboard);
        return delayedRefresh.promise;
      }
      if (url.includes("/api/watchlist/remove")) {
        const topicIds = (body as { topic_ids?: number[] } | null)?.topic_ids ?? [];
        currentDashboard.agent_findings = currentDashboard.agent_findings.filter(
          (finding) => !topicIds.includes(finding.topic_id ?? -1),
        );
        return jsonResponse({ ok: true });
      }
      return jsonResponse({});
    });

    await renderPage();

    const section = screen.getByRole("heading", { name: "Agent Findings" }).closest("section") as HTMLElement;
    const card = within(section).getByText("Alpha Signal -- A. Writer").closest(".agent-finding-card") as HTMLElement;
    fireEvent.click(within(card).getByRole("button", { name: "Unwatch Alpha Signal -- A. Writer" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/watchlist/remove",
        body: { topic_ids: [101] },
      });
    });
    await waitFor(() => {
      expect(within(section).queryByText("Alpha Signal -- A. Writer")).toBeNull();
    });

    await act(async () => {
      delayedRefresh.resolve(staleDashboard);
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(within(section).queryByText("Alpha Signal -- A. Writer")).toBeNull();
    });
  });

  it("bulk-watches selected Review Queue items", async () => {
    await renderPage();

    const section = screen.getByRole("heading", { name: "Review Queue" }).closest("section") as HTMLElement;
    const checkboxes = within(section).getAllByRole("checkbox", { name: /select finding/i });
    fireEvent.click(checkboxes[0]);
    fireEvent.click(checkboxes[1]);

    fireEvent.click(within(section).getByRole("button", { name: "Watch selected" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/alerts/20/promote",
        body: { auto_setup: false },
      });
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/alerts/21/status",
        body: { status: "new" },
      });
    });
  });

  it("bulk-dismisses selected Review Queue items", async () => {
    await renderPage();

    const section = screen.getByRole("heading", { name: "Review Queue" }).closest("section") as HTMLElement;
    const checkboxes = within(section).getAllByRole("checkbox", { name: /select finding/i });
    fireEvent.click(checkboxes[0]);
    fireEvent.click(checkboxes[1]);
    fireEvent.click(within(section).getByRole("button", { name: "Dismiss selected" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/alerts/20/status",
        body: { status: "dismissed" },
      });
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/alerts/21/status",
        body: { status: "dismissed" },
      });
    });
  });

  it("watches a single Review Queue card and refreshes it out of Inbox", async () => {
    await renderPage();

    const section = screen.getByRole("heading", { name: "Review Queue" }).closest("section") as HTMLElement;
    const card = within(section).getByText("Delta Queue -- D. Author").closest(".agent-finding-card") as HTMLElement;
    fireEvent.click(within(card).getByRole("button", { name: "Watch Delta Queue -- D. Author" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/alerts/21/status",
        body: { status: "new" },
      });
    });
    await waitFor(() => {
      expect(within(section).queryByText("Delta Queue -- D. Author")).toBeNull();
    });
  });

  it("removes a single Review Queue card before a delayed inbox refresh resolves", async () => {
    const delayedRefresh = deferredJson();
    const staleDashboard = structuredClone(dashboardPayload);
    let summaryRequests = 0;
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

      if (url.includes("/api/dashboard/summary")) {
        summaryRequests += 1;
        if (summaryRequests === 1) return jsonResponse(currentDashboard);
        return delayedRefresh.promise;
      }
      if (url.includes("/api/alerts/21/status")) {
        currentDashboard.review_queue = currentDashboard.review_queue.filter((finding) => finding.id !== 21);
        return jsonResponse({ ok: true });
      }
      return jsonResponse({});
    });

    await renderPage();

    const section = screen.getByRole("heading", { name: "Review Queue" }).closest("section") as HTMLElement;
    const card = within(section).getByText("Delta Queue -- D. Author").closest(".agent-finding-card") as HTMLElement;
    fireEvent.click(within(card).getByRole("button", { name: "Watch Delta Queue -- D. Author" }));

    await waitFor(() => {
      expect(requests).toContainEqual({
        method: "POST",
        url: "/api/alerts/21/status",
        body: { status: "new" },
      });
    });
    await waitFor(() => {
      expect(within(section).queryByText("Delta Queue -- D. Author")).toBeNull();
    });

    await act(async () => {
      delayedRefresh.resolve(staleDashboard);
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(within(section).queryByText("Delta Queue -- D. Author")).toBeNull();
    });
  });
});
