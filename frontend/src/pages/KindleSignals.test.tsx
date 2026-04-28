import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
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
  default: ({
    alert,
    actions,
    headerControl,
    hiddenCorroborationSources,
  }: {
    alert: UnifiedAlert;
    actions?: unknown;
    headerControl?: unknown;
    hiddenCorroborationSources?: string[];
  }) => (
    <article>
      <h2>{alert.subject_title}</h2>
      {alert.category ? <div>{alert.category}</div> : null}
      <div>{headerControl as React.ReactNode}</div>
      <div data-testid={`hidden-sources-${alert.id}`}>
        {(hiddenCorroborationSources ?? []).join(",")}
      </div>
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

function deferredJson() {
  let resolve!: (value: Response) => void;
  const promise = new Promise<Response>((res) => {
    resolve = res;
  });
  return {
    promise,
    resolve: (body: unknown = {}) =>
      resolve(
        new Response(JSON.stringify(body), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
  };
}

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
    corroboration_score: null,
    triage_status: null,
    triage_reasons: null,
    triage_source_scores: null,
  };
}

const ALL_ALERTS = Array.from({ length: 160 }, (_, index) => makeAlert(index + 1));
const BEST_BSR_ALERTS = Array.from({ length: 40 }, (_, index) => ({
  ...makeAlert(index + 201),
  subject_title: `Best BSR Alert ${index + 201}`,
}));
const AGE_180_ALERTS = Array.from({ length: 25 }, (_, index) => ({
  ...makeAlert(index + 401),
  subject_title: `180 Day Alert ${index + 401}`,
}));

describe("KindleSignals pagination and filters", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let alertUrls: string[];

  beforeEach(() => {
    invalidateCache();
    sessionStorage.clear();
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
        const sort = parsed.searchParams.get("sort");
        const maxAgeDays = parsed.searchParams.get("max_age_days");
        const items =
          maxAgeDays === "180"
            ? AGE_180_ALERTS
            : sort === "best_bsr"
              ? BEST_BSR_ALERTS
              : ALL_ALERTS;
        return emptyJson({
          items: items.slice(offset, offset + limit),
          total: items.length,
        });
      }
      return emptyJson({});
    });
  });

  afterEach(() => {
    invalidateCache();
    sessionStorage.clear();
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
    await waitFor(() => {
      expect(screen.getByText("Best BSR Alert 201")).toBeTruthy();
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
    await waitFor(() => {
      expect(screen.getByText("180 Day Alert 401")).toBeTruthy();
    });
  });

  it("renders alert content before secondary startup requests finish", async () => {
    const categories = deferredJson();
    const counts = deferredJson();
    const trackedTopics = deferredJson();

    fetchSpy.mockRestore();
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      if (url.includes("/api/kindle/categories")) return categories.promise;
      if (url.includes("/api/alerts/counts")) return counts.promise;
      if (url.includes("/api/watchlist/topics")) return trackedTopics.promise;
      if (url.includes("/api/alerts?")) {
        return emptyJson({
          items: [makeAlert(1)],
          total: 1,
        });
      }
      return emptyJson({});
    });

    renderPage();

    await waitFor(() => {
      expect(screen.getByText("Alert 1")).toBeTruthy();
    });

    categories.resolve({ items: [] });
    counts.resolve({ new: 1, dismissed: 0, _last_scan_date: "2026-03-13" });
    trackedTopics.resolve({ items: [] });
  });

  it("waits for the initial alert payload before firing secondary startup requests", async () => {
    const alerts = deferredJson();
    const requestedUrls: string[] = [];

    fetchSpy.mockRestore();
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);
      requestedUrls.push(url);

      if (url.includes("/api/alerts?")) return alerts.promise;
      if (url.includes("/api/alerts/counts")) return emptyJson({ new: 1, dismissed: 0 });
      if (url.includes("/api/alerts/triage-summary")) return emptyJson({});
      if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
      if (url.includes("/api/kindle/categories/tracked")) return emptyJson({ items: [] });
      if (url.includes("/api/kindle/categories")) return emptyJson({ items: [] });
      return emptyJson({});
    });

    renderPage();

    await waitFor(() => {
      expect(requestedUrls.some((url) => url.includes("/api/alerts?"))).toBe(true);
    });

    expect(requestedUrls.some((url) => url.includes("/api/alerts/counts"))).toBe(false);
    expect(requestedUrls.some((url) => url.includes("/api/alerts/triage-summary"))).toBe(false);
    expect(requestedUrls.some((url) => url.includes("/api/watchlist/topics"))).toBe(false);
    expect(requestedUrls.some((url) => url.includes("/api/kindle/categories/tracked"))).toBe(false);
    expect(requestedUrls.some((url) => url.includes("/api/kindle/categories"))).toBe(false);

    await act(async () => {
      alerts.resolve({
        items: [makeAlert(1)],
        total: 1,
      });
    });

    await waitFor(() => {
      expect(screen.getByText("Alert 1")).toBeTruthy();
    });
    await waitFor(() => {
      expect(requestedUrls.some((url) => url.includes("/api/alerts/counts"))).toBe(true);
    });
    await waitFor(() => {
      expect(requestedUrls.some((url) => url.includes("/api/watchlist/topics"))).toBe(true);
    });
  });

  it("loads the full categories payload only when category controls are opened", async () => {
    let fullCategoryRequests = 0;
    let trackedCategoryRequests = 0;

    fetchSpy.mockRestore();
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      if (url.includes("/api/kindle/categories/tracked")) {
        trackedCategoryRequests += 1;
        return emptyJson({ items: [{ id: 7, category_name: "Fantasy", amazon_node_id: "123" }] });
      }
      if (url.includes("/api/kindle/categories")) {
        fullCategoryRequests += 1;
        return emptyJson({
          items: [
            {
              id: 7,
              category_name: "Fantasy",
              category_path: "Kindle Store > Literature & Fiction > Fantasy",
              parent_path: "Kindle Store > Literature & Fiction",
              tracked: true,
              amazon_node_id: "123",
            },
            {
              id: 9,
              category_name: "Romance",
              category_path: "Kindle Store > Romance",
              parent_path: "Kindle Store",
              tracked: false,
              amazon_node_id: "456",
            },
          ],
        });
      }
      if (url.includes("/api/alerts/counts")) return emptyJson({ new: 1, dismissed: 0 });
      if (url.includes("/api/alerts/triage-summary")) return emptyJson({});
      if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts?")) {
        return emptyJson({
          items: [makeAlert(1)],
          total: 1,
        });
      }
      return emptyJson({});
    });

    renderPage();

    await waitFor(() => {
      expect(screen.getByText("Alert 1")).toBeTruthy();
    });
    await waitFor(() => {
      expect(trackedCategoryRequests).toBe(1);
    });
    expect(fullCategoryRequests).toBe(0);

    fireEvent.click(screen.getByRole("button", { name: "Scan settings" }));

    await waitFor(() => {
      expect(fullCategoryRequests).toBe(1);
    });
  });

  it("prefetches the dismissed tab after the initial new-tab load", async () => {
    renderPage();

    await waitFor(() => {
      expect(screen.getByText("Alert 1")).toBeTruthy();
    });

    await waitFor(() => {
      expect(
        alertUrls.some(
          (url) =>
            url.includes("/api/alerts?") &&
            url.includes("status=dismissed") &&
            url.includes("source=kindle"),
        ),
      ).toBe(true);
    });
  });

  it("shows a clear loading message when switching to the dismissed tab", async () => {
    const dismissedAlerts = deferredJson();

    fetchSpy.mockRestore();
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
          new: 1,
          dismissed: 1,
          _last_scan_date: "2026-03-13",
        });
      }
      if (url.includes("/api/alerts/triage-summary")) return emptyJson({});
      if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts?") && url.includes("status=dismissed")) {
        return dismissedAlerts.promise;
      }
      if (url.includes("/api/alerts?")) {
        return emptyJson({
          items: [makeAlert(1)],
          total: 1,
        });
      }
      return emptyJson({});
    });

    renderPage();

    await waitFor(() => {
      expect(screen.getByText("Alert 1")).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: /Dismissed/i }));

    await waitFor(() => {
      expect(screen.getByText("Loading dismissed alerts...")).toBeTruthy();
    });

    dismissedAlerts.resolve({
      items: [{ ...makeAlert(2), status: "dismissed", subject_title: "Dismissed Alert 2" }],
      total: 1,
    });

    await waitFor(() => {
      expect(screen.getByText("Dismissed Alert 2")).toBeTruthy();
    });
  });

  it("blocks stale list interactions while a tab switch is still loading", async () => {
    const dismissedAlerts = deferredJson();
    let statusWrites = 0;

    fetchSpy.mockRestore();
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);
      const method =
        init?.method ??
        (input instanceof Request ? input.method : "GET");

      if (url.includes("/api/kindle/categories")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/counts")) {
        return emptyJson({
          new: 1,
          dismissed: 1,
          _last_scan_date: "2026-03-13",
        });
      }
      if (url.includes("/api/alerts/triage-summary")) return emptyJson({});
      if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/1/status") && method === "POST") {
        statusWrites += 1;
        return emptyJson({ ok: true });
      }
      if (url.includes("/api/alerts?") && url.includes("status=dismissed")) {
        return dismissedAlerts.promise;
      }
      if (url.includes("/api/alerts?")) {
        return emptyJson({
          items: [makeAlert(1)],
          total: 1,
        });
      }
      return emptyJson({});
    });

    renderPage();

    await waitFor(() => {
      expect(screen.getByText("Alert 1")).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: /Dismissed/i }));

    await waitFor(() => {
      expect(screen.getByText("Loading dismissed alerts...")).toBeTruthy();
    });

    expect((screen.getByRole("button", { name: "Dismiss" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Dismiss selected" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("checkbox", { name: "Select alert 1" }) as HTMLInputElement).disabled).toBe(true);

    fireEvent.keyDown(window, { key: "d" });
    expect(statusWrites).toBe(0);

    dismissedAlerts.resolve({
      items: [{ ...makeAlert(2), status: "dismissed", subject_title: "Dismissed Alert 2" }],
      total: 1,
    });
  });

  it("re-prefetches dismissed alerts after a refresh invalidates the prior warm cache", async () => {
    let dismissedRequests = 0;

    fetchSpy.mockRestore();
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
          new: 1,
          dismissed: 1,
          _last_scan_date: "2026-03-13",
        });
      }
      if (url.includes("/api/alerts/triage-summary")) return emptyJson({});
      if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts?") && url.includes("status=dismissed")) {
        dismissedRequests += 1;
        return emptyJson({
          items: [{ ...makeAlert(2), status: "dismissed", subject_title: "Dismissed Alert 2" }],
          total: 1,
        });
      }
      if (url.includes("/api/alerts?")) {
        return emptyJson({
          items: [makeAlert(1)],
          total: 1,
        });
      }
      return emptyJson({});
    });

    renderPage();

    await waitFor(() => {
      expect(screen.getByText("Alert 1")).toBeTruthy();
    });
    await waitFor(() => {
      expect(dismissedRequests).toBe(1);
    });

    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));

    await waitFor(() => {
      expect(dismissedRequests).toBe(2);
    });
  });
});

