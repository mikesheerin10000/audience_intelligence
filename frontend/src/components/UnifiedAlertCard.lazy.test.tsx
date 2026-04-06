import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const emptyJson = (body: unknown = {}) =>
  Promise.resolve(
    new Response(JSON.stringify(body), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }),
  );

afterEach(() => {
  vi.resetModules();
  vi.restoreAllMocks();
});

describe("UnifiedAlertCard chart loading", () => {
  it("does not import the chart module until a detail view needs it", async () => {
    const lineChartFactory = vi.fn(() => ({
      default: () => <div>Lazy chart module</div>,
    }));
    vi.doMock("./LineChart", lineChartFactory);
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      if (url.includes("/api/kindle/bsr-timeline")) {
        return emptyJson({
          items: [
            { snapshot_date: "2026-03-01", bsr: 120, price: 4.99, rank_position: 12 },
            { snapshot_date: "2026-03-02", bsr: 90, price: 4.99, rank_position: 9 },
          ],
        });
      }
      return emptyJson({});
    });

    const { default: UnifiedAlertCard } = await import("./UnifiedAlertCard");

    expect(lineChartFactory).not.toHaveBeenCalled();

    render(
      <MemoryRouter>
        <UnifiedAlertCard
          alert={{
            id: 77,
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

    expect(lineChartFactory).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "BSR chart" }));

    await waitFor(() => {
      expect(lineChartFactory).toHaveBeenCalled();
    });
    await waitFor(() => {
      expect(screen.getByText("Lazy chart module")).toBeTruthy();
    });
  });
});
