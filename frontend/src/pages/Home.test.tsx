import { act, render, screen, waitFor, within } from "@testing-library/react";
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
  topics: [],
  portfolio_signals: [],
  new_discoveries: [
    {
      topic_id: null,
      display_name: "Fresh Paperback",
      headline: "Fresh Paperback (+80%)",
      source: "kindle",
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
      topic_id: null,
      ai_digest: "Worth reviewing first.",
      asin: "B001ALPHA",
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
  ],
  high_alert_count: 5,
  review_alert_count: 1,
  summary_line: "Tracking 12 IPs / 5 high-signal alerts",
};

let fetchSpy: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  invalidateCache();
  fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);

    if (url.includes("/api/dashboard/summary")) {
      return jsonResponse(dashboardPayload);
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
    expect(screen.getByText("1 finding")).toBeTruthy();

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
});