describe("KindleSignals scan deduplication", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  const scanBodies: Array<{ top_n: number; force: boolean }> = [];

  beforeEach(() => {
    invalidateCache();
    sessionStorage.clear();
    Object.defineProperty(window.Element.prototype, "scrollIntoView", {
      configurable: true,
      value: vi.fn(),
    });
    scanBodies.length = 0;
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      if (url.includes("/api/kindle/categories")) {
        return emptyJson({
          items: [
            {
              id: 42,
              amazon_node_id: "12345",
              category_name: "Fantasy",
              tracked: true,
            },
          ],
        });
      }
      if (url.includes("/api/alerts/counts")) {
        return emptyJson({
          new: 0,
          dismissed: 0,
          _last_scan_date: "2026-03-16",
        });
      }
      if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts?")) return emptyJson({ items: [], total: 0 });
      if (url.includes("/api/operations/kindle/scan") && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}")) as { top_n: number; force: boolean };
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
      <MemoryRouter initialEntries={["/kindle"]}>
        <KindleSignals />
      </MemoryRouter>,
    );

    const runButton = await screen.findByRole("button", { name: "Run Kindle scan" });
    await waitFor(() => {
      expect((runButton as HTMLButtonElement).disabled).toBe(false);
    });
    fireEvent.click(runButton);

    await waitFor(() => {
      expect(
        screen.getByText(/Already scanned today\. Re-scanning will consume Keepa API tokens for no new data\./),
      ).toBeTruthy();
    });
    expect(scanBodies).toEqual([{ top_n: 50, force: false }]);

    fireEvent.click(screen.getByRole("button", { name: "Force Re-scan" }));

    await waitFor(() => {
      expect(scanBodies).toEqual([
        { top_n: 50, force: false },
        { top_n: 50, force: true },
      ]);
    });
  });
});

