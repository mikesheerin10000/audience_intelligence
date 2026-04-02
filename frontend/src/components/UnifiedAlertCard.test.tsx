import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import UnifiedAlertCard from "./UnifiedAlertCard";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("UnifiedAlertCard triage labels", () => {
  it("shows client-facing confidence labels and keeps the numeric score in the tooltip", () => {
    render(
      <MemoryRouter>
        <UnifiedAlertCard
          alert={{
            id: 99,
            source: "kindle",
            alert_type: "bsr_spike",
            subject_type: "book",
            subject_title: "Fourth Wing",
            subject_author: "Rebecca Yarros",
            source_ref: { asin: "B000TEST", book_id: 1, category_id: 1 },
            spike_metric: "bsr",
            current_value: 100,
            avg_7d: 150,
            avg_30d: 300,
            improvement: 0.66,
            details: {},
            corroboration: null,
            topic_id: null,
            detected_date: "2026-03-14",
            status: "new",
            corroboration_score: 34,
            triage_status: "high",
            triage_reasons: ["Google Trends avg=65", "Reddit 15 posts across 5 subreddits"],
            triage_source_scores: null,
          }}
          actions={<></>}
        />
      </MemoryRouter>,
    );

    const chip = screen.getByText("High confidence");
    expect(chip).toBeTruthy();
    expect(chip.getAttribute("title")).toContain("Internal ranking index: 34");
    expect(chip.getAttribute("title")).toContain("not a probability");
    expect(screen.queryByText(/HIGH 34/)).toBeNull();
  });
});

