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
    triage_reasons: ["Google Trends avg=65", "Reddit 15 posts across 5 subreddits"],
    improvement: 0.85,
    detected_date: "2026-03-20",
    topic_id: null,
    ai_digest: "Strong cross-platform surge driven by viral TikTok content.",
    asin: null,
    ...overrides,
  };
}

describe("AgentFindingsCard", () => {
  it("renders title, author, score, and AI digest", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding()} />
      </MemoryRouter>,
    );

    expect(screen.getByText("Test Book -- Test Author")).toBeTruthy();
    expect(screen.getByText("Score 78")).toBeTruthy();
    expect(screen.getByText("KINDLE")).toBeTruthy();
    expect(screen.getByText("+85%")).toBeTruthy();
    expect(screen.getByText("Strong cross-platform surge driven by viral TikTok content.")).toBeTruthy();
  });

  it("falls back to triage reasons when ai_digest is null", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ ai_digest: null })} />
      </MemoryRouter>,
    );

    expect(screen.getByText(/Google Trends avg=65/)).toBeTruthy();
  });

  it("handles null corroboration_score", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ corroboration_score: null })} />
      </MemoryRouter>,
    );

    expect(screen.queryByText(/Score/)).toBeNull();
    expect(screen.getByText("Test Book -- Test Author")).toBeTruthy();
  });

  it("links to topic page when topic_id is set", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ topic_id: 42 })} />
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "Test Book -- Test Author" });
    expect(link.getAttribute("href")).toBe("/topics/42");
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

  it("links to filtered alerts list when both topic_id and asin are null", () => {
    render(
      <MemoryRouter>
        <AgentFindingsCard finding={makeFinding({ topic_id: null, asin: null })} />
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "Test Book -- Test Author" });
    expect(link.getAttribute("href")).toBe("/kindle?triage_status=high");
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