describe("KindleSignals triage URL hydration and scoped API", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let requestedUrls: string[];

  beforeEach(() => {
    invalidateCache();
    sessionStorage.clear();
    Object.defineProperty(window.Element.prototype, "scrollIntoView", {
      configurable: true,
      value: vi.fn(),
    });
    requestedUrls = [];
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);
      requestedUrls.push(url);
      if (url.includes("/api/alerts/triage-summary")) return emptyJson({ high: { count: 2 }, medium: { count: 5 } });
      if (url.includes("/api/kindle/categories")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/counts")) return emptyJson({ new: 10, dismissed: 0 });
      if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts?")) return emptyJson({ items: [], total: 0 });
      return emptyJson({});
    });
  });

  afterEach(() => {
    invalidateCache();
    sessionStorage.clear();
    fetchSpy.mockRestore();
  });

  it("hydrates triage_status filter from URL params", async () => {
    render(
      <MemoryRouter initialEntries={["/kindle?triage_status=high"]}>
        <KindleSignals />
      </MemoryRouter>,
    );

    await waitFor(() => {
      const alertUrl = requestedUrls.find((u) => u.includes("/api/alerts?"));
      expect(alertUrl).toBeTruthy();
      expect(alertUrl).toContain("triage_status=high");
    });
  });

  it("scopes triage-summary request to source=kindle and current tab status", async () => {
    render(
      <MemoryRouter initialEntries={["/kindle"]}>
        <KindleSignals />
      </MemoryRouter>,
    );

    await waitFor(() => {
      const summaryUrl = requestedUrls.find((u) => u.includes("/api/alerts/triage-summary"));
      expect(summaryUrl).toBeTruthy();
      expect(summaryUrl).toContain("source=kindle");
      expect(summaryUrl).toContain("status=new");
    });
  });
});