describe("UnifiedAlertCard Instagram corroboration", () => {
  it("renders structured Instagram corroboration details", () => {
    render(
      <MemoryRouter>
        <UnifiedAlertCard
          alert={{
            id: 1,
            source: "kindle",
            alert_type: "bsr_spike",
            subject_type: "book",
            subject_title: "Fourth Wing",
            subject_author: "Rebecca Yarros",
            source_ref: { asin: "B000TEST", book_id: 1, category_id: 1 },
            spike_metric: "bsr",
            current_value: 100,
            avg_7d: 150,
            avg_30d: 300,
            improvement: 0.66,
            details: {},
            corroboration: {
              instagram: {
                status: "ready",
                generated_hashtags: ["fourthwing", "rebeccayarros"],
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
              },
            },
            topic_id: null,
            detected_date: "2026-03-14",
            status: "new",
            corroboration_score: null,
            triage_status: null,
            triage_reasons: null,
            triage_source_scores: null,
          }}
          actions={<></>}
        />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByText(/Corroboration/));

    expect(screen.getByText("Generated hashtags")).toBeTruthy();
    expect(screen.getByText("#fourthwing")).toBeTruthy();
    expect(screen.getByText("#rebeccayarros")).toBeTruthy();
    expect(screen.getByText(/readername/)).toBeTruthy();
  });

  it("can hide Instagram corroboration for Kindle-specific views", () => {
    render(
      <MemoryRouter>
        <UnifiedAlertCard
          alert={{
            id: 11,
            source: "kindle",
            alert_type: "bsr_spike",
            subject_type: "book",
            subject_title: "Fourth Wing",
            subject_author: "Rebecca Yarros",
            source_ref: { asin: "B000TEST", book_id: 1, category_id: 1 },
            spike_metric: "bsr",
            current_value: 100,
            avg_7d: 150,
            avg_30d: 300,
            improvement: 0.66,
            details: {},
            corroboration: {
              reddit: {
                recent_posts: 2,
                unique_subreddits: 1,
              },
              instagram: {
                status: "ready",
                generated_hashtags: ["fourthwing"],
              },
            },
            topic_id: null,
            detected_date: "2026-03-14",
            status: "new",
            corroboration_score: null,
            triage_status: null,
            triage_reasons: null,
            triage_source_scores: null,
          }}
          actions={<></>}
          hiddenCorroborationSources={["instagram"]}
        />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByText(/Corroboration/));

    expect(screen.getByText("Reddit")).toBeTruthy();
    expect(screen.queryByText("Instagram")).toBeNull();
    expect(screen.queryByText("Generated hashtags")).toBeNull();
  });

  it("shows a visible error when other categories fail to load", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("network down"));

    render(
      <MemoryRouter>
        <UnifiedAlertCard
          alert={{
            id: 2,
            source: "kindle",
            alert_type: "bsr_spike",
            subject_type: "book",
            subject_title: "Fourth Wing",
            subject_author: "Rebecca Yarros",
            source_ref: { asin: "B000TEST", book_id: 1, category_id: 1 },
            spike_metric: "bsr",
            current_value: 100,
            avg_7d: 150,
            avg_30d: 300,
            improvement: 0.66,
            details: {
              spiking_categories: [
                {
                  category: "Romantic Fantasy",
                  category_id: 1,
                  improvement: "40%",
                  bsr: 100,
                  type: "spike",
                },
              ],
            },
            corroboration: null,
            topic_id: null,
            detected_date: "2026-03-14",
            status: "new",
            corroboration_score: null,
            triage_status: null,
            triage_reasons: null,
            triage_source_scores: null,
          }}
          actions={<></>}
        />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByText(/Other categories/));

    await waitFor(() => {
      expect(screen.getByText("Failed to load other categories.")).toBeTruthy();
    });
  });

  it("renders structured Google News corroboration details", () => {
    render(
      <MemoryRouter>
        <UnifiedAlertCard
          alert={{
            id: 21,
            source: "kindle",
            alert_type: "bsr_spike",
            subject_type: "book",
            subject_title: "Fourth Wing",
            subject_author: "Rebecca Yarros",
            source_ref: { asin: "B000TEST", book_id: 1, category_id: 1 },
            spike_metric: "bsr",
            current_value: 100,
            avg_7d: 150,
            avg_30d: 300,
            improvement: 0.66,
            details: {},
            corroboration: {
              serpapi_news: {
                matched_results: 2,
                unique_sources: 2,
                items: [
                  {
                    title: "Fourth Wing keeps climbing",
                    source: "Book Riot",
                    date: "2026-03-29",
                    snippet: "Momentum is still building for the novel.",
                  },
                ],
              },
            },
            topic_id: null,
            detected_date: "2026-03-14",
            status: "new",
            corroboration_score: null,
            triage_status: null,
            triage_reasons: null,
            triage_source_scores: null,
          }}
          actions={<></>}
        />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByText(/Corroboration/));

    expect(screen.getByText("Google News")).toBeTruthy();
    expect(screen.getByText("Matched articles:")).toBeTruthy();
    expect(screen.getByText("Book Riot")).toBeTruthy();
  });

  it("renders structured Google Search corroboration details", () => {
    render(
      <MemoryRouter>
        <UnifiedAlertCard
          alert={{
            id: 22,
            source: "kindle",
            alert_type: "bsr_spike",
            subject_type: "book",
            subject_title: "Fourth Wing",
            subject_author: "Rebecca Yarros",
            source_ref: { asin: "B000TEST", book_id: 1, category_id: 1 },
            spike_metric: "bsr",
            current_value: 100,
            avg_7d: 150,
            avg_30d: 300,
            improvement: 0.66,
            details: {},
            corroboration: {
              serpapi_organic: {
                matched_results: 3,
                unique_domains: 2,
                best_position: 1,
                items: [
                  {
                    domain: "goodreads.com",
                    title: "Fourth Wing",
                    link: "https://www.goodreads.com/book/show/61431922-fourth-wing",
                    snippet: "Goodreads readers keep recommending the novel.",
                    position: 1,
                  },
                ],
              },
            },
            topic_id: null,
            detected_date: "2026-03-14",
            status: "new",
            corroboration_score: null,
            triage_status: null,
            triage_reasons: null,
            triage_source_scores: null,
          }}
          actions={<></>}
        />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByText(/Corroboration/));

    expect(screen.getByText("Google Search")).toBeTruthy();
    expect(screen.getByText("Matched pages:")).toBeTruthy();
    expect(screen.getByText("Domains:")).toBeTruthy();
    expect(screen.getByText("Best rank:")).toBeTruthy();
    expect(screen.getByText("goodreads.com")).toBeTruthy();
  });
});
