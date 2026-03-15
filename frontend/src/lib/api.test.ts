import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { getJson, postJson, invalidateCache, ApiError } from "./api";

let fetchSpy: ReturnType<typeof vi.spyOn>;

function jsonResponse(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

function textResponse(text: string, status: number) {
  return Promise.resolve(new Response(text, { status }));
}

beforeEach(() => {
  invalidateCache();
  fetchSpy = vi.spyOn(globalThis, "fetch");
});

afterEach(() => {
  fetchSpy.mockRestore();
});

describe("error message sanitization", () => {
  it("strips HTML error pages", async () => {
    fetchSpy.mockReturnValue(
      textResponse("<!DOCTYPE html><html><body>Not Found</body></html>", 404),
    );
    await expect(getJson("/api/test")).rejects.toThrow("Request failed (404)");
  });

  it("truncates long error messages", async () => {
    const longMsg = "x".repeat(500);
    fetchSpy.mockReturnValue(textResponse(longMsg, 500));
    try {
      await getJson("/api/test");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      expect((err as ApiError).message.length).toBeLessThanOrEqual(300);
    }
  });

  it("preserves short JSON error text", async () => {
    fetchSpy.mockReturnValue(textResponse("Validation error: bad input", 422));
    await expect(getJson("/api/test")).rejects.toThrow(
      "Validation error: bad input",
    );
  });

  it("falls back when body is empty", async () => {
    fetchSpy.mockReturnValue(textResponse("", 500));
    await expect(getJson("/api/test")).rejects.toThrow("Request failed (500)");
  });
});

describe("targeted cache invalidation on mutations", () => {
  it("postJson only invalidates the relevant path prefix", async () => {
    fetchSpy.mockImplementation(() => jsonResponse({ ok: true }));

    await getJson("/api/alerts?status=new");
    await getJson("/api/dashboard/summary");

    expect(fetchSpy).toHaveBeenCalledTimes(2);

    fetchSpy.mockImplementation(() => jsonResponse({ ok: true }));
    await postJson("/api/alerts/123/status", { status: "dismissed" });

    // alerts cache should be invalidated, dashboard should still be cached
    fetchSpy.mockImplementation(() => jsonResponse({ ok: true }));
    await getJson("/api/alerts?status=new");
    await getJson("/api/dashboard/summary");

    // alerts needed a re-fetch (invalidated), dashboard was still cached
    // Total: 2 initial + 1 post + 1 alerts re-fetch + 0 dashboard = 4
    expect(fetchSpy).toHaveBeenCalledTimes(4);
  });

  it("invalidateCache() with no args clears everything", async () => {
    fetchSpy.mockImplementation(() => jsonResponse({ ok: true }));
    await getJson("/api/alerts?status=new");
    await getJson("/api/dashboard/summary");
    expect(fetchSpy).toHaveBeenCalledTimes(2);

    invalidateCache();

    await getJson("/api/alerts?status=new");
    await getJson("/api/dashboard/summary");
    expect(fetchSpy).toHaveBeenCalledTimes(4);
  });
});