describe("KindleSignals category filtering", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let requestedUrls: string[];

  beforeEach(() => {
    invalidateCache();
    sessionStorage.clear();
    Object.defineProperty(window.Element.prototype, "scrollIntoView", {
      configurable: true,
      value: vi.fn(),
    });
    requestedUrls = [];
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);
      requestedUrls.push(url);
      if (url.includes("/api/kindle/categories")) {
        return emptyJson({
          items: [
            {
              id: 827,
              amazon_node_id: "827",
              category_name: "LGBTQ+",
              tracked: true,
            },
            {
              id: 839,
              amazon_node_id: "839",
              category_name: "LGBTQ+",
              tracked: false,
            },
            {
              id: 840,
              amazon_node_id: "840",
              category_name: "Thriller",
              tracked: false,
            },
            {
              id: 841,
              amazon_node_id: "841",
              category_name: "Thrillers",
              tracked: false,
            },
            {
              id: 842,
              amazon_node_id: "842",
              category_name: "Psychological Thriller",
              tracked: false,
            },
          ],
        });
      }
      if (url.includes("/api/alerts/triage-summary")) return emptyJson({});
      if (url.includes("/api/alerts/counts")) return emptyJson({ new: 0, dismissed: 0 });
      if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts?")) {
        return emptyJson({
          items: [
            {
              ...makeAlert(1),
              category: "Thrillers",
            },
          ],
          total: 1,
        });
      }
      return emptyJson({});
    });
  });

  afterEach(() => {
    invalidateCache();
    sessionStorage.clear();
    fetchSpy.mockRestore();
  });

  it("suggests category matches, applies multiple selected categories, and removes chips", async () => {
    render(
      <MemoryRouter initialEntries={["/kindle"]}>
        <KindleSignals />
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByRole("button", { name: "Filters" }));

    const categoryInput = await screen.findByRole("combobox", { name: "Category" });
    fireEvent.change(categoryInput, { target: { value: "Thrill" } });

    expect(await screen.findByRole("option", { name: "Thriller" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Thrillers" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Psychological Thriller" })).toBeTruthy();

    fireEvent.click(screen.getByRole("option", { name: "Thriller" }));
    expect((categoryInput as HTMLInputElement).value).toBe("Thrill");
    expect(screen.queryByRole("option", { name: "Thriller" })).toBeNull();
    fireEvent.click(screen.getByRole("option", { name: "Psychological Thriller" }));

    expect(screen.getByText("Thriller")).toBeTruthy();
    expect(screen.getByText("Psychological Thriller")).toBeTruthy();

    expect(
      requestedUrls.some(
        (requestUrl) =>
          requestUrl.includes("/api/alerts?") &&
          requestUrl.includes("category_name=Thriller"),
      ),
    ).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));

    let alertUrl: string | undefined;
    await waitFor(() => {
      alertUrl = requestedUrls.find(
        (requestUrl) =>
          requestUrl.includes("/api/alerts?") &&
          requestUrl.includes("category_name=Thriller") &&
          requestUrl.includes("category_name=Psychological%20Thriller"),
      );
      expect(alertUrl).toBeTruthy();
    });
    const appliedParams = new URL(alertUrl!, "https://example.test").searchParams;
    expect(appliedParams.getAll("category_name")).toEqual([
      "Thriller",
      "Psychological Thriller",
    ]);
    expect(alertUrl).not.toContain("category_id=");

    fireEvent.click(screen.getByRole("button", { name: "Remove Thriller" }));
    fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));

    await waitFor(() => {
      const alertRequests = requestedUrls.filter((requestUrl) => requestUrl.includes("/api/alerts?"));
      const latestAlertUrl = alertRequests[alertRequests.length - 1];
      const nextParams = new URL(latestAlertUrl!, "https://example.test").searchParams;
      expect(nextParams.getAll("category_name")).toEqual(["Psychological Thriller"]);
    });
  });

  it("opens the full category list on focus so users can browse without typing", async () => {
    render(
      <MemoryRouter initialEntries={["/kindle"]}>
        <KindleSignals />
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByRole("button", { name: "Filters" }));
    const categoryInput = await screen.findByRole("combobox", { name: "Category" });

    fireEvent.focus(categoryInput);

    expect(await screen.findByRole("option", { name: "Thriller" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Thrillers" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Psychological Thriller" })).toBeTruthy();

    fireEvent.click(screen.getByRole("option", { name: "Thrillers" }));
    expect(screen.queryByRole("option", { name: "Thrillers" })).toBeNull();
    expect(screen.getByRole("option", { name: "Thriller" })).toBeTruthy();

    fireEvent.blur(categoryInput);
    await waitFor(() => {
      expect(screen.queryByRole("listbox", { name: "Category suggestions" })).toBeNull();
    });
  });

  it("offers a bulk-add button that adds every matching category at once", async () => {
    render(
      <MemoryRouter initialEntries={["/kindle"]}>
        <KindleSignals />
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByRole("button", { name: "Filters" }));
    const categoryInput = await screen.findByRole("combobox", { name: "Category" });

    fireEvent.change(categoryInput, { target: { value: "Thrill" } });
    const bulkButton = await screen.findByRole("button", { name: "Add all 3 matches" });
    fireEvent.click(bulkButton);

    expect((categoryInput as HTMLInputElement).value).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));

    await waitFor(() => {
      const alertRequests = requestedUrls.filter((requestUrl) => requestUrl.includes("/api/alerts?"));
      const latestAlertUrl = alertRequests[alertRequests.length - 1];
      const params = new URL(latestAlertUrl!, "https://example.test").searchParams;
      expect(params.getAll("category_name").sort()).toEqual(
        ["Psychological Thriller", "Thriller", "Thrillers"].sort(),
      );
    });
  });

  it("supports keyboard navigation, no-match copy, and Escape clearing for the category typeahead", async () => {
    render(
      <MemoryRouter initialEntries={["/kindle"]}>
        <KindleSignals />
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByRole("button", { name: "Filters" }));
    const categoryInput = await screen.findByRole("combobox", { name: "Category" });

    fireEvent.change(categoryInput, { target: { value: "zzz-no-match" } });
    expect(await screen.findByText("No matches")).toBeTruthy();

    fireEvent.keyDown(categoryInput, { key: "Escape" });
    expect((categoryInput as HTMLInputElement).value).toBe("");

    fireEvent.change(categoryInput, { target: { value: "Thrill" } });
    const firstOption = await screen.findByRole("option", { name: "Psychological Thriller" });
    expect(firstOption.getAttribute("aria-selected")).toBe("true");

    fireEvent.keyDown(categoryInput, { key: "ArrowDown" });
    const secondOption = screen.getByRole("option", { name: "Thriller" });
    expect(secondOption.getAttribute("aria-selected")).toBe("true");

    fireEvent.keyDown(categoryInput, { key: "Enter" });
    expect(screen.getByText("Thriller")).toBeTruthy();
    expect((categoryInput as HTMLInputElement).value).toBe("Thrill");
  });

  it("shows normalized category labels, supports category sort, and removes the tracked-only filter", async () => {
    render(
      <MemoryRouter initialEntries={["/kindle"]}>
        <KindleSignals />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Alert 1")).toBeTruthy();
    });

    expect(screen.getByText("Thrillers")).toBeTruthy();
    expect(screen.queryByText("Tracked only")).toBeNull();

    fireEvent.change(screen.getByDisplayValue("Newest first"), {
      target: { value: "category" },
    });

    await waitFor(() => {
      const alertUrl = requestedUrls.find(
        (requestUrl) =>
          requestUrl.includes("/api/alerts?") &&
          requestUrl.includes("sort=category"),
      );
      expect(alertUrl).toBeTruthy();
    });
  });
});

