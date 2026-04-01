import { render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import LineChart from "./LineChart";

describe("LineChart", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders in the test environment without logging chart runtime errors", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});

    render(
      <LineChart
        labels={["2026-03-01", "2026-03-02"]}
        series={[
          {
            label: "Posts",
            data: [10, 12],
          },
        ]}
      />,
    );

    expect(consoleError).not.toHaveBeenCalled();
  });
});
