import { render, screen, fireEvent, act, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, it, expect, beforeAll, beforeEach, afterAll, afterEach, vi } from "vitest";
import App from "./App";
import { invalidateCache } from "./lib/api";
import { resetPreloadedRoutes, wasRoutePreloaded } from "./lib/routePreload";

const AUTH_CACHE_KEY = "audience-intelligence.auth-cache";
const BACKEND_STATUS_CACHE_KEY = "audience-intelligence.backend-status-cache";

const emptyJson = (body: unknown = {}) =>
  Promise.resolve(new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  }));

const unauthorizedJson = () =>
  Promise.resolve(new Response(JSON.stringify({ detail: "Unauthorized" }), {
    status: 401,
    headers: { "Content-Type": "application/json" },
  }));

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

function writeCachedAuth(user = {
  id: 1,
  username: "owner",
  is_admin: true,
  is_active: true,
  must_change_password: false,
}, options?: { cachedAt?: number }) {
  sessionStorage.setItem(
    AUTH_CACHE_KEY,
    JSON.stringify({ user, cachedAt: options?.cachedAt ?? Date.now() }),
  );
}

function writeCachedBackendStatus(health = {
  status: "ok",
  sources: {
    kindle: {
      last_date: new Date(Date.now()).toISOString().slice(0, 10),
      last_capture: new Date(Date.now()).toISOString(),
    },
  },
}) {
  sessionStorage.setItem(
    BACKEND_STATUS_CACHE_KEY,
    JSON.stringify({ health, cachedAt: Date.now() }),
  );
}

type MQListener = (e: MediaQueryListEvent) => void;

let mqListeners: MQListener[] = [];
let mqMatches = false;

Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: vi.fn().mockImplementation((query: string) => {
    const mql = {
      matches: mqMatches,
      media: query,
      onchange: null,
      addListener: vi.fn((cb: MQListener) => mqListeners.push(cb)),
      removeListener: vi.fn((cb: MQListener) => { mqListeners = mqListeners.filter((l) => l !== cb); }),
      addEventListener: vi.fn((_: string, cb: MQListener) => mqListeners.push(cb)),
      removeEventListener: vi.fn((_: string, cb: MQListener) => { mqListeners = mqListeners.filter((l) => l !== cb); }),
      dispatchEvent: vi.fn(),
    };
    return mql;
  }),
});

function simulateMediaChange(matches: boolean) {
  mqMatches = matches;
  mqListeners.forEach((cb) => cb({ matches } as MediaQueryListEvent));
}

let fetchSpy: ReturnType<typeof vi.spyOn>;
let authState:
  | "authenticated"
  | "authenticated_non_admin"
  | "unauthenticated"
  | "must_change_password" = "authenticated";

beforeAll(() => {
  fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
    if (url.includes("/api/auth/me")) {
      if (authState === "unauthenticated") return unauthorizedJson();
      return emptyJson({
        user: {
          id: 1,
          username: "owner",
          is_admin: authState !== "authenticated_non_admin",
          is_active: true,
          must_change_password: authState === "must_change_password",
        },
      });
    }
    if (url.includes("/api/kindle/categories")) return emptyJson({ items: [] });
    if (url.includes("/api/config/scoring")) {
      return emptyJson({ source_weights: { reddit: 1 }, breadth_multipliers: { "1": 1 } });
    }
    if (url.includes("/api/topics/manage")) return emptyJson({ items: [] });
    if (url.includes("/api/config/search-queries")) {
      return emptyJson({ trend_categories: { Books: 1 }, genre_search_queries: ["romance books"] });
    }
    if (url.includes("/api/topics/active-list")) return emptyJson({ items: [] });
    if (url.includes("/api/config/discovery")) {
      return emptyJson({ trend_categories: { Books: 1 }, meta_subreddits: ["books"] });
    }
    if (url.includes("/api/system/api-keys")) return emptyJson({ missing: [] });
    if (url.includes("/api/alerts/counts")) return emptyJson({});
    if (url.includes("/api/alerts")) return emptyJson({ items: [], total: 0 });
    if (url.includes("/api/watchlist/archived")) return emptyJson({ items: [] });
    if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
    if (url.includes("/api/alerts/triage-summary")) return emptyJson({ high: { count: 0, avg_score: null } });
    if (url.includes("/api/dashboard")) return emptyJson({ topics: [], portfolio_signals: [], new_discoveries: [], new_alert_count: 0, agent_findings: [], high_alert_count: 0, summary_line: "" });
    if (url.includes("/api/health")) return emptyJson({ status: "ok", sources: {} });
    return emptyJson({});
  });
});

