import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, it, expect, beforeAll, afterAll, vi } from "vitest";
import App from "./App";

const emptyJson = (body: unknown = {}) =>
  Promise.resolve(new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  }));

let fetchSpy: ReturnType<typeof vi.spyOn>;

beforeAll(() => {
  fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
    if (url.includes("/api/kindle/categories")) return emptyJson({ items: [] });
    if (url.includes("/api/alerts/counts")) return emptyJson({});
    if (url.includes("/api/alerts")) return emptyJson({ items: [] });
    if (url.includes("/api/watchlist/topics")) return emptyJson({ items: [] });
    return emptyJson({});
  });
});

afterAll(() => {
  fetchSpy.mockRestore();
});

function renderAt(path: string) {
  let currentPath = path;
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
      <LocationSpy onChange={(p) => { currentPath = p; }} />
    </MemoryRouter>
  );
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
  it("/ renders the Home page", () => {
    renderAt("/");
    expect(screen.getByRole("heading", { name: "Dashboard" })).toBeTruthy();
  });

  it("/kindle renders the Kindle page", () => {
    renderAt("/kindle");
    expect(screen.getByText("Kindle signals first")).toBeTruthy();
  });

  it("/topics redirects to /kindle", () => {
    const loc = renderAt("/topics");
    expect(loc.path).toBe("/kindle");
    expect(screen.getByText("Kindle signals first")).toBeTruthy();
  });
});
