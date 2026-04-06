import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(() => {
  vi.resetModules();
  vi.restoreAllMocks();
});

describe("DeferredLineChart preload", () => {
  it("reuses the same preload promise across repeated warmups", async () => {
    vi.doMock("./LineChart", () => ({
      default: () => <div>Lazy chart module</div>,
    }));
    const { preloadLineChart } = await import("./DeferredLineChart");

    const firstPreload = preloadLineChart();
    const secondPreload = preloadLineChart();

    expect(firstPreload).toBeInstanceOf(Promise);
    expect(secondPreload).toBe(firstPreload);
    await firstPreload;
  });
});
