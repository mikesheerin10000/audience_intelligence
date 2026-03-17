import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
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

const emptyJson = (body: unknown = {}) =>
  Promise.resolve(
    new Response(JSON.stringify(body), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }),
  );

describe("InstagramDiscovery scan deduplication", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  const scanBodies: Array<{ group_id: number | null; force: boolean }> = [];

  beforeEach(() => {
    invalidateCache();
    scanBodies.length = 0;
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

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
});
