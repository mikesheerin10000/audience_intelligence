import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
import Operations from "./Operations";

vi.mock("../components/PageHeader", () => ({
  default: ({ title, subtitle }: { title: string; subtitle?: string }) => (
    <header>
      <h1>{title}</h1>
      {subtitle ? <p>{subtitle}</p> : null}
    </header>
  ),
}));

let latestJobId: string | null = null;

vi.mock("../components/JobConsole", () => ({
  default: ({
    jobId,
    onDone,
  }: {
    jobId: string | null;
    onDone?: (status: { status: string; lines: string[] }) => void;
  }) => {
    latestJobId = jobId;
    return (
      <div data-testid="job-console">
        <div>Job {jobId}</div>
        <button onClick={() => onDone?.({ status: "complete", lines: [] })}>Finish job</button>
      </div>
    );
  },
}));

type TestUser = {
  id: number;
  username: string;
  is_admin: boolean;
  is_active: boolean;
  must_change_password: boolean;
};

const adminUser: TestUser = {
  id: 1,
  username: "owner",
  is_admin: true,
  is_active: true,
  must_change_password: false,
};

const nonAdminUser: TestUser = {
  ...adminUser,
  id: 2,
  username: "member",
  is_admin: false,
};

const emptyJson = (body: unknown = {}) =>
  Promise.resolve(
    new Response(JSON.stringify(body), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }),
  );

function todayInputValue() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

