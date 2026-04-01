import { vi } from "vitest";
import { createElement } from "react";

vi.mock("react-chartjs-2", () => ({
  Line: ({ data }: { data?: { labels?: unknown[] } }) => (
    createElement("div", {
      "data-testid": "mock-line-chart",
      "data-label-count": Array.isArray(data?.labels) ? data.labels.length : 0,
    })
  ),
}));
