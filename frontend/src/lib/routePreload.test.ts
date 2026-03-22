import { describe, expect, it } from "vitest";

import { preloadRoute, resetPreloadedRoutes, wasRoutePreloaded } from "./routePreload";

describe("route preloading", () => {
  it("marks supported routes as preloaded", () => {
    resetPreloadedRoutes();

    preloadRoute("/kindle");

    expect(wasRoutePreloaded("/kindle")).toBe(true);
  });

  it("ignores unsupported routes", () => {
    resetPreloadedRoutes();

    preloadRoute("/not-a-route");

    expect(wasRoutePreloaded("/not-a-route")).toBe(false);
  });

  it("clears tracked routes on reset", () => {
    resetPreloadedRoutes();
    preloadRoute("/about-the-data");
    expect(wasRoutePreloaded("/about-the-data")).toBe(true);

    resetPreloadedRoutes();

    expect(wasRoutePreloaded("/about-the-data")).toBe(false);
  });
});