describe("Operations alert rescue", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    invalidateCache();
    latestJobId = null;
    sessionStorage.clear();
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);
      const method = init?.method ?? "GET";

      if (url.includes("/api/topics/active-list")) {
        return emptyJson({ items: [{ id: 1, display_name: "Topic 1", slug: "topic-1", status: "active" }] });
      }
      if (url.includes("/api/kindle/categories/tracked")) return emptyJson({ items: [] });
      if (url.includes("/api/config/discovery")) {
        return emptyJson({ trend_categories: { Books: 1 }, meta_subreddits: ["books"] });
      }
      if (url.includes("/api/system/api-keys")) return emptyJson({ missing: [] });
      if (url.includes("/api/operations/alerts/rescue") && method === "POST") {
        return emptyJson({ job_id: "job-rescue-123" });
      }
      if (url.includes("/api/operations/pipeline") && method === "POST") {
        return emptyJson({ job_id: "job-pipeline-123" });
      }
      if (url.includes("/api/operations/tiktok/keyword-repair") && method === "POST") {
        return emptyJson({ job_id: "job-tiktok-repair-123" });
      }

      return emptyJson({});
    });
  });

  afterEach(() => {
    invalidateCache();
    sessionStorage.clear();
    fetchSpy.mockRestore();
  });

  function renderPage(user?: TestUser | null) {
    render(
      <MemoryRouter>
        <Operations {...({ authUser: user } as any)} />
      </MemoryRouter>,
    );
  }

  it("shows the alert rescue form for admin users", async () => {
    renderPage(adminUser);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Run pipelines and backfills" })).toBeTruthy();
    });

    expect(screen.getByRole("heading", { name: "Alert Rescue" })).toBeTruthy();
    expect(screen.getByLabelText("Days back")).toBeTruthy();
    expect(screen.getByLabelText("high")).toBeTruthy();
    expect(screen.getByLabelText("pending")).toBeTruthy();
    expect(screen.getByLabelText("medium")).toBeTruthy();
    expect(screen.getByLabelText("noise")).toBeTruthy();
    expect(screen.getByLabelText("Dry run")).toBeTruthy();
    expect(screen.getByLabelText("Send notifications")).toBeTruthy();
    expect(screen.getByLabelText("Refresh corroboration from live providers")).toBeTruthy();
  });

  it("hides the alert rescue form for non-admin users", async () => {
    renderPage(nonAdminUser);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Run pipelines and backfills" })).toBeTruthy();
    });

    expect(screen.queryByRole("heading", { name: "Alert Rescue" })).toBeNull();
    expect(screen.queryByLabelText("Days back")).toBeNull();
  });

  it("posts rescue options and opens the job console", async () => {
    renderPage(adminUser);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Alert Rescue" })).toBeTruthy();
    });

    const daysBackInput = screen.getByLabelText("Days back");
    const high = screen.getByLabelText("high") as HTMLInputElement;
    const pending = screen.getByLabelText("pending") as HTMLInputElement;
    const medium = screen.getByLabelText("medium") as HTMLInputElement;
    const noise = screen.getByLabelText("noise") as HTMLInputElement;
    const dryRun = screen.getByLabelText("Dry run") as HTMLInputElement;
    const sendNotifications = screen.getByLabelText("Send notifications") as HTMLInputElement;
    const refreshCorroboration = screen.getByLabelText("Refresh corroboration from live providers") as HTMLInputElement;

    expect(high.checked).toBe(false);
    expect(pending.checked).toBe(true);
    expect(medium.checked).toBe(true);
    expect(noise.checked).toBe(true);
    expect(dryRun.checked).toBe(true);
    expect(sendNotifications.disabled).toBe(true);
    expect(refreshCorroboration.checked).toBe(false);

    fireEvent.change(daysBackInput, { target: { value: "45" } });
    fireEvent.click(high);
    fireEvent.click(medium);
    fireEvent.click(noise);
    fireEvent.click(dryRun);
    fireEvent.click(sendNotifications);
    fireEvent.click(refreshCorroboration);
    fireEvent.click(screen.getByRole("button", { name: "Run Alert Rescue" }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        "http://localhost:8000/api/operations/alerts/rescue",
        expect.objectContaining({
          method: "POST",
          credentials: "include",
          body: JSON.stringify({
            days_back: 45,
            statuses: ["high", "pending"],
            dry_run: false,
            send_notifications: true,
            refresh_corroboration: true,
          }),
        }),
      );
    });

    await waitFor(() => {
      expect(latestJobId).toBe("job-rescue-123");
      expect(screen.getByTestId("job-console")).toBeTruthy();
    });
  });

  it("restores an active job console after remount", async () => {
    const firstRender = render(
      <MemoryRouter>
        <Operations {...({ authUser: adminUser } as any)} />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Alert Rescue" })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: "Run Alert Rescue" }));

    await waitFor(() => {
      expect(screen.getByTestId("job-console")).toBeTruthy();
      expect(latestJobId).toBe("job-rescue-123");
    });

    firstRender.unmount();

    render(
      <MemoryRouter>
        <Operations {...({ authUser: adminUser } as any)} />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("job-console")).toBeTruthy();
      expect(latestJobId).toBe("job-rescue-123");
    });
  });

  it("clears persisted job state after the job completes", async () => {
    const firstRender = render(
      <MemoryRouter>
        <Operations {...({ authUser: adminUser } as any)} />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Alert Rescue" })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: "Run Alert Rescue" }));

    await waitFor(() => {
      expect(screen.getByTestId("job-console")).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: "Finish job" }));

    await waitFor(() => {
      expect(screen.queryByTestId("job-console")).toBeNull();
    });

    firstRender.unmount();

    render(
      <MemoryRouter>
        <Operations {...({ authUser: adminUser } as any)} />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Run pipelines and backfills" })).toBeTruthy();
    });

    expect(screen.queryByTestId("job-console")).toBeNull();
  });

  it("posts discovery scout options and opens the job console", async () => {
    renderPage(adminUser);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Run Discovery Scout" })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: "Run Discovery Scout" }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        "http://localhost:8000/api/operations/pipeline",
        expect.objectContaining({
          method: "POST",
          credentials: "include",
          body: JSON.stringify({
            date: todayInputValue(),
            mode: "discovery",
          }),
        }),
      );
    });

    await waitFor(() => {
      expect(latestJobId).toBe("job-pipeline-123");
      expect(screen.getByTestId("job-console")).toBeTruthy();
    });
  });

  it("posts refresh scoring options and keeps fallback pipeline controls visible", async () => {
    renderPage(adminUser);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Run Refresh / Scoring" })).toBeTruthy();
    });

    expect(screen.getByRole("button", { name: "Run Full Pipeline" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Quick (measure + score only)" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Run Refresh / Scoring" }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        "http://localhost:8000/api/operations/pipeline",
        expect.objectContaining({
          method: "POST",
          credentials: "include",
          body: JSON.stringify({
            date: todayInputValue(),
            mode: "refresh",
          }),
        }),
      );
    });
  });

  it("posts TikTok keyword repair options and opens the job console", async () => {
    renderPage(adminUser);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "TikTok Keyword Repair" })).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText("Repair scope"), { target: { value: "existing_rows" } });
    fireEvent.change(screen.getByLabelText("Repair last N days"), { target: { value: "21" } });
    fireEvent.change(screen.getByLabelText("Specific topic IDs"), {
      target: { value: "3705, 3701" },
    });
    fireEvent.click(screen.getByLabelText("Dry run repair"));
    fireEvent.click(screen.getByRole("button", { name: "Run TikTok Keyword Repair" }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        "http://localhost:8000/api/operations/tiktok/keyword-repair",
        expect.objectContaining({
          method: "POST",
          credentials: "include",
          body: JSON.stringify({
            scope: "existing_rows",
            days_back: 21,
            dry_run: false,
            topic_ids: [3705, 3701],
          }),
        }),
      );
    });

    await waitFor(() => {
      expect(latestJobId).toBe("job-tiktok-repair-123");
      expect(screen.getByTestId("job-console")).toBeTruthy();
    });
  });

  it("renders the TikTok keyword table name as code in the repair help text", async () => {
    renderPage(adminUser);

    await waitFor(() => {
      expect(screen.getByText("tiktok_keyword_daily", { selector: "code" })).toBeTruthy();
    });
  });
});
