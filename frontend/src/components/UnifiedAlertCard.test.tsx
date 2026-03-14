import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import UnifiedAlertCard from "./UnifiedAlertCard";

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
});
