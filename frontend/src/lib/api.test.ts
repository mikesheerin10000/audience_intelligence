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

  it("preserves short plain-text error", async () => {
    fetchSpy.mockReturnValue(textResponse("Validation error: bad input", 422));
    await expect(getJson("/api/test")).rejects.toThrow(
      "Validation error: bad input",
    );
  });

  it("falls back when body is empty", async () => {
    fetchSpy.mockReturnValue(textResponse("", 500));
    await expect(getJson("/api/test")).rejects.toThrow("Request failed (500)");
  });

  it("extracts detail from FastAPI JSON error body", async () => {
    fetchSpy.mockReturnValue(
      textResponse(JSON.stringify({ detail: "Title required" }), 422),
    );
    await expect(getJson("/api/test")).rejects.toThrow("Title required");
  });

  it("extracts detail from generic 500 JSON body", async () => {
    fetchSpy.mockReturnValue(
      textResponse(
        JSON.stringify({ detail: "An internal error occurred." }),
        500,
      ),
    );
    await expect(getJson("/api/test")).rejects.toThrow(
      "An internal error occurred.",
    );
  });

  it("truncates long detail field", async () => {
    const longDetail = "d".repeat(500);
    fetchSpy.mockReturnValue(
      textResponse(JSON.stringify({ detail: longDetail }), 422),
    );
    try {
      await getJson("/api/test");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      expect((err as ApiError).message.length).toBeLessThanOrEqual(300);
    }
  });

  it("extracts msg fields from Pydantic array-shaped detail", async () => {
    const pydanticBody = {
      detail: [
        { loc: ["body", "title"], msg: "Field required", type: "missing" },
        { loc: ["body", "status"], msg: "Invalid value", type: "value_error" },
      ],
    };
    fetchSpy.mockReturnValue(
      textResponse(JSON.stringify(pydanticBody), 422),
    );
    await expect(getJson("/api/test")).rejects.toThrow(
      "Field required; Invalid value",
    );
  });

  it("handles single-item Pydantic validation array", async () => {
    const body = {
      detail: [{ loc: ["query", "limit"], msg: "Input should be >= 1", type: "greater_than_equal" }],
    };
    fetchSpy.mockReturnValue(textResponse(JSON.stringify(body), 422));
    await expect(getJson("/api/test")).rejects.toThrow("Input should be >= 1");
  });

  it("falls through on empty detail array", async () => {
    fetchSpy.mockReturnValue(
      textResponse(JSON.stringify({ detail: [] }), 422),
    );
    // Empty array has no msg fields, falls through to raw text
    await expect(getJson("/api/test")).rejects.toThrow('{"detail":[]}');
  });

  it("falls through on JSON without detail field", async () => {
    fetchSpy.mockReturnValue(
      textResponse(JSON.stringify({ error: "something" }), 400),
    );
    await expect(getJson("/api/test")).rejects.toThrow('{"error":"something"}');
  });

  it("falls through on malformed JSON", async () => {
    fetchSpy.mockReturnValue(textResponse("{bad json", 500));
    await expect(getJson("/api/test")).rejects.toThrow("{bad json");
  });
});

describe("cache invalidation on mutations", () => {
  it("postJson clears entire cache so cross-page data stays fresh", async () => {
    fetchSpy.mockImplementation(() => jsonResponse({ ok: true }));

    await getJson("/api/alerts?status=new");
    await getJson("/api/dashboard/summary");
    expect(fetchSpy).toHaveBeenCalledTimes(2);

    // Mutation via postJson
    await postJson("/api/alerts/123/status", { status: "dismissed" });

    // Both cached entries should be invalidated
    await getJson("/api/alerts?status=new");
    await getJson("/api/dashboard/summary");

    // 2 initial + 1 post + 2 re-fetches = 5
    expect(fetchSpy).toHaveBeenCalledTimes(5);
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

  it("invalidateCache(prefix) only clears matching keys", async () => {
    fetchSpy.mockImplementation(() => jsonResponse({ ok: true }));
    await getJson("/api/alerts?status=new");
    await getJson("/api/dashboard/summary");
    expect(fetchSpy).toHaveBeenCalledTimes(2);

    invalidateCache("/api/alerts");

    await getJson("/api/alerts?status=new"); // re-fetched
    await getJson("/api/dashboard/summary"); // still cached
    expect(fetchSpy).toHaveBeenCalledTimes(3);
  });
});

describe("request credentials", () => {
  it("includes cookies on json requests", async () => {
    fetchSpy.mockImplementation(() => jsonResponse({ ok: true }));

    await getJson("/api/auth/me");

    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringContaining("/api/auth/me"),
      expect.objectContaining({ credentials: "include" }),
    );
  });
});
