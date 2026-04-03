import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
import type { JobStatus, UnifiedAlert } from "../lib/types";
import TikTokDiscovery from "./TikTokDiscovery";

let latestJobConsoleProps:
  | {
      jobId: string | null;
      onDone?: (status: JobStatus) => void;
      onUpdate?: (status: JobStatus) => void;
    }
  | null = null;

vi.mock("../components/PageHeader", () => ({
  default: ({
    title,
    subtitle,
    actions,
  }: {
    title: string;
    subtitle?: string;
    actions?: React.ReactNode;
  }) => (
    <header>
      <h1>{title}</h1>
      {subtitle ? <p>{subtitle}</p> : null}
      {actions}
    </header>
  ),
}));

vi.mock("../components/JobConsole", () => ({
  default: (props: {
    jobId: string | null;
    onDone?: (status: JobStatus) => void;
    onUpdate?: (status: JobStatus) => void;
  }) => {
    latestJobConsoleProps = props;
    return null;
  },
}));

vi.mock("../components/ChartBoundary", () => ({
  default: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock("../components/LineChart", () => ({
  default: () => null,
}));

vi.mock("../components/TikTokCreators", () => ({
  default: () => null,
}));

vi.mock("../components/UnifiedAlertCard", () => ({
  default: ({ alert }: { alert: UnifiedAlert }) => (
    <article>
      <h2>{alert.subject_title}</h2>
    </article>
  ),
}));

const jsonResponse = (body: unknown, status = 200) =>
  Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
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
    resolve: (body: unknown, status = 200) =>
      resolve(
        new Response(JSON.stringify(body), {
          status,
          headers: { "Content-Type": "application/json" },
        }),
      ),
  };
}

function makeUnifiedAlert(id: number, source: UnifiedAlert["source"] = "tiktok_group"): UnifiedAlert {
  return {
    id,
    source,
    alert_type: "spike",
    subject_type: "book",
    subject_title: `TikTok Alert ${id}`,
    subject_author: "Author",
    source_ref: { group_id: 11 },
    spike_metric: "posts",
    current_value: 120,
    avg_7d: 60,
    avg_30d: 40,
    improvement: 2,
    details: {},
    corroboration: null,
    topic_id: null,
    detected_date: "2026-03-20",
    status: "new",
    corroboration_score: 82,
    triage_status: "high",
    triage_reasons: ["TikTok spike"],
    triage_source_scores: null,
  };
}

function TopicRouteProbe() {
  const location = useLocation();
  return <div data-testid="topic-route">{`${location.pathname}${location.search}`}</div>;
}

describe("TikTokDiscovery", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let scrollIntoViewSpy: ReturnType<typeof vi.fn>;
  let trackResponse: { topic_id: number; job_id: string | null };
  const requestedUrls: string[] = [];
  const trackBodies: Array<Record<string, unknown>> = [];

  beforeEach(() => {
    invalidateCache();
    sessionStorage.clear();
    requestedUrls.length = 0;
    trackBodies.length = 0;
    trackResponse = { topic_id: 91, job_id: null };
    latestJobConsoleProps = null;
    scrollIntoViewSpy = vi.fn();
    Object.defineProperty(Element.prototype, "scrollIntoView", {
      configurable: true,
      value: scrollIntoViewSpy,
    });
    fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation((input, init) => {
        const url =
          typeof input === "string"
            ? input
            : input instanceof Request
              ? input.url
              : String(input);

        requestedUrls.push(url);

        if (url.includes("/api/tiktok/groups/stats")) {
          return jsonResponse({
            items: [
              { id: 11, name: "Romantasy", tracked: true, days_with_data: 18 },
              {
                id: 12,
                name: "BookTok General",
                tracked: true,
                days_with_data: 10,
              },
            ],
          });
        }

        if (url.includes("/api/tiktok/groups")) {
          return jsonResponse({
            items: [
              {
                id: 11,
                name: "Romantasy",
                hashtags: ["romantasy"],
                tracked: true,
                days_with_data: 18,
                topic_id: null,
              },
              {
                id: 12,
                name: "BookTok General",
                hashtags: ["booktok"],
                tracked: true,
                days_with_data: 10,
                topic_id: null,
              },
            ],
          });
        }

        if (url.includes("/api/tiktok/books/trending")) {
          return jsonResponse({
            items: [
              {
                book_title: "Skybound",
                book_author: "N. Ray",
                post_count: 8,
                total_views: 350,
                first_seen: "2026-02-01",
                last_seen: "2026-03-15",
                group_count: 2,
                group_names: ["Romantasy", "BookTok General"],
                group_ids: [11, 12],
                topic_id: null,
                first_group_id: 11,
                velocity: 18,
                alert_status: null,
                watchlist_active: false,
              },
            ],
          });
        }

        if (url.includes("/api/tiktok/books/spiking")) {
          return jsonResponse({
            items: [
              {
                book_title: "Skybound",
                book_author: "N. Ray",
                spike_metric: "post_count",
                current_value: 5,
                avg_7d: 5,
                avg_30d: 2.33,
                improvement: 1.1429,
                velocity_ratio: 2.14,
                group_names: ["Romantasy", "BookTok General"],
                group_ids: [11, 12],
                detected_date: "2026-03-17",
                alert_status: null,
                topic_id: null,
                watchlist_active: false,
              },
            ],
          });
        }

        if (url.includes("/api/alerts?")) {
          return jsonResponse({
            items: [makeUnifiedAlert(1)],
            total: 1,
          });
        }

        if (url.includes("/api/tiktok/books/detail?")) {
          const parsed = new URL(url, "http://localhost");
          const requestedTitle =
            parsed.searchParams.get("book_title") ?? "Skybound";
          const requestedGroupIds = parsed.searchParams
            .getAll("group_id")
            .map((value) => Number(value))
            .filter((value) => Number.isFinite(value));
          return jsonResponse({
            mention: {
              book_title: requestedTitle,
              book_author: "N. Ray",
              post_count: 8,
              total_views: 350,
              first_seen: "2026-02-01",
              last_seen: "2026-03-15",
              topic_id: null,
            },
            posts: [
              {
                tiktok_id: "b2",
                author_id: "reader2",
                author_name: "reader2",
                description: "Skybound blew up",
                play_count: 200,
                digg_count: 20,
                share_count: 4,
                comment_count: 3,
                post_date: "2026-02-28",
                snapshot_date: "2026-03-15",
                group_id: requestedGroupIds[0] ?? 12,
                book_title: requestedTitle,
                book_author: "N. Ray",
                observation_count: 2,
                oldest_observation_date: "2026-03-10",
                newest_observation_date: "2026-03-15",
                max_play_count: 200,
                observations: [
                  {
                    tiktok_id: "b2",
                    author_id: "reader2",
                    author_name: "reader2",
                    description: "Skybound blew up",
                    play_count: 200,
                    digg_count: 20,
                    share_count: 4,
                    comment_count: 3,
                    post_date: "2026-02-28",
                    snapshot_date: "2026-03-15",
                    hashtag: "booktok",
                    group_id: requestedGroupIds[0] ?? 12,
                    book_title: requestedTitle,
                    book_author: "N. Ray",
                  },
                  {
                    tiktok_id: "b2",
                    author_id: "reader2",
                    author_name: "reader2",
                    description: "Skybound blew up",
                    play_count: 180,
                    digg_count: 18,
                    share_count: 4,
                    comment_count: 3,
                    post_date: "2026-02-28",
                    snapshot_date: "2026-03-10",
                    hashtag: "romantasy",
                    group_id: requestedGroupIds[1] ?? requestedGroupIds[0] ?? 11,
                    book_title: requestedTitle,
                    book_author: "N. Ray",
                  },
                ],
              },
            ],
            kindle_signals: [],
            kindle_matches: [],
            corroboration: {
              serpapi_news: { matched_results: 2, unique_sources: 2 },
            },
            corroboration_state: "pending",
            corroboration_updated_at: "2026-03-28T12:00:00Z",
            corroboration_source_statuses: {
              google_trends: { status: "pending" },
              serpapi_news: { status: "matched" },
              wikipedia: { status: "empty" },
              kindle: { status: "empty" },
              instagram: { status: "empty" },
            },
            adaptation_buzz_score: null,
            adaptation_sample_comments: [],
          });
        }

        if (url.includes("/api/tiktok/books/track")) {
          if (init?.body) {
            trackBodies.push(
              JSON.parse(String(init.body)) as Record<string, unknown>,
            );
          }
          return jsonResponse(trackResponse);
        }

        return jsonResponse({ items: [] });
      });
  });

  afterEach(() => {
    invalidateCache();
    sessionStorage.clear();
    fetchSpy.mockRestore();
  });

  it("shows a loading shell before the first TikTok data load finishes", async () => {
    const pendingResolvers: Array<(value: Response) => void> = [];

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      if (
        url.includes("/api/tiktok/groups") ||
        url.includes("/api/tiktok/groups/stats") ||
        url.includes("/api/tiktok/books/trending") ||
        url.includes("/api/tiktok/books/spiking")
      ) {
        return new Promise<Response>((resolve) => {
          pendingResolvers.push(resolve);
        });
      }

      return jsonResponse({ items: [] });
    });

    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    expect(screen.getByText("Loading TikTok discovery...")).toBeTruthy();
    expect(
      screen.queryByText(
        "Start by creating a hashtag group below, then scan to detect spikes.",
      ),
    ).toBeNull();
    expect(
      screen.queryByText(
        "No spikes detected yet. This requires 2-3 weeks of daily scans to build a 30-day baseline.",
      ),
    ).toBeNull();

    pendingResolvers.forEach((resolve) => {
      resolve(
        new Response(JSON.stringify({ items: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    });

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Quick-add groups" }),
      ).toBeTruthy();
    });
  });

  it("loads high-confidence alerts when triage_status is present in the URL", async () => {
    render(
      <MemoryRouter initialEntries={["/tiktok?triage_status=high"]}>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    await waitFor(() => {
      const alertUrl = requestedUrls.find((url) => url.includes("/api/alerts?"));
      expect(alertUrl).toBeTruthy();
      expect(alertUrl).toContain("source=tiktok");
      expect(alertUrl).toContain("triage_status=high");
      expect(screen.getByText("TikTok Alert 1")).toBeTruthy();
    });
  });

  it("unblocks group management before discovery endpoints finish loading", async () => {
    const discoveryResolvers: Array<(value: Response) => void> = [];

    fetchSpy.mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      requestedUrls.push(url);

      if (url.includes("/api/tiktok/groups/stats")) {
        return jsonResponse({
          items: [
            { id: 11, name: "Romantasy", tracked: true, days_with_data: 18 },
            {
              id: 12,
              name: "BookTok General",
              tracked: true,
              days_with_data: 10,
            },
          ],
        });
      }

      if (url.includes("/api/tiktok/groups")) {
        return jsonResponse({
          items: [
            {
              id: 11,
              name: "Romantasy",
              hashtags: ["romantasy"],
              tracked: true,
              days_with_data: 18,
              topic_id: null,
            },
            {
              id: 12,
              name: "BookTok General",
              hashtags: ["booktok"],
              tracked: true,
              days_with_data: 10,
              topic_id: null,
            },
          ],
        });
      }

      if (
        url.includes("/api/tiktok/books/trending") ||
        url.includes("/api/tiktok/books/spiking")
      ) {
        return new Promise<Response>((resolve) => {
          discoveryResolvers.push(resolve);
        });
      }

      if (url.includes("/api/tiktok/books/track")) {
        if (init?.body) {
          trackBodies.push(
            JSON.parse(String(init.body)) as Record<string, unknown>,
          );
        }
        return jsonResponse({ topic_id: 91, job_id: null });
      }

      return jsonResponse({ items: [] });
    });

    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: "Manage Your Hashtag Groups" }),
      ).toBeTruthy();
      expect(
        screen.getByRole("button", { name: "Quick-add groups" }),
      ).toBeTruthy();
      expect(screen.getByPlaceholderText("Group name")).toBeTruthy();
    });

    expect(
      screen.queryByText(
        "No spikes detected yet. This requires 2-3 weeks of daily scans to build a 30-day baseline.",
      ),
    ).toBeNull();

    discoveryResolvers.forEach((resolve) => {
      resolve(
        new Response(JSON.stringify({ items: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    });

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Scan TikTok" })).toBeTruthy();
    });
  });

  it("keeps discovery first while preserving group-management controls", async () => {
    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    expect(
      await screen.findByRole("heading", { name: "Spiking Books" }),
    ).toBeTruthy();
    expect(
      screen.getByRole("heading", { name: "Trending Books (All Groups)" }),
    ).toBeTruthy();
    expect(
      screen.getByRole("heading", { name: "Manage Your Hashtag Groups" }),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "Quick-add groups" }),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: "Scan TikTok" })).toBeTruthy();
  });

  it("shows immediate feedback when a TikTok scan starts", async () => {
    fetchSpy.mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      requestedUrls.push(url);

      if (url.includes("/api/operations/tiktok/scan")) {
        return jsonResponse({ job_id: "job-scan-1" });
      }

      if (url.includes("/api/tiktok/groups/stats")) {
        return jsonResponse({
          items: [{ id: 11, name: "Romantasy", tracked: true, days_with_data: 18 }],
        });
      }

      if (url.includes("/api/tiktok/groups")) {
        return jsonResponse({
          items: [
            {
              id: 11,
              name: "Romantasy",
              hashtags: ["romantasy"],
              tracked: true,
              days_with_data: 18,
              topic_id: null,
            },
          ],
        });
      }

      return jsonResponse({ items: [] });
    });

    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    const scanButton = await screen.findByRole("button", { name: "Scan TikTok" });
    fireEvent.click(scanButton);

    expect(
      await screen.findByRole("button", { name: "Starting scan..." }),
    ).toBeTruthy();
    expect(
      screen.getByText("TikTok scan started. Waiting for job output..."),
    ).toBeTruthy();
  });

  it("shows immediate feedback when a group warmup starts", async () => {
    fetchSpy.mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      requestedUrls.push(url);

      if (url.includes("/api/operations/tiktok/warmup")) {
        return jsonResponse({ job_id: "job-warmup-11" });
      }

      if (url.includes("/api/tiktok/groups/stats")) {
        return jsonResponse({
          items: [{ id: 11, name: "Romantasy", tracked: true, days_with_data: 10 }],
        });
      }

      if (url.includes("/api/tiktok/groups")) {
        return jsonResponse({
          items: [
            {
              id: 11,
              name: "Romantasy",
              hashtags: ["romantasy"],
              tracked: true,
              days_with_data: 10,
              topic_id: null,
            },
          ],
        });
      }

      return jsonResponse({ items: [] });
    });

    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    const warmupButton = await screen.findByRole("button", { name: "Warm up" });
    fireEvent.click(warmupButton);

    expect(
      await screen.findByRole("button", { name: "Warmup starting..." }),
    ).toBeTruthy();
    expect(
      screen.getByText("Warmup started for Romantasy. Waiting for job output..."),
    ).toBeTruthy();
  });

  it("clears warmup operation feedback when the job completes", async () => {
    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      requestedUrls.push(url);

      if (url.includes("/api/operations/tiktok/warmup")) {
        return jsonResponse({ job_id: "job-warmup-11" });
      }

      if (url.includes("/api/tiktok/groups/stats")) {
        return jsonResponse({
          items: [{ id: 11, name: "Romantasy", tracked: true, days_with_data: 10 }],
        });
      }

      if (url.includes("/api/tiktok/groups")) {
        return jsonResponse({
          items: [
            {
              id: 11,
              name: "Romantasy",
              hashtags: ["romantasy"],
              tracked: true,
              days_with_data: 10,
              topic_id: null,
            },
          ],
        });
      }

      return jsonResponse({ items: [] });
    });

    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByRole("button", { name: "Warm up" }));

    expect(
      await screen.findByText("Warmup started for Romantasy. Waiting for job output..."),
    ).toBeTruthy();

    await act(async () => {
      latestJobConsoleProps?.onDone?.({
        id: "job-warmup-11",
        label: "TikTok Warmup group 11",
        status: "complete",
        returncode: 0,
        started_at: 1,
        ended_at: 2,
        lines: ["Finished"],
        line_count: 1,
        command_index: 1,
        command_total: 1,
        stage: "Complete",
        progress_current: null,
        progress_total: null,
        progress_message: null,
        eta_seconds: null,
      });
    });

    await waitFor(() => {
      expect(screen.queryByText("Finished")).toBeNull();
      expect(screen.queryByText("Complete")).toBeNull();
    });
  });

  it("documents that TikTok books come from caption extraction", async () => {
    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    expect(
      await screen.findByText(
        /book rows come from ai extraction on scanned captions/i,
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        /books mentioned only in the video itself can be missed/i,
      ),
    ).toBeTruthy();
  });

  it("opens an aggregate book drawer from a spiking row", async () => {
    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    const skyboundButtons = await screen.findAllByRole("button", {
      name: "Skybound",
    });
    fireEvent.click(skyboundButtons[0]);

    await waitFor(() => {
      expect(
        requestedUrls.some(
          (url) =>
            url.includes("/api/tiktok/books/detail?") &&
            url.includes("book_title=Skybound") &&
            url.includes("group_id=11") &&
            url.includes("group_id=12"),
        ),
      ).toBe(true);
    });

    expect(
      await screen.findByRole("heading", { name: "Skybound" }),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: "Romantasy" })).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "BookTok General" }),
    ).toBeTruthy();
  });

  it("opens an aggregate book drawer from a trending row", async () => {
    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    const trendingHeading = await screen.findByRole("heading", {
      name: "Trending Books (All Groups)",
    });
    const trendingCard = trendingHeading.closest(".card");
    expect(trendingCard).toBeTruthy();

    fireEvent.click(
      within(trendingCard as HTMLElement).getByRole("button", {
        name: "Skybound",
      }),
    );

    await waitFor(() => {
      expect(
        requestedUrls.some(
          (url) =>
            url.includes("/api/tiktok/books/detail?") &&
            url.includes("book_title=Skybound") &&
            url.includes("group_id=11") &&
            url.includes("group_id=12"),
        ),
      ).toBe(true);
    });

    expect(screen.getByRole("button", { name: "All Groups" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Romantasy" })).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "BookTok General" }),
    ).toBeTruthy();
  });

  it("maps trending group buttons by group id instead of relying on array order", async () => {
    let detailUrls: string[] = [];

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      requestedUrls.push(url);

      if (url.includes("/api/tiktok/groups/stats")) {
        return jsonResponse({
          items: [
            { id: 11, name: "Romantasy", tracked: true, days_with_data: 18 },
            { id: 12, name: "BookTok General", tracked: true, days_with_data: 10 },
          ],
        });
      }

      if (url.includes("/api/tiktok/groups")) {
        return jsonResponse({
          items: [
            {
              id: 11,
              name: "Romantasy",
              hashtags: ["romantasy"],
              tracked: true,
              days_with_data: 18,
              topic_id: null,
            },
            {
              id: 12,
              name: "BookTok General",
              hashtags: ["booktok"],
              tracked: true,
              days_with_data: 10,
              topic_id: null,
            },
          ],
        });
      }

      if (url.includes("/api/tiktok/books/trending")) {
        return jsonResponse({
          items: [
            {
              book_title: "Skybound",
              book_author: "N. Ray",
              post_count: 8,
              total_views: 350,
              first_seen: "2026-02-01",
              last_seen: "2026-03-15",
              group_count: 2,
              group_names: ["Romantasy", "BookTok General"],
              group_ids: [12, 11],
              topic_id: null,
              first_group_id: 11,
              velocity: 18,
              alert_status: null,
              watchlist_active: false,
            },
          ],
        });
      }

      if (url.includes("/api/tiktok/books/spiking")) {
        return jsonResponse({ items: [] });
      }

      if (url.includes("/api/alerts?")) {
        return jsonResponse({ items: [], total: 0 });
      }

      if (url.includes("/api/tiktok/books/detail?")) {
        detailUrls.push(url);
        return jsonResponse({
          mention: {
            book_title: "Skybound",
            book_author: "N. Ray",
            post_count: 8,
            total_views: 350,
            first_seen: "2026-02-01",
            last_seen: "2026-03-15",
            topic_id: null,
          },
          posts: [],
          kindle_signals: [],
          kindle_matches: [],
          corroboration: null,
          corroboration_state: "ready",
          corroboration_updated_at: "2026-03-28T12:00:00Z",
          corroboration_source_statuses: {},
          adaptation_buzz_score: null,
          adaptation_sample_comments: [],
        });
      }

      return jsonResponse({ items: [] });
    });

    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    const trendingHeading = await screen.findByRole("heading", {
      name: "Trending Books (All Groups)",
    });
    const trendingCard = trendingHeading.closest(".card");
    expect(trendingCard).toBeTruthy();

    fireEvent.click(
      within(trendingCard as HTMLElement).getByRole("button", { name: "Skybound" }),
    );

    await waitFor(() => {
      expect(detailUrls.length).toBe(1);
    });
    expect(detailUrls[0]).toContain("group_id=12");
    expect(detailUrls[0]).toContain("group_id=11");

    fireEvent.click(await screen.findByRole("button", { name: "Romantasy" }));

    await waitFor(() => {
      expect(detailUrls.length).toBe(2);
    });
    expect(detailUrls[1]).toContain("group_id=11");
    expect(detailUrls[1]).not.toContain("group_id=12");
  });

  it("shows grouped TikTok videos with expandable snapshot history", async () => {
    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    const skyboundButtons = await screen.findAllByRole("button", {
      name: "Skybound",
    });
    fireEvent.click(skyboundButtons[0]);

    expect(
      await screen.findByText(
        "Matching TikTok rows are grouped by video. Expand a row to see the current observations from each contributing group.",
      ),
    ).toBeTruthy();
    expect(screen.getByText("2 observations")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Show group observations" }));

    expect(await screen.findByText("2026-03-10")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Hide group observations" })).toBeTruthy();
  });

  it("tracks all contributing groups from the aggregate drawer and carries the setup job to the topic page", async () => {
    trackResponse = { topic_id: 91, job_id: "job-track-91" };

    render(
      <MemoryRouter initialEntries={["/tiktok"]}>
        <Routes>
          <Route path="/tiktok" element={<TikTokDiscovery />} />
          <Route path="/topics/:id" element={<TopicRouteProbe />} />
        </Routes>
      </MemoryRouter>,
    );

    const skyboundButtons = await screen.findAllByRole("button", {
      name: "Skybound",
    });
    fireEvent.click(skyboundButtons[0]);

    const trackButton = await screen.findByRole("button", { name: "Track" });
    fireEvent.click(trackButton);

    await waitFor(() => {
      expect(trackBodies).toEqual([
        {
          book_title: "Skybound",
          book_author: "N. Ray",
          group_ids: [11, 12],
          auto_setup: true,
        },
      ]);
    });

    expect((await screen.findByTestId("topic-route")).textContent).toBe(
      "/topics/91?job_id=job-track-91",
    );
  });

  it("shows explicit corroboration source states in the book drawer", async () => {
    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    const skyboundButtons = await screen.findAllByRole("button", {
      name: "Skybound",
    });
    fireEvent.click(skyboundButtons[0]);

    expect(await screen.findByRole("heading", { name: "Corroboration" })).toBeTruthy();
    expect(screen.getByText("Google Trends")).toBeTruthy();
    expect(screen.getByText("Pending")).toBeTruthy();
    expect(screen.getByText("Google News")).toBeTruthy();
    expect(screen.getByText("Matched")).toBeTruthy();
    expect(screen.getByText("2 matched articles across 2 outlets")).toBeTruthy();
    expect(screen.queryByText("Web Intel")).toBeNull();
    expect(screen.queryByText("Reddit")).toBeNull();
    expect(screen.queryByText("3 posts across 2 subreddits")).toBeNull();
  });

  it("polls book detail again while corroboration is pending", async () => {
    let detailRequests = 0;

    fetchSpy.mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      requestedUrls.push(url);

      if (url.includes("/api/tiktok/groups/stats")) {
        return jsonResponse({
          items: [
            { id: 11, name: "Romantasy", tracked: true, days_with_data: 18 },
            { id: 12, name: "BookTok General", tracked: true, days_with_data: 10 },
          ],
        });
      }

      if (url.includes("/api/tiktok/groups")) {
        return jsonResponse({
          items: [
            {
              id: 11,
              name: "Romantasy",
              hashtags: ["romantasy"],
              tracked: true,
              days_with_data: 18,
              topic_id: null,
            },
            {
              id: 12,
              name: "BookTok General",
              hashtags: ["booktok"],
              tracked: true,
              days_with_data: 10,
              topic_id: null,
            },
          ],
        });
      }

      if (url.includes("/api/tiktok/books/trending")) {
        return jsonResponse({
          items: [
            {
              book_title: "Skybound",
              book_author: "N. Ray",
              post_count: 8,
              total_views: 350,
              first_seen: "2026-02-01",
              last_seen: "2026-03-15",
              group_count: 2,
              group_names: ["Romantasy", "BookTok General"],
              group_ids: [11, 12],
              topic_id: null,
              first_group_id: 11,
              velocity: 18,
              alert_status: null,
              watchlist_active: false,
            },
          ],
        });
      }

      if (url.includes("/api/tiktok/books/spiking")) {
        return jsonResponse({
          items: [
            {
              book_title: "Skybound",
              book_author: "N. Ray",
              spike_metric: "post_count",
              current_value: 5,
              avg_7d: 5,
              avg_30d: 2.33,
              improvement: 1.1429,
              velocity_ratio: 2.14,
              group_names: ["Romantasy", "BookTok General"],
              group_ids: [11, 12],
              detected_date: "2026-03-17",
              alert_status: null,
              topic_id: null,
              watchlist_active: false,
            },
          ],
        });
      }

      if (url.includes("/api/alerts?")) {
        return jsonResponse({
          items: [makeUnifiedAlert(1)],
          total: 1,
        });
      }

      if (url.includes("/api/tiktok/books/detail?")) {
        detailRequests += 1;
        if (detailRequests === 1) {
          return jsonResponse({
            mention: {
              book_title: "Skybound",
              book_author: "N. Ray",
              post_count: 8,
              total_views: 350,
              first_seen: "2026-02-01",
              last_seen: "2026-03-15",
              topic_id: null,
            },
            posts: [],
            kindle_signals: [],
            kindle_matches: [],
            corroboration: null,
            corroboration_state: "pending",
            corroboration_updated_at: "2026-03-28T12:00:00Z",
            corroboration_source_statuses: {
              google_trends: { status: "pending" },
              reddit: { status: "pending" },
            },
            adaptation_buzz_score: null,
            adaptation_sample_comments: [],
          });
        }

        return jsonResponse({
          mention: {
            book_title: "Skybound",
            book_author: "N. Ray",
            post_count: 8,
            total_views: 350,
            first_seen: "2026-02-01",
            last_seen: "2026-03-15",
            topic_id: null,
          },
          posts: [],
          kindle_signals: [],
          kindle_matches: [],
          corroboration: {
            google_trends: { recent_avg: 48 },
          },
          corroboration_state: "ready",
          corroboration_updated_at: "2026-03-28T12:00:03Z",
          corroboration_source_statuses: {
            google_trends: { status: "matched" },
            reddit: { status: "empty" },
          },
          adaptation_buzz_score: null,
          adaptation_sample_comments: [],
        });
      }

      if (url.includes("/api/tiktok/books/track")) {
        return jsonResponse({ topic_id: 91, job_id: null });
      }

      return jsonResponse({ items: [] });
    });

    render(
      <MemoryRouter>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    const skyboundButtons = await screen.findAllByRole("button", {
      name: "Skybound",
    });
    fireEvent.click(skyboundButtons[0]);

    expect((await screen.findAllByText("Pending")).length).toBeGreaterThan(0);
    expect(await screen.findByText("48/100 interest")).toBeTruthy();
    expect(detailRequests).toBeGreaterThanOrEqual(2);
  });

  it("opens an inbox deep-linked book drawer and preserves the spiking highlight", async () => {
    render(
      <MemoryRouter initialEntries={["/tiktok?book_title=Skybound&group_id=11&group_id=12&source=inbox&view=discoveries"]}>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "Skybound" })).toBeTruthy();
    await waitFor(() => {
      const highlighted = document.querySelector(
        'tr[data-discovery-highlight="true"][data-discovery-section="spiking"]',
      );
      expect(highlighted).toBeTruthy();
    });

    expect(scrollIntoViewSpy).toHaveBeenCalled();
    expect(
      requestedUrls.some((url) => url.includes("/api/tiktok/books/detail?")),
    ).toBe(true);
    expect(
      screen.queryByText("Inbox discovery not found in current TikTok results."),
    ).toBeNull();
  });

  it("opens the aggregate drawer for an inbox deep link even when the book is absent from current tables", async () => {
    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      requestedUrls.push(url);

      if (url.includes("/api/tiktok/groups/stats")) {
        return jsonResponse({
          items: [{ id: 11, name: "Romantasy", tracked: true, days_with_data: 18 }],
        });
      }

      if (url.includes("/api/tiktok/groups")) {
        return jsonResponse({
          items: [
            {
              id: 11,
              name: "Romantasy",
              hashtags: ["romantasy"],
              tracked: true,
              days_with_data: 18,
              topic_id: null,
            },
          ],
        });
      }

      if (url.includes("/api/tiktok/books/trending") || url.includes("/api/tiktok/books/spiking")) {
        return jsonResponse({ items: [] });
      }

      if (url.includes("/api/tiktok/books/detail?")) {
        return jsonResponse({
          mention: {
            book_title: "Missing Book",
            book_author: "N. Ray",
            post_count: 3,
            total_views: 150,
            first_seen: "2026-02-01",
            last_seen: "2026-03-15",
            topic_id: null,
          },
          posts: [
            {
              tiktok_id: "missing-1",
              author_id: "reader3",
              author_name: "reader3",
              description: "Missing Book is still getting recommended",
              play_count: 150,
              digg_count: 18,
              share_count: 2,
              comment_count: 4,
              post_date: "2026-03-01",
              snapshot_date: "2026-03-15",
              group_id: 11,
              book_title: "Missing Book",
              book_author: "N. Ray",
              observation_count: 1,
              oldest_observation_date: "2026-03-15",
              newest_observation_date: "2026-03-15",
              max_play_count: 150,
              observations: [],
            },
          ],
          kindle_signals: [],
          kindle_matches: [],
          corroboration: {
            serpapi_news: { matched_results: 1, unique_sources: 1 },
          },
          corroboration_state: "pending",
          corroboration_updated_at: "2026-03-28T12:00:00Z",
          corroboration_source_statuses: {
            google_trends: { status: "pending" },
            serpapi_news: { status: "matched" },
          },
          adaptation_buzz_score: null,
          adaptation_sample_comments: [],
        });
      }

      if (url.includes("/api/alerts?")) {
        return jsonResponse({ items: [], total: 0 });
      }

      return jsonResponse({ items: [] });
    });
    render(
      <MemoryRouter initialEntries={["/tiktok?book_title=Missing%20Book&group_id=11&source=inbox&view=discoveries"]}>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "Missing Book" })).toBeTruthy();
    expect(
      await screen.findByRole("heading", { name: "Missing Book" }),
    ).toBeTruthy();
    expect(
      requestedUrls.some(
        (url) =>
          url.includes("/api/tiktok/books/detail?") &&
          url.includes("book_title=Missing+Book") &&
          url.includes("group_id=11"),
      ),
    ).toBe(true);
    expect(
      screen.queryByText("Inbox discovery not found in current TikTok results."),
    ).toBeNull();
  });

  it("shows a clearer core refresh state while keeping stale discovery content visible", async () => {
    const delayedTrending = deferredJson();

    fetchSpy.mockRestore();
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);

      requestedUrls.push(url);

      if (url.includes("/api/tiktok/groups/stats")) {
        return jsonResponse({
          items: [{ id: 11, name: "Romantasy", tracked: true, days_with_data: 18 }],
        });
      }

      if (url.includes("/api/tiktok/groups")) {
        return jsonResponse({
          items: [
            {
              id: 11,
              name: "Romantasy",
              hashtags: ["romantasy"],
              tracked: true,
              days_with_data: 18,
              topic_id: null,
            },
          ],
        });
      }

      if (url.includes("/api/tiktok/books/trending?sort=recency")) {
        return delayedTrending.promise;
      }

      if (url.includes("/api/tiktok/books/trending")) {
        return jsonResponse({
          items: [
            {
              book_title: "Skybound",
              book_author: "N. Ray",
              post_count: 8,
              total_views: 350,
              first_seen: "2026-02-01",
              last_seen: "2026-03-15",
              group_count: 1,
              group_names: ["Romantasy"],
              group_ids: [11],
              topic_id: null,
              first_group_id: 11,
              velocity: 18,
              alert_status: null,
              watchlist_active: false,
            },
          ],
        });
      }

      if (url.includes("/api/tiktok/books/spiking")) {
        return jsonResponse({ items: [] });
      }

      if (url.includes("/api/alerts?")) {
        return jsonResponse({ items: [], total: 0 });
      }

      return jsonResponse({ items: [] });
    });

    render(
      <MemoryRouter initialEntries={["/tiktok"]}>
        <TikTokDiscovery />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Skybound")).toBeTruthy();

    fireEvent.change(screen.getByDisplayValue("By Velocity"), {
      target: { value: "recency" },
    });

    await waitFor(() => {
      expect(screen.getByText("Refreshing TikTok discovery...")).toBeTruthy();
    });
    expect((screen.getByDisplayValue("By Recency") as HTMLSelectElement).disabled).toBe(true);
    expect(screen.getByText("Skybound")).toBeTruthy();

    delayedTrending.resolve({
      items: [
        {
          book_title: "Nightglass",
          book_author: "N. Ray",
          post_count: 5,
          total_views: 180,
          first_seen: "2026-03-10",
          last_seen: "2026-03-18",
          group_count: 1,
          group_names: ["Romantasy"],
          group_ids: [11],
          topic_id: null,
          first_group_id: 11,
          velocity: 9,
          alert_status: null,
          watchlist_active: false,
        },
      ],
    });

    expect(await screen.findByText("Nightglass")).toBeTruthy();
  });
});
