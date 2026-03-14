import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { UnifiedAlert } from "../lib/types";
import KindleSignals from "./KindleSignals";

vi.mock("../components/PageHeader", () => ({
  default: ({ title, actions }: { title: string; actions?: unknown }) => (
    <header>
      <h1>{title}</h1>
      <div>{actions as React.ReactNode}</div>
    </header>
  ),
}));

vi.mock("../components/UnifiedAlertCard", () => ({
  default: ({ alert, actions }: { alert: UnifiedAlert; actions?: unknown }) => (
    <article>
      <h2>{alert.subject_title}</h2>
      <div>{actions as React.ReactNode}</div>
    </article>
  ),
}));

vi.mock("../components/BookSearchBar", () => ({
  default: () => null,
}));

vi.mock("../components/JobConsole", () => ({
  default: () => null,
}));

vi.mock("../components/Skeleton", () => ({
  SkeletonCard: () => null,
  SkeletonText: () => null,
}));

const emptyJson = (body: unknown = {}) =>
  Promise.resolve(
    new Response(JSON.stringify(body), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }),
  );

function makeAlert(id: number): UnifiedAlert {
  return {
    id,
    source: "kindle",
    alert_type: "bsr_spike",
    subject_type: "book",
    subject_title: `Alert ${id}`,
    subject_author: `Author ${id}`,
    source_ref: { asin: `ASIN-${id}` },
    spike_metric: "bsr",
    current_value: 100 + id,
    avg_7d: 200 + id,
    avg_30d: 300 + id,
    improvement: 0.5,
    details: {},
    corroboration: null,
    topic_id: null,
    detected_date: "2026-03-14",
    status: "new",
  };
}

const ALL_ALERTS = Array.from({ length: 160 }, (_, index) => makeAlert(index + 1));

describe("KindleSignals pagination and filters", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let alertUrls: string[];

  beforeEach(() => {
    Object.defineProperty(window.Element.prototype, "scrollIntoView", {
      configurable: true,
      value: vi.fn(),
    });
    alertUrls = [];
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      if (url.includes("/api/kindle/categories")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/counts")) {
        return emptyJson({
          new: ALL_ALERTS.length,
          investigating: 0,
          dismissed: 0,
          _last_scan_date: "2026-03-13",
        });
      }
      if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts?")) {
        alertUrls.push(url);
        const parsed = new URL(url, "http://localhost");
        const offset = Number(parsed.searchParams.get("offset") ?? "0");
        const limit = Number(parsed.searchParams.get("limit") ?? "20");
        return emptyJson({
          items: ALL_ALERTS.slice(offset, offset + limit),
          total: ALL_ALERTS.length,
        });
      }
      return emptyJson({});
    });
  });

  afterEach(() => {
    fetchSpy.mockRestore();
  });

  function renderPage(path = "/kindle") {
    render(
      <MemoryRouter initialEntries={[path]}>
        <KindleSignals />
      </MemoryRouter>,
    );
  }

  it("renders accessible pagination controls and requests page 3 via go-to-page", async () => {
    renderPage();

    await waitFor(() => {
      expect(screen.getByText("Alert 1")).toBeTruthy();
    });

    expect(screen.getByRole("navigation", { name: "Pagination" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "First page" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Last page" })).toBeTruthy();
    expect(screen.getByRole("spinbutton", { name: "Go to page" })).toBeTruthy();
    expect(screen.getByText("…")).toBeTruthy();

    const currentPageButton = screen.getByRole("button", { name: "Page 1" });
    expect(currentPageButton.getAttribute("aria-current")).toBe("page");

    const goToPage = screen.getByRole("spinbutton", { name: "Go to page" });
    fireEvent.change(goToPage, { target: { value: "3" } });
    fireEvent.submit(goToPage.closest("form") as HTMLFormElement);

    await waitFor(() => {
      expect(alertUrls.some((url) => url.includes("offset=40"))).toBe(true);
    });
    await waitFor(() => {
      expect(screen.getByText("Alert 41")).toBeTruthy();
    });
    expect(screen.getByRole("button", { name: "Page 3" }).getAttribute("aria-current")).toBe("page");
  });

  it("requests alerts with the new sort and age values", async () => {
    renderPage();

    await waitFor(() => {
      expect(screen.getByText("Alert 1")).toBeTruthy();
    });

    fireEvent.change(screen.getByDisplayValue("Newest first"), {
      target: { value: "best_bsr" },
    });

    await waitFor(() => {
      expect(alertUrls.some((url) => url.includes("sort=best_bsr"))).toBe(true);
    });

    fireEvent.change(screen.getByDisplayValue("Last 30 days"), {
      target: { value: "180" },
    });

    await waitFor(() => {
      expect(
        alertUrls.some(
          (url) =>
            url.includes("sort=best_bsr") && url.includes("max_age_days=180"),
        ),
      ).toBe(true);
    });
  });
});
