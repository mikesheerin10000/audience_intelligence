import { render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

describe("LineChart", () => {
  beforeEach(() => {
    vi.resetModules();
    vi.doUnmock("react-chartjs-2");
    vi.stubGlobal(
      "ResizeObserver",
      class ResizeObserver {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    );
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(
      function getContextMock(this: HTMLCanvasElement) {
        const canvas = this;
        return (
        ({
          canvas,
          save: vi.fn(),
          restore: vi.fn(),
          scale: vi.fn(),
          rotate: vi.fn(),
          translate: vi.fn(),
          clearRect: vi.fn(),
          fillRect: vi.fn(),
          strokeRect: vi.fn(),
          beginPath: vi.fn(),
          closePath: vi.fn(),
          moveTo: vi.fn(),
          lineTo: vi.fn(),
          bezierCurveTo: vi.fn(),
          quadraticCurveTo: vi.fn(),
          arc: vi.fn(),
          rect: vi.fn(),
          clip: vi.fn(),
          fill: vi.fn(),
          stroke: vi.fn(),
          setLineDash: vi.fn(),
          resetTransform: vi.fn(),
          measureText: vi.fn(() => ({ width: 24 })),
          fillText: vi.fn(),
          strokeText: vi.fn(),
          setTransform: vi.fn(),
          createLinearGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
          createRadialGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
        }) as unknown as CanvasRenderingContext2D
        );
      },
    );
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders in the test environment without logging chart runtime errors", async () => {
    const { default: LineChart } = await import("./LineChart");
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