describe("KindleSignals bulk actions", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let alertListRequests: number;
  let statusWriteCount: number;

  beforeEach(() => {
    invalidateCache();
    sessionStorage.clear();
    Object.defineProperty(window.Element.prototype, "scrollIntoView", {
      configurable: true,
      value: vi.fn(),
    });
    alertListRequests = 0;
    statusWriteCount = 0;
  });

  afterEach(() => {
    invalidateCache();
    sessionStorage.clear();
    fetchSpy.mockRestore();
  });

  it("ignores stale alert list responses that resolve after a bulk dismiss refresh", async () => {
    const staleRefresh = deferredJson();
    const refreshedList = deferredJson();

    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);
      const method =
        init?.method ??
        (input instanceof Request ? input.method : "GET");

      if (url.includes("/api/kindle/categories")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/counts")) {
        return emptyJson({
          new: 1,
          dismissed: 0,
          _last_scan_date: "2026-03-16",
        });
      }
      if (url.includes("/api/alerts/triage-summary")) return emptyJson({});
      if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/1/status") && method === "POST") {
        statusWriteCount += 1;
        return emptyJson({ ok: true });
      }
      if (url.includes("/api/alerts?")) {
        const parsed = new URL(url, "http://localhost");
        if (parsed.searchParams.get("status") === "new") {
          alertListRequests += 1;
        }
        if (alertListRequests === 1) {
          return emptyJson({
            items: [makeAlert(1)],
            total: 1,
          });
        }
        if (alertListRequests === 2) return staleRefresh.promise;
        if (alertListRequests === 3) return refreshedList.promise;
        return emptyJson({ items: [], total: 0 });
      }
      return emptyJson({});
    });

    render(
      <MemoryRouter initialEntries={["/kindle"]}>
        <KindleSignals />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Alert 1")).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("checkbox", { name: "Select alert 1" }));
    fireEvent.click(screen.getByRole("button", { name: "Dismiss selected" }));

    await waitFor(() => {
      expect(alertListRequests).toBe(2);
    });
    expect(screen.getByText("Refreshing...")).toBeTruthy();
    expect(screen.getByText("Alert 1")).toBeTruthy();

    await waitFor(() => {
      expect(statusWriteCount).toBe(1);
    });

    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));

    await waitFor(() => {
      expect(alertListRequests).toBe(3);
    });

    refreshedList.resolve({ items: [], total: 0 });

    await waitFor(() => {
      expect(screen.queryByText("Alert 1")).toBeNull();
    });

    staleRefresh.resolve({
      items: [makeAlert(1)],
      total: 1,
    });

    await waitFor(() => {
      expect(screen.queryByText("Alert 1")).toBeNull();
    });
  });
});

