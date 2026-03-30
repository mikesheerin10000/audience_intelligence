import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
import type { UnifiedAlert } from "../lib/types";
import InstagramDiscovery from "./InstagramDiscovery";

vi.mock("../components/PageHeader", () => ({
  default: ({ title }: { title: string }) => (
    <header>
      <h1>{title}</h1>
    </header>
  ),
}));

vi.mock("../components/JobConsole", () => ({
  default: () => null,
}));

vi.mock("../components/ChartBoundary", () => ({
  default: ({ children }: { children: unknown }) => <>{children}</>,
}));

vi.mock("../components/LineChart", () => ({
  default: () => null,
}));

vi.mock("../components/UnifiedAlertCard", () => ({
  default: ({ alert }: { alert: UnifiedAlert }) => (
    <article>
      <h2>{alert.subject_title}</h2>
    </article>
  ),
}));

const emptyJson = (body: unknown = {}) =>
  Promise.resolve(
    new Response(JSON.stringify(body), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }),
  );

function makeUnifiedAlert(id: number): UnifiedAlert {
  return {
    id,
    source: "instagram_group",
    alert_type: "spike",
    subject_type: "group",
    subject_title: `Instagram Alert ${id}`,
    subject_author: null,
    source_ref: { group_id: 7 },
    spike_metric: "media_count",
    current_value: 50,
    avg_7d: 25,
    avg_30d: 20,
    improvement: 1.5,
    details: {},
    corroboration: null,
    topic_id: null,
    detected_date: "2026-03-20",
    status: "new",
    corroboration_score: 79,
    triage_status: "high",
    triage_reasons: ["Instagram spike"],
    triage_source_scores: null,
  };
}

describe("InstagramDiscovery scan deduplication", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  const scanBodies: Array<{ group_id: number | null; force: boolean }> = [];
  const requestedUrls: string[] = [];

  beforeEach(() => {
    invalidateCache();
    sessionStorage.clear();
    scanBodies.length = 0;
    requestedUrls.length = 0;
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);
      requestedUrls.push(url);

      if (url.includes("/api/instagram/heatmap")) {
        return emptyJson({
          items: [
            {
              id: 7,
              name: "Fantasy Romance",
              hashtags: ["romantasy"],
              topic_id: null,
              media_count_7d: 10,
              media_count_30d: 30,
              avg_likes_7d: 5,
              avg_likes_30d: 4,
              post_count_7d: 2,
              post_count_30d: 6,
              creators_7d: 2,
              creators_30d: 5,
              last_scan: "2026-03-16",
              days_with_data: 5,
              media_count_ratio: 1.2,
              avg_likes_ratio: 1.1,
              post_count_ratio: 1.0,
              creators_ratio: 0.9,
            },
          ],
        });
      }
      if (url.includes("/api/instagram/alerts")) return emptyJson({ items: [] });
      if (url.includes("/api/instagram/cross-platform")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts?")) {
        return emptyJson({ items: [makeUnifiedAlert(1)], total: 1 });
      }
      if (url.includes("/api/operations/instagram/scan") && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}")) as { group_id: number | null; force: boolean };
        scanBodies.push(body);
        if (body.force) return emptyJson({ job_id: "job-force" });
        return emptyJson({ skipped: true, reason: "Already scanned today" });
      }
      return emptyJson({});
    });
  });

  afterEach(() => {
    invalidateCache();
    sessionStorage.clear();
    fetchSpy.mockRestore();
  });

  it("shows the skip message and force re-scan flow", async () => {
    render(
      <MemoryRouter>
        <InstagramDiscovery />
      </MemoryRouter>,
    );

    await screen.findByText("Genre engagement heatmap");
    fireEvent.click(screen.getByText("Scan Settings"));

    fireEvent.click(await screen.findByRole("button", { name: "Scan Instagram" }));

    await waitFor(() => {
      expect(
        screen.getByText(/Already scanned today\. Re-scanning will repeat API calls for no new data\./),
      ).toBeTruthy();
    });
    expect(scanBodies).toEqual([{ group_id: null, force: false }]);

    fireEvent.click(screen.getByRole("button", { name: "Force Re-scan" }));

    await waitFor(() => {
      expect(scanBodies).toEqual([
        { group_id: null, force: false },
        { group_id: null, force: true },
      ]);
    });
  });

  it("loads high-confidence alerts when triage_status is present in the URL", async () => {
    render(
      <MemoryRouter initialEntries={["/instagram?triage_status=high"]}>
        <InstagramDiscovery />
      </MemoryRouter>,
    );

    await waitFor(() => {
      const alertUrl = requestedUrls.find((url) => url.includes("/api/alerts?"));
      expect(alertUrl).toBeTruthy();
      expect(alertUrl).toContain("source=instagram");
      expect(alertUrl).toContain("triage_status=high");
      expect(screen.getByText("Instagram Alert 1")).toBeTruthy();
    });
  });
});
