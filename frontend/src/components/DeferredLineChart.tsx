import { lazy, Suspense } from "react";

import type { LineChartProps } from "./LineChart";

const loadLineChart = () => import("./LineChart");
const LazyLineChart = lazy(loadLineChart);
let lineChartPreloadPromise: ReturnType<typeof loadLineChart> | null = null;

export function preloadLineChart() {
  if (!lineChartPreloadPromise) {
    lineChartPreloadPromise = loadLineChart().catch((error) => {
      lineChartPreloadPromise = null;
      throw error;
    });
  }
  return lineChartPreloadPromise;
}

export default function DeferredLineChart(props: LineChartProps) {
  return (
    <Suspense
      fallback={
        <div
          className="muted"
          style={{ height: props.height ?? 260, display: "grid", placeItems: "center" }}
        >
          Loading chart...
        </div>
      }
    >
      <LazyLineChart {...props} />
    </Suspense>
  );
}