describe("KindleSignals corroboration refresh", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let alertListRequests = 0;
  let requests: Array<{ url: string; method: string }> = [];

  beforeEach(() => {
    invalidateCache();
    sessionStorage.clear();
    Object.defineProperty(window.Element.prototype, "scrollIntoView", {
      configurable: true,
      value: vi.fn(),
    });
    alertListRequests = 0;
    requests = [];
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);
      const method =
        init?.method ??
        (input instanceof Request ? input.method : "GET");
      requests.push({ url, method });

      if (url.includes("/api/kindle/categories")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/counts")) {
        return emptyJson({
          new: 1,
          dismissed: 0,
          _last_scan_date: "2026-03-16",
        });
      }
      if (url.includes("/api/alerts/triage-summary")) return emptyJson({});
      if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/1/refresh-corroboration") && method === "POST") {
        return emptyJson({
          ...makeAlert(1),
          corroboration: { instagram: { status: "ready" } },
          triage_status: "high",
        });
      }
      if (url.includes("/api/alerts?")) {
        alertListRequests += 1;
        return emptyJson({
          items: [makeAlert(1)],
          total: 1,
        });
      }
      return emptyJson({});
    });
  });

  afterEach(() => {
    invalidateCache();
    sessionStorage.clear();
    fetchSpy.mockRestore();
  });

  it("renders a refresh corroboration action on Kindle new alerts and hides instagram corroboration details", async () => {
    render(
      <MemoryRouter initialEntries={["/kindle"]}>
        <KindleSignals />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Alert 1")).toBeTruthy();
    });

    expect(screen.getByRole("button", { name: "Refresh corroboration" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Refresh Instagram" })).toBeNull();
    expect(screen.getByTestId("hidden-sources-1").textContent).toBe("instagram");
  });

  it("posts a single-alert corroboration refresh and reloads the alert list without hitting instagram", async () => {
    const refreshResponse = deferredJson();
    fetchSpy.mockRestore();
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);
      const method =
        init?.method ??
        (input instanceof Request ? input.method : "GET");
      requests.push({ url, method });

      if (url.includes("/api/kindle/categories")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/counts")) {
        return emptyJson({
          new: 1,
          dismissed: 0,
          _last_scan_date: "2026-03-16",
        });
      }
      if (url.includes("/api/alerts/triage-summary")) return emptyJson({});
      if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/1/refresh-corroboration") && method === "POST") {
        return refreshResponse.promise;
      }
      if (url.includes("/api/alerts/1/refresh-instagram") && method === "POST") {
        throw new Error("Instagram refresh should not run for default corroboration refresh");
      }
      if (url.includes("/api/alerts?")) {
        const parsed = new URL(url, "http://localhost");
        if (parsed.searchParams.get("status") === "new") {
          alertListRequests += 1;
        }
        return emptyJson({
          items: [makeAlert(1)],
          total: 1,
        });
      }
      return emptyJson({});
    });

    render(
      <MemoryRouter initialEntries={["/kindle"]}>
        <KindleSignals />
      </MemoryRouter>,
    );

    const button = await screen.findByRole("button", { name: "Refresh corroboration" });
    fireEvent.click(button);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Refreshing..." })).toBeTruthy();
    });

    refreshResponse.resolve({
      ...makeAlert(1),
      corroboration: { instagram: { status: "ready" } },
      triage_status: "high",
    });

    await waitFor(() => {
      expect(
        requests.some(
          (request) =>
            request.url.includes("/api/alerts/1/refresh-corroboration") &&
            request.method === "POST",
        ),
      ).toBe(true);
    });
    await waitFor(() => {
      expect(
        requests.filter(
          (request) =>
            request.method === "GET" && request.url.includes("/api/alerts?"),
        ).length,
      ).toBeGreaterThan(1);
    });
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Refresh corroboration" })).toBeTruthy();
    });
  });

});