beforeEach(() => {
  invalidateCache();
  mqListeners = [];
  mqMatches = true;
  authState = "authenticated";
  sessionStorage.clear();
  document.body.style.overflow = "";
});

afterEach(() => {
  mqListeners = [];
  mqMatches = false;
  sessionStorage.clear();
  vi.useRealTimers();
});

afterAll(() => {
  fetchSpy.mockRestore();
});

async function renderAt(path: string) {
  let currentPath = path;
  await act(async () => {
    render(
      <MemoryRouter initialEntries={[path]}>
        <App />
        <LocationSpy onChange={(p) => { currentPath = p; }} />
      </MemoryRouter>
    );
  });
  return { get path() { return currentPath; } };
}

import { useLocation } from "react-router-dom";
import { useEffect } from "react";

function LocationSpy({ onChange }: { onChange: (path: string) => void }) {
  const location = useLocation();
  useEffect(() => { onChange(location.pathname); }, [location.pathname, onChange]);
  return null;
}

describe("routing", () => {
  it("/ renders the Home page", async () => {
    await renderAt("/");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Inbox" })).toBeTruthy();
    });
  });

  it("/watchlist renders the Watchlist / Portfolio page", async () => {
    await renderAt("/watchlist");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Watchlist / Portfolio" })).toBeTruthy();
    });
  });

  it("/kindle renders the Kindle page", async () => {
    await renderAt("/kindle");
    await waitFor(() => {
      expect(screen.getByText("Kindle signals first")).toBeTruthy();
    });
  });

  it("/kindle scan settings describe the Keepa API", async () => {
    await renderAt("/kindle");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Scan settings" }));
    });
    await waitFor(() => {
      expect(screen.getByText(/tracked Kindle categories via Keepa API/i)).toBeTruthy();
    });
  });

  it("/kindle/categories renders the category setup page", async () => {
    await renderAt("/kindle/categories");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Manage Kindle categories" })).toBeTruthy();
    });
  });

  it("/about-the-data explains Kindle BSR via the Keepa API", async () => {
    await renderAt("/about-the-data");
    const kindleQuestion = await screen.findByRole("button", {
      name: "What exactly is the Kindle data? Is it sales figures?",
    });
    await act(async () => {
      fireEvent.click(kindleQuestion);
    });
    await waitFor(() => {
      expect(screen.getByText(/Keepa API/i)).toBeTruthy();
    });
  });

  it("/about-the-data explains New Discoveries as Kindle and TikTok book alerts", async () => {
    await renderAt("/about-the-data");
    const discoveriesQuestion = await screen.findByRole("button", {
      name: "What about New Discoveries — how are those scored?",
    });
    await act(async () => {
      fireEvent.click(discoveriesQuestion);
    });
    await waitFor(() => {
      expect(screen.getByText(/book-level discovery alerts from Kindle and TikTok/i)).toBeTruthy();
    });
  });

  it("/about-the-data explains how TikTok book mentions are detected", async () => {
    await renderAt("/about-the-data");
    const tiktokQuestion = await screen.findByRole("button", {
      name: "How are books detected from TikTok posts?",
    });
    await act(async () => {
      fireEvent.click(tiktokQuestion);
    });
    await waitFor(() => {
      expect(
        screen.getByText(/captions from scanned TikTok posts to extract specific book titles and authors/i),
      ).toBeTruthy();
      expect(
        screen.getByText(/it does not read on-screen text, video frames, or audio/i),
      ).toBeTruthy();
    });
  });

  it("/about-the-data leads with product-reading sections before source reference", async () => {
    await renderAt("/about-the-data");
    await waitFor(() => {
      const headings = screen.getAllByRole("heading", { level: 2 }).map((node) => node.textContent?.trim());
      expect(headings.slice(0, 4)).toEqual([
        "Inbox & Watchlist Signals",
        "Role of AI in the Pipeline",
        "Kindle / Amazon",
        "TikTok",
      ]);
    });
  });

  it("/topics redirects to /kindle", async () => {
    const loc = await renderAt("/topics");
    await waitFor(() => {
      expect(loc.path).toBe("/kindle");
      expect(screen.getByText("Kindle signals first")).toBeTruthy();
    });
  });

  it("renders New Discoveries on Inbox without portfolio monitoring sections", async () => {
    const original = fetchSpy.getMockImplementation()!;
    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) return emptyJson({ user: { id: 1, username: "owner", is_admin: true, is_active: true, must_change_password: false } });
      if (url.includes("/api/watchlist/archived")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/counts")) return emptyJson({});
      if (url.includes("/api/dashboard")) return emptyJson({
        topics: [],
        portfolio_signals: [
          { topic_id: 1, display_name: "Test IP", headline: "Test IP -- Reddit: 5 -> 25 (5.0x)", source: "reddit", signal_level: "Breakout signal", current_val: 25, prior_val: 5, ratio: 5.0 },
        ],
        new_discoveries: [
          { topic_id: null, display_name: "New Book", headline: "New Book", source: "kindle", signal_level: "New signal" },
        ],
        new_alert_count: 1,
        summary_line: "Tracking 0 IPs",
      });
      return emptyJson({});
    });
    try {
      await renderAt("/");
      await waitFor(() => {
        expect(screen.queryByText("Portfolio Signals")).toBeNull();
        expect(screen.getByText("New Discoveries")).toBeTruthy();
        expect(screen.getByText("New Book")).toBeTruthy();
        expect(screen.getByText(/New signal/)).toBeTruthy();
      });
    } finally {
      fetchSpy.mockImplementation(original);
    }
  });

  it("links Kindle discoveries to book detail when the discovery is not yet tracked", async () => {
    const original = fetchSpy.getMockImplementation()!;
    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) return emptyJson({ user: { id: 1, username: "owner", is_admin: true, is_active: true, must_change_password: false } });
      if (url.includes("/api/watchlist/archived")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/counts")) return emptyJson({});
      if (url.includes("/api/dashboard")) return emptyJson({
        topics: [],
        portfolio_signals: [],
        new_discoveries: [
          { topic_id: null, display_name: "New Book", headline: "New Book (+80%)", source: "kindle", signal_level: "Early but rising", asin: "B000TEST" },
        ],
        new_alert_count: 1,
        summary_line: "Tracking 0 IPs / 1 new alerts this week",
      });
      return emptyJson({});
    });
    try {
      await renderAt("/");
      await waitFor(() => {
        expect(screen.getByRole("link", { name: /New Book/i }).getAttribute("href")).toBe("/book/B000TEST");
      });
    } finally {
      fetchSpy.mockImplementation(original);
    }
  });

  it("links TikTok book discoveries into TikTok discovery with deep-link params", async () => {
    const original = fetchSpy.getMockImplementation()!;
    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) return emptyJson({ user: { id: 1, username: "owner", is_admin: true, is_active: true, must_change_password: false } });
      if (url.includes("/api/watchlist/archived")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/counts")) return emptyJson({});
      if (url.includes("/api/dashboard")) return emptyJson({
        topics: [],
        portfolio_signals: [],
        new_discoveries: [
          {
            topic_id: null,
            display_name: "Skybound",
            headline: "Skybound (+210%)",
            source: "tiktok_book",
            signal_level: "Breakout signal",
            book_title: "Skybound",
            group_ids: [11, 12],
          },
        ],
        new_alert_count: 1,
        summary_line: "Tracking 0 IPs / 1 new alert this week",
      });
      return emptyJson({});
    });
    try {
      await renderAt("/");
      await waitFor(() => {
        const href = screen.getByRole("link", { name: /Skybound/i }).getAttribute("href");
        expect(href).toBeTruthy();
        const url = new URL(String(href), "http://localhost");
        expect(url.pathname).toBe("/tiktok");
        expect(url.searchParams.get("book_title")).toBe("Skybound");
        expect(url.searchParams.get("source")).toBe("inbox");
        expect(url.searchParams.get("view")).toBe("discoveries");
        expect(url.searchParams.getAll("group_id")).toEqual(["11", "12"]);
      });
    } finally {
      fetchSpy.mockImplementation(original);
    }
  });

  it("labels and explains Composite Score on Watchlist / Portfolio", async () => {
    const original = fetchSpy.getMockImplementation()!;
    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) return emptyJson({ user: { id: 1, username: "owner", is_admin: true, is_active: true, must_change_password: false } });
      if (url.includes("/api/watchlist/archived")) return emptyJson({ items: [] });
      if (url.includes("/api/alerts/counts")) return emptyJson({});
      if (url.includes("/api/dashboard")) return emptyJson({
        topics: [
          {
            id: 1,
            display_name: "Tracked Book",
            category: "Books",
            subcategory: null,
            composite_score: 68,
            platform_count: 2,
            active_sources: 2,
            score_change_pct: 0.5,
            momentum: "Accelerating (+50%)",
            best_bsr: 1200,
            bsr_label: "#1,200 -- Strong",
            last_updated: "2026-03-16",
          },
        ],
        portfolio_signals: [],
        new_discoveries: [],
        new_alert_count: 0,
        summary_line: "Tracking 1 IP",
      });
      return emptyJson({});
    });
    try {
      await renderAt("/watchlist");
      await waitFor(() => {
        expect(screen.getByText("Composite Score")).toBeTruthy();
        expect(screen.getByText(/weighted 0-100 signal score across active sources/i)).toBeTruthy();
      });
    } finally {
      fetchSpy.mockImplementation(original);
    }
  });

  it("does not show Instagram in primary navigation", async () => {
    mqMatches = false;
    await renderAt("/");
    await waitFor(() => {
      expect(screen.queryAllByRole("link", { name: "Instagram", hidden: true }).length).toBe(0);
    });
  });

  it("does not show Instagram as a dashboard source card", async () => {
    await renderAt("/");
    await waitFor(() => {
      expect(screen.queryByText("Emerging creators and hashtag momentum")).toBeNull();
    });
  });

  it("hides Notifications from admin navigation", async () => {
    mqMatches = false;
    await renderAt("/");
    await waitFor(() => {
      expect(screen.queryByRole("link", { name: "Notifications" })).toBeNull();
    });
  });

  it("/digest explains alert and rescue email destination", async () => {
    await renderAt("/digest");
    await waitFor(() => {
      expect(
        screen.getByText(
          "This email address is used for digest delivery and is also used for alert and rescue emails.",
        ),
      ).toBeTruthy();
    });
  });

  it("/digest shows personal email notification settings", async () => {
    const original = fetchSpy.getMockImplementation()!;
    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/digest/config")) {
        return emptyJson({
          email_address: "owner@example.com",
          digest_email_enabled: true,
          alert_email_enabled: false,
          frequency: "weekly",
        });
      }
      return original(input);
    });

    try {
      await renderAt("/digest");
      await waitFor(() => {
        expect(screen.getByLabelText("Email address")).toBeTruthy();
        expect(screen.getByLabelText("Enable digest emails")).toBeTruthy();
        expect(screen.getByLabelText("Enable alert and rescue emails")).toBeTruthy();
        expect(screen.getByDisplayValue("owner@example.com")).toBeTruthy();
      });
    } finally {
      fetchSpy.mockImplementation(original);
    }
  });

  it("/digest hides Slack controls from the notifications page", async () => {
    await renderAt("/digest");
    await waitFor(() => {
      expect(screen.queryByText("Slack Digest")).toBeNull();
      expect(screen.queryByText("Webhook URL")).toBeNull();
    });
  });

  it("/digest disables email toggles until an email address is entered", async () => {
    const original = fetchSpy.getMockImplementation()!;
    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/digest/config")) {
        return emptyJson({
          email_address: "",
          digest_email_enabled: false,
          alert_email_enabled: false,
          frequency: "daily",
        });
      }
      return original(input);
    });

    try {
      await renderAt("/digest");
      await waitFor(() => {
        expect((screen.getByLabelText("Enable digest emails") as HTMLInputElement).disabled).toBe(true);
        expect((screen.getByLabelText("Enable alert and rescue emails") as HTMLInputElement).disabled).toBe(true);
        expect(screen.getByText("Add an email address first")).toBeTruthy();
      });
    } finally {
      fetchSpy.mockImplementation(original);
    }
  });

  it("/digest explains that SMTP is operator-managed", async () => {
    await renderAt("/digest");
    await waitFor(() => {
      expect(
        screen.getByText(/Email delivery is available once the app operator configures SMTP/i),
      ).toBeTruthy();
    });
  });
});

