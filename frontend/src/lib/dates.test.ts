import { describe, expect, it, vi } from "vitest";

import { relativeDate } from "./dates";

describe("relativeDate", () => {
  it("supports ISO timestamps as well as date-only strings", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-03-15T12:00:00Z"));

    expect(relativeDate("2026-03-14T12:00:00+00:00")).toBe("1d ago");
    expect(relativeDate("2026-03-15")).toBe("today");
  });
});
