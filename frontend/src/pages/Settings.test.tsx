import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { invalidateCache } from "../lib/api";
import Settings from "./Settings";

vi.mock("../components/PageHeader", () => ({
  default: ({ title, subtitle }: { title: string; subtitle?: string }) => (
    <header>
      <h1>{title}</h1>
      {subtitle ? <p>{subtitle}</p> : null}
    </header>
  ),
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

describe("Settings admin users", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let confirmSpy: ReturnType<typeof vi.spyOn>;
  let users: TestUser[];
  let createUserError: string | null;

  beforeEach(() => {
    invalidateCache();
    createUserError = null;
    users = [
      adminUser,
      {
        id: 2,
        username: "teammate",
        is_admin: false,
        is_active: true,
        must_change_password: true,
      },
    ];
    fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof Request
            ? input.url
            : String(input);
      const method = init?.method ?? "GET";

      if (url.includes("/api/config/scoring")) {
        return emptyJson({ source_weights: { reddit: 1 }, breadth_multipliers: { "1": 1 } });
      }
      if (url.includes("/api/topics/manage")) {
        return emptyJson({ items: [] });
      }
      if (url.includes("/api/config/search-queries")) {
        return emptyJson({ trend_categories: { Books: 1 }, genre_search_queries: ["romance books"] });
      }
      if (url.endsWith("/api/auth/users") && method === "GET") {
        return emptyJson({ items: users });
      }
      if (url.endsWith("/api/auth/users") && method === "POST") {
        const payload = JSON.parse(String(init?.body ?? "{}")) as {
          username: string;
          temporary_password: string;
          is_admin: boolean;
        };
        if (createUserError) {
          return Promise.resolve(
            new Response(JSON.stringify({ detail: createUserError }), {
              status: 422,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        const createdUser: TestUser = {
          id: users.length + 1,
          username: payload.username,
          is_admin: payload.is_admin,
          is_active: true,
          must_change_password: true,
        };
        users = [...users, createdUser];
        return emptyJson({ user: createdUser });
      }
      if (url.match(/\/api\/auth\/users\/\d+\/reset-password$/) && method === "POST") {
        return emptyJson({ user: users[1] });
      }
      if (url.match(/\/api\/auth\/users\/\d+\/deactivate$/) && method === "POST") {
        users = users.map((user) => (user.id === 2 ? { ...user, is_active: false } : user));
        return emptyJson({ user: users[1] });
      }

      return emptyJson({});
    });
    confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
  });

  afterEach(() => {
    fetchSpy.mockRestore();
    confirmSpy.mockRestore();
  });

  it("hides the admin users tab from non-admin accounts", async () => {
    render(<Settings {...({ authUser: nonAdminUser } as any)} />);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Scoring weights, topics, and categories" })).toBeTruthy();
    });

    expect(screen.queryByRole("button", { name: "Admin Users" })).toBeNull();
  });

  it("shows the admin users tab and loads existing users", async () => {
    render(<Settings {...({ authUser: adminUser } as any)} />);

    fireEvent.click(screen.getByRole("button", { name: "Admin Users" }));

    await waitFor(() => {
      expect(screen.getByText("teammate")).toBeTruthy();
      expect(screen.queryByTestId("user-row-1")).toBeNull();
      expect(fetchSpy).toHaveBeenCalledWith(
        "http://localhost:8000/api/auth/users",
        expect.objectContaining({ credentials: "include" }),
      );
    });
  });

  it("creates a user from the admin users tab", async () => {
    render(<Settings {...({ authUser: adminUser } as any)} />);

    fireEvent.click(screen.getByRole("button", { name: "Admin Users" }));
    await screen.findByText("teammate");

    fireEvent.change(screen.getByLabelText("Username"), {
      target: { value: "new-user" },
    });
    fireEvent.change(screen.getByLabelText("Temporary password"), {
      target: { value: "temp-pass-123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create user" }));

    await waitFor(() => {
      expect(screen.getByText("new-user")).toBeTruthy();
    });

    expect(fetchSpy).toHaveBeenCalledWith(
      "http://localhost:8000/api/auth/users",
      expect.objectContaining({
        body: JSON.stringify({
          username: "new-user",
          temporary_password: "temp-pass-123",
          is_admin: false,
        }),
        credentials: "include",
        method: "POST",
      }),
    );
  });

  it("shows create-user validation errors inline", async () => {
    createUserError = "Password must be at least 8 characters long";
    render(<Settings {...({ authUser: adminUser } as any)} />);

    fireEvent.click(screen.getByRole("button", { name: "Admin Users" }));
    await screen.findByText("teammate");

    fireEvent.change(screen.getByLabelText("Username"), {
      target: { value: "new-user" },
    });
    fireEvent.change(screen.getByLabelText("Temporary password"), {
      target: { value: "short" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create user" }));

    const createCard = screen.getByRole("heading", { name: "Create user" }).closest(".card") as HTMLElement;
    await waitFor(() => {
      expect(within(createCard).getByText("Password must be at least 8 characters long")).toBeTruthy();
    });
  });

  it("resets a user's password from the admin users tab", async () => {
    render(<Settings {...({ authUser: adminUser } as any)} />);

    fireEvent.click(screen.getByRole("button", { name: "Admin Users" }));
    const teammateRow = await screen.findByTestId("user-row-2");

    fireEvent.change(within(teammateRow).getByLabelText("New temporary password"), {
      target: { value: "replacement-pass-123" },
    });
    fireEvent.click(within(teammateRow).getByRole("button", { name: "Reset password" }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        "http://localhost:8000/api/auth/users/2/reset-password",
        expect.objectContaining({
          body: JSON.stringify({ temporary_password: "replacement-pass-123" }),
          credentials: "include",
          method: "POST",
        }),
      );
    });
  });

  it("deactivates a user from the admin users tab", async () => {
    render(<Settings {...({ authUser: adminUser } as any)} />);

    fireEvent.click(screen.getByRole("button", { name: "Admin Users" }));
    const teammateRow = await screen.findByTestId("user-row-2");

    fireEvent.click(within(teammateRow).getByRole("button", { name: "Deactivate user" }));

    await waitFor(() => {
      expect(screen.getByText("Inactive")).toBeTruthy();
      expect(fetchSpy).toHaveBeenCalledWith(
        "http://localhost:8000/api/auth/users/2/deactivate",
        expect.objectContaining({
          credentials: "include",
          method: "POST",
        }),
      );
    });
  });
});