describe("auth routing", () => {
  it("renders the authenticated shell immediately from cached auth while revalidating", async () => {
    const authMe = deferredJson();
    const original = fetchSpy.getMockImplementation()!;
    writeCachedAuth();
    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) return authMe.promise;
      if (url.includes("/api/watchlist/archived")) return emptyJson({ items: [] });
      if (url.includes("/api/dashboard")) {
        return emptyJson({ topics: [], portfolio_signals: [], new_discoveries: [], new_alert_count: 0, summary_line: "" });
      }
      return original(input);
    });

    try {
      await renderAt("/");
      await waitFor(() => {
        expect(screen.getByRole("heading", { name: "Inbox" })).toBeTruthy();
      });
      expect(screen.queryByText("Loading your account")).toBeNull();
    } finally {
      authMe.resolve({ user: { id: 1, username: "owner", is_admin: true, is_active: true, must_change_password: false } });
      fetchSpy.mockImplementation(original);
    }
  });

  it("renders the app shell skeleton while uncached auth is loading", async () => {
    const authMe = deferredJson();
    const original = fetchSpy.getMockImplementation()!;

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) return authMe.promise;
      return original(input);
    });

    try {
      await renderAt("/");
      expect(screen.getByRole("link", { name: "Skip to content" })).toBeTruthy();
      expect(screen.getByRole("status", { name: "Loading workspace" })).toBeTruthy();
      expect(screen.queryByText("Loading your account")).toBeNull();
    } finally {
      authMe.resolve({ user: { id: 1, username: "owner", is_admin: true, is_active: true, must_change_password: false } });
      fetchSpy.mockImplementation(original);
    }
  });

  it("keeps rendering from a moderately stale cached auth session while revalidating", async () => {
    const authMe = deferredJson();
    const original = fetchSpy.getMockImplementation()!;
    writeCachedAuth(undefined, { cachedAt: Date.now() - 5 * 60 * 1000 });
    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) return authMe.promise;
      if (url.includes("/api/dashboard")) {
        return emptyJson({ topics: [], portfolio_signals: [], new_discoveries: [], new_alert_count: 0, summary_line: "" });
      }
      return original(input);
    });

    try {
      await renderAt("/");
      await waitFor(() => {
        expect(screen.getByRole("heading", { name: "Inbox" })).toBeTruthy();
      });
      expect(screen.queryByText("Loading your account")).toBeNull();
    } finally {
      authMe.resolve({ user: { id: 1, username: "owner", is_admin: true, is_active: true, must_change_password: false } });
      fetchSpy.mockImplementation(original);
    }
  });

  it("warns and keeps cached auth visible when revalidation throws", async () => {
    const original = fetchSpy.getMockImplementation()!;
    const warnSpy = vi.spyOn(console, "warn").mockImplementation(() => {});
    writeCachedAuth();
    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) return Promise.reject(new Error("network down"));
      if (url.includes("/api/watchlist/archived")) return emptyJson({ items: [] });
      if (url.includes("/api/dashboard")) {
        return emptyJson({ topics: [], portfolio_signals: [], new_discoveries: [], new_alert_count: 0, summary_line: "" });
      }
      return original(input);
    });

    try {
      await renderAt("/");
      await waitFor(() => {
        expect(screen.getByRole("heading", { name: "Inbox" })).toBeTruthy();
      });
      await waitFor(() => {
        expect(warnSpy).toHaveBeenCalledWith(
          "Auth revalidation failed, using cached user",
          expect.any(Error),
        );
      });
    } finally {
      warnSpy.mockRestore();
      fetchSpy.mockImplementation(original);
    }
  });

  it("redirects unauthenticated users to the login screen", async () => {
    authState = "unauthenticated";
    await renderAt("/");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Sign in" })).toBeTruthy();
    });
  });

  it("forces users with temporary passwords onto the change-password screen", async () => {
    authState = "must_change_password";
    await renderAt("/");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Change your password" })).toBeTruthy();
    });
  });

  it("clears cached auth and redirects to login when revalidation returns unauthorized", async () => {
    writeCachedAuth();
    authState = "unauthenticated";

    await renderAt("/");

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Sign in" })).toBeTruthy();
    });
    expect(sessionStorage.getItem(AUTH_CACHE_KEY)).toBeNull();
  });

  it("shows the admin users settings tab for admin accounts", async () => {
    await renderAt("/settings");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Admin Users" })).toBeTruthy();
    });
  });

  it("hides the admin users settings tab for non-admin accounts", async () => {
    authState = "authenticated_non_admin";
    await renderAt("/settings");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Scoring weights, topics, and categories" })).toBeTruthy();
    });
    expect(screen.queryByRole("button", { name: "Admin Users" })).toBeNull();
  });

  it("redirects non-admin users away from /operations", async () => {
    authState = "authenticated_non_admin";
    const loc = await renderAt("/operations");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Inbox" })).toBeTruthy();
    });
    expect(loc.path).toBe("/");
  });

  it("shows an admin navigation section with settings for admin accounts", async () => {
    mqMatches = false;
    await renderAt("/");
    await waitFor(() => {
      expect(screen.getByText("Admin")).toBeTruthy();
      expect(screen.getByRole("link", { name: "Settings" })).toBeTruthy();
    });
  });

  it("hides the admin navigation section for non-admin accounts", async () => {
    authState = "authenticated_non_admin";
    mqMatches = false;
    await renderAt("/");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Inbox" })).toBeTruthy();
    });
    expect(screen.queryByText("Admin")).toBeNull();
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Notifications" })).toBeNull();
  });

  it("defers backend status fetch until after the initial authenticated render", async () => {
    vi.useFakeTimers();
    writeCachedAuth();
    const original = fetchSpy.getMockImplementation()!;
    let healthFetches = 0;

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) {
        return emptyJson({ user: { id: 1, username: "owner", is_admin: true, is_active: true, must_change_password: false } });
      }
      if (url.includes("/api/health")) {
        healthFetches += 1;
        return emptyJson({ status: "ok", sources: {} });
      }
      return original(input);
    });

    try {
      await renderAt("/");
      expect(healthFetches).toBe(0);

      await act(async () => {
        vi.advanceTimersByTime(300);
        await Promise.resolve();
      });

      expect(healthFetches).toBe(1);
    } finally {
      fetchSpy.mockImplementation(original);
    }
  });

  it("defers Kindle badge fetch until after the initial authenticated render", async () => {
    vi.useFakeTimers();
    writeCachedAuth();
    const original = fetchSpy.getMockImplementation()!;
    let badgeFetches = 0;

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) {
        return emptyJson({ user: { id: 1, username: "owner", is_admin: true, is_active: true, must_change_password: false } });
      }
      if (url.includes("/api/alerts/triage-summary")) {
        badgeFetches += 1;
        return emptyJson({ high: { count: 2, avg_score: null } });
      }
      return original(input);
    });

    try {
      await renderAt("/");
      expect(badgeFetches).toBe(0);

      await act(async () => {
        vi.advanceTimersByTime(300);
        await Promise.resolve();
      });

      expect(badgeFetches).toBe(1);
    } finally {
      fetchSpy.mockImplementation(original);
    }
  });

  it("renders cached backend status immediately while the refresh is still pending", async () => {
    vi.useFakeTimers();
    writeCachedAuth();
    writeCachedBackendStatus();
    const healthResponse = deferredJson();
    const original = fetchSpy.getMockImplementation()!;

    fetchSpy.mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) {
        return emptyJson({ user: { id: 1, username: "owner", is_admin: true, is_active: true, must_change_password: false } });
      }
      if (url.includes("/api/health")) {
        return healthResponse.promise;
      }
      return original(input);
    });

    try {
      await renderAt("/");

      await act(async () => {
        vi.advanceTimersByTime(300);
        await Promise.resolve();
      });

      expect(screen.getByText("Connected")).toBeTruthy();
      expect(screen.getByText(/Kindle: today|Kindle: 1d ago/i)).toBeTruthy();
    } finally {
      healthResponse.resolve({ status: "ok", sources: {} });
      fetchSpy.mockImplementation(original);
    }
  });

  it("preloads lazy routes when navigation links are hovered or focused", async () => {
    resetPreloadedRoutes();

    await renderAt("/");

    const kindleLink = screen.getAllByRole("link", { name: "Kindle", hidden: true })[0];
    fireEvent.mouseEnter(kindleLink);
    fireEvent.focus(kindleLink);

    expect(wasRoutePreloaded("/kindle")).toBe(true);
  });

  it("shows Inbox and Watchlist / Portfolio ahead of Kindle and TikTok in navigation", async () => {
    mqMatches = false;
    await renderAt("/");

    const navLinks = screen
      .getAllByRole("link")
      .map((link) => link.textContent?.trim())
      .filter(Boolean);

    const inboxIndex = navLinks.indexOf("Inbox");
    const watchlistIndex = navLinks.indexOf("Watchlist / Portfolio");
    const kindleIndex = navLinks.indexOf("Kindle");
    const tiktokIndex = navLinks.indexOf("TikTok");

    expect(inboxIndex).toBeGreaterThanOrEqual(0);
    expect(watchlistIndex).toBeGreaterThan(inboxIndex);
    expect(kindleIndex).toBeGreaterThan(watchlistIndex);
    expect(tiktokIndex).toBeGreaterThan(kindleIndex);
  });
});

