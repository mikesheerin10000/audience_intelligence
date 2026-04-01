import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import type { AgentFinding } from "../lib/types";
import AgentFindingsCard from "./AgentFindingsCard";

function makeFinding(overrides: Partial<AgentFinding> = {}): AgentFinding {
  return {
    id: 1,
    source: "kindle",
    subject_title: "Test Book",
    subject_author: "Test Author",
    corroboration_score: 78,
    triage_status: "high",
    status: "promoted",
    triage_reasons: ["Google Trends avg=65", "Reddit 15 posts across 5 subreddits"],
    improvement: 0.85,
    detected_date: "2026-03-20",
    topic_id: null,
    ai_digest: "Strong cross-platform surge driven by viral TikTok content.",
    asin: null,
    web_intel_summary: null,
    ...overrides,
  };
}

describe("AgentFindingsCard", () => {
  it("renders title, author, tracked state, and a normalized AI brief", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard
          finding={makeFinding({
            ai_digest:
              "**Executive Briefing:** Strong cross-platform surge driven by viral TikTok content.",
          })}
        />
      </MemoryRouter>,
    );

    expect(screen.getByText("Test Book -- Test Author")).toBeTruthy();
    expect(screen.getByText("Tracked")).toBeTruthy();
    expect(screen.getByText("Internal rank 78")).toBeTruthy();
    expect(
      screen.getByText("Internal rank 78").getAttribute("title"),
    ).toContain("internal ranking signal");
    expect(screen.getByText("KINDLE")).toBeTruthy();
    expect(screen.getByText("+85%")).toBeTruthy();
    expect(screen.getByText(/AI Brief:/)).toBeTruthy();
    expect(screen.getByText("Strong cross-platform surge driven by viral TikTok content.")).toBeTruthy();
    expect(screen.queryByText(/Executive Briefing/i)).toBeNull();
  });

  it("falls back to triage reasons when ai_digest is null", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ ai_digest: null })} />
      </MemoryRouter>,
    );

    expect(screen.getByText(/Google Trends avg=65/)).toBeTruthy();
  });

  it("does not render web intelligence on dashboard cards", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard
          finding={makeFinding({
            ai_digest: null,
            web_intel_summary: "BookTok chatter is accelerating and trade press has started to notice.",
          })}
        />
      </MemoryRouter>,
    );

    expect(screen.queryByText(/Web Intelligence:/)).toBeNull();
    expect(
      screen.queryByText("BookTok chatter is accelerating and trade press has started to notice."),
    ).toBeNull();
  });

  it("does not render a web intel loading placeholder on dashboard cards", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ ai_digest: null, web_intel_summary: null })} />
      </MemoryRouter>,
    );

    expect(screen.queryByText("Web Intelligence loading...")).toBeNull();
  });

  it("handles null corroboration_score", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ corroboration_score: null })} />
      </MemoryRouter>,
    );

    expect(screen.queryByText(/Internal rank/)).toBeNull();
    expect(screen.getByText("Test Book -- Test Author")).toBeTruthy();
  });

  it("links to topic page when topic_id is set", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ topic_id: 42 })} />
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "Test Book -- Test Author" });
    expect(link.getAttribute("href")).toBe("/topics/42?alert_id=1");
  });

  it("links to book detail page via ASIN when topic_id is null", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ topic_id: null, asin: "B000TEST" })} />
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "Test Book -- Test Author" });
    expect(link.getAttribute("href")).toBe("/book/B000TEST");
  });

  it("links promoted tiktok book findings to the tracked topic instead of TikTok discovery", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard
          finding={makeFinding({
            source: "tiktok_book",
            topic_id: 42,
            asin: null,
            book_title: "Test Book",
            group_ids: [11],
          })}
        />
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "Test Book -- Test Author" });
    expect(link.getAttribute("href")).toBe("/topics/42?alert_id=1");
  });

  it("links tiktok book findings to book detail when an ASIN is already known", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard
          finding={makeFinding({
            source: "tiktok_book",
            topic_id: null,
            asin: "B000TEST",
            book_title: "Test Book",
            group_ids: [11],
          })}
        />
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "Test Book -- Test Author" });
    expect(link.getAttribute("href")).toBe("/book/B000TEST");
  });

  it("links untracked tiktok book findings back into TikTok discovery from Inbox", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard
          finding={makeFinding({
            source: "tiktok_book",
            topic_id: null,
            asin: null,
            book_title: "Test Book",
            group_ids: [11, 12],
            status: "new",
            triage_status: "medium",
          })}
        />
      </MemoryRouter>,
    );

    expect(screen.getByText("Needs review")).toBeTruthy();
    const link = screen.getByRole("link", { name: "Test Book -- Test Author" });
    expect(link.getAttribute("href")).toBe(
      "/tiktok?book_title=Test+Book&source=inbox&view=discoveries&triage_status=medium&group_id=11&group_id=12",
    );
  });

  it("links to kindle alerts when kindle source with no topic_id or asin", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ source: "kindle", topic_id: null, asin: null })} />
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "Test Book -- Test Author" });
    expect(link.getAttribute("href")).toBe("/kindle?triage_status=high");
  });

  it("links to tiktok page for tiktok_book source with no topic_id", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ source: "tiktok_book", topic_id: null, asin: null })} />
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "Test Book -- Test Author" });
    expect(link.getAttribute("href")).toBe("/tiktok?triage_status=high");
  });

  it("links to instagram page for instagram_group source with no topic_id", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ source: "instagram_group", topic_id: null, asin: null })} />
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "Test Book -- Test Author" });
    expect(link.getAttribute("href")).toBe("/instagram?triage_status=high");
  });

  it("renders title without author when subject_author is null", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ subject_author: null })} />
      </MemoryRouter>,
    );

    expect(screen.getByText("Test Book")).toBeTruthy();
  });
});
