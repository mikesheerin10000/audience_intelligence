import { useMemo } from "react";
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  LogarithmicScale,
  PointElement,
  LineElement,
  Tooltip,
  Legend,
  TimeScale,
} from "chart.js";
import { Line } from "react-chartjs-2";
import { useTheme } from "../hooks/useTheme";

ChartJS.register(CategoryScale, LinearScale, LogarithmicScale, PointElement, LineElement, Tooltip, Legend, TimeScale);

export type LineSeries = {
  label: string;
  data: (number | null)[];
  borderColor?: string;
  backgroundColor?: string;
  tension?: number;
  pointRadius?: number;
  borderDash?: number[];
};

type LineChartProps = {
  labels: string[];
  series: LineSeries[];
  height?: number;
  yReverse?: boolean;
  yLog?: boolean;
};

export default function LineChart({ labels, series, height = 260, yReverse, yLog }: LineChartProps) {
  const theme = useTheme();
  const gridColor = theme === "dark" ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.04)";
  const tickColor = theme === "dark" ? "#8b8f96" : "#61656b";

  const cleanedSeries = useMemo(() => series.map((s) => ({
    ...s,
    data: s.data.map((val) => {
      if (val === null || val === undefined) return null;
      const num = Number(val);
      return Number.isFinite(num) ? num : null;
    }),
  })), [series]);

  const canLog =
    Boolean(yLog) &&
    cleanedSeries.every((s) => s.data.every((val) => val === null || (typeof val === "number" && val > 0)));

  const data = useMemo(() => ({
    labels,
    datasets: cleanedSeries.map((s) => ({
      ...s,
      fill: false,
      borderWidth: 2,
      pointRadius: s.pointRadius ?? 2,
      tension: s.tension ?? 0.3,
    })),
  }), [labels, cleanedSeries]);

  const options = useMemo(() => ({
    responsive: true,
    maintainAspectRatio: false,
    scales: {
      x: {
        ticks: {
          maxTicksLimit: 6,
          color: tickColor,
        },
        grid: {
          color: gridColor,
        },
      },
      y: {
        reverse: Boolean(yReverse),
        type: canLog ? "logarithmic" as const : "linear" as const,
        ticks: {
          color: tickColor,
        },
        grid: {
          color: gridColor,
        },
      },
    },
    plugins: {
      legend: {
        display: series.length > 1,
        position: "top" as const,
        labels: { color: tickColor },
      },
    },
  }), [yReverse, canLog, series.length, gridColor, tickColor]);

  return (
    <div style={{ height }}>
      <Line data={data} options={options} />
    </div>
  );
}