describe("mobile drawer", () => {
  it("hamburger toggles drawer open/closed", async () => {
    await renderAt("/");
    const btn = screen.getByLabelText("Toggle navigation");
    const sidebar = document.getElementById("sidebar-nav")!;

    expect(btn.getAttribute("aria-expanded")).toBe("false");
    expect(sidebar.classList.contains("is-open")).toBe(false);

    await act(async () => fireEvent.click(btn));
    expect(btn.getAttribute("aria-expanded")).toBe("true");
    expect(sidebar.classList.contains("is-open")).toBe(true);

    await act(async () => fireEvent.click(btn));
    expect(btn.getAttribute("aria-expanded")).toBe("false");
    expect(sidebar.classList.contains("is-open")).toBe(false);
  });

  it("overlay click closes drawer", async () => {
    await renderAt("/");
    await act(async () => fireEvent.click(screen.getByLabelText("Toggle navigation")));
    expect(document.getElementById("sidebar-nav")!.classList.contains("is-open")).toBe(true);

    const overlay = document.querySelector(".sidebar-overlay")!;
    await act(async () => fireEvent.click(overlay));
    expect(document.getElementById("sidebar-nav")!.classList.contains("is-open")).toBe(false);
  });

  it("Escape key closes drawer", async () => {
    await renderAt("/");
    await act(async () => fireEvent.click(screen.getByLabelText("Toggle navigation")));
    expect(document.getElementById("sidebar-nav")!.classList.contains("is-open")).toBe(true);

    await act(async () => fireEvent.keyDown(document, { key: "Escape" }));
    expect(document.getElementById("sidebar-nav")!.classList.contains("is-open")).toBe(false);
  });

  it("body scroll is locked while drawer is open", async () => {
    await renderAt("/");
    const btn = screen.getByLabelText("Toggle navigation");

    await act(async () => fireEvent.click(btn));
    expect(document.body.style.overflow).toBe("hidden");

    await act(async () => fireEvent.click(btn));
    expect(document.body.style.overflow).toBe("");
  });

  it("route change closes drawer", async () => {
    await renderAt("/");
    await act(async () => fireEvent.click(screen.getByLabelText("Toggle navigation")));
    expect(document.getElementById("sidebar-nav")!.classList.contains("is-open")).toBe(true);

    const kindleLink = screen.getByRole("link", { name: "Kindle" });
    await act(async () => fireEvent.click(kindleLink));
    await waitFor(() => {
      expect(document.getElementById("sidebar-nav")!.classList.contains("is-open")).toBe(false);
    });
  });

  it("drawer closes when viewport crosses to desktop", async () => {
    await renderAt("/");
    await act(async () => fireEvent.click(screen.getByLabelText("Toggle navigation")));
    expect(document.getElementById("sidebar-nav")!.classList.contains("is-open")).toBe(true);

    await act(async () => simulateMediaChange(false));
    expect(document.getElementById("sidebar-nav")!.classList.contains("is-open")).toBe(false);
  });

  it("aria-hidden not set on desktop", async () => {
    mqMatches = false;
    await renderAt("/");
    const sidebar = document.getElementById("sidebar-nav")!;
    expect(sidebar.getAttribute("aria-hidden")).toBeNull();
  });

  it("aria-hidden is true when mobile and closed", async () => {
    mqMatches = true;
    await renderAt("/");
    const sidebar = document.getElementById("sidebar-nav")!;
    expect(sidebar.getAttribute("aria-hidden")).toBe("true");
  });

  it("falls back to addListener when addEventListener is missing (Safari < 14)", async () => {
    const addListenerSpy = vi.fn((cb: MQListener) => mqListeners.push(cb));
    const removeListenerSpy = vi.fn((cb: MQListener) => { mqListeners = mqListeners.filter((l) => l !== cb); });

    const legacyMql = (query: string) => ({
      matches: mqMatches,
      media: query,
      onchange: null,
      addListener: addListenerSpy,
      removeListener: removeListenerSpy,
      dispatchEvent: vi.fn(),
    });

    const mmMock = window.matchMedia as ReturnType<typeof vi.fn>;
    // useState init + useEffect both call matchMedia
    mmMock.mockImplementationOnce(legacyMql).mockImplementationOnce(legacyMql);

    const { unmount } = await act(async () =>
      render(
        <MemoryRouter initialEntries={["/"]}>
          <App />
        </MemoryRouter>
      )
    );

    expect(addListenerSpy).toHaveBeenCalled();

    // Verify the listener works
    await act(async () => {
      mqListeners.forEach((cb) => cb({ matches: false } as MediaQueryListEvent));
    });

    // Cleanup calls removeListener
    await act(async () => unmount());
    expect(removeListenerSpy).toHaveBeenCalled();
  });

  it("main is inert and aria-hidden while drawer is open", async () => {
    await renderAt("/");
    const main = document.querySelector("main")!;
    expect(main.hasAttribute("inert")).toBe(false);
    expect(main.getAttribute("aria-hidden")).toBeNull();

    await act(async () => fireEvent.click(screen.getByLabelText("Toggle navigation")));
    expect(main.hasAttribute("inert")).toBe(true);
    expect(main.getAttribute("aria-hidden")).toBe("true");

    await act(async () => fireEvent.click(screen.getByLabelText("Toggle navigation")));
    expect(main.hasAttribute("inert")).toBe(false);
    expect(main.getAttribute("aria-hidden")).toBeNull();
  });
});
