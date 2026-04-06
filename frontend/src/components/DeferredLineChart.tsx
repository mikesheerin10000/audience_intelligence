import { lazy, Suspense } from "react";

import type { LineChartProps } from "./LineChart";

const loadLineChart = () => import("./LineChart");
const LazyLineChart = lazy(loadLineChart);

export function preloadLineChart() {
  void loadLineChart();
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
