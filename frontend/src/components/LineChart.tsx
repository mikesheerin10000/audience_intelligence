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

export type LineChartProps = {
  labels: string[];
  series: LineSeries[];
  height?: number;
  yReverse?: boolean;
  yLog?: boolean;
  yLabel?: string;
  formatValue?: (v: number) => string;
};

export default function LineChart({ labels, series, height = 260, yReverse, yLog, yLabel, formatValue }: LineChartProps) {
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

  const fmtTick = useMemo(() => {
    if (formatValue) return formatValue;
    return (v: number) => {
      if (Math.abs(v) >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
      if (Math.abs(v) >= 1_000) return `${(v / 1_000).toFixed(1)}K`;
      if (Number.isInteger(v)) return v.toLocaleString();
      const abs = Math.abs(v);
      if (abs < 0.01) return v.toPrecision(2);
      if (abs < 1) return v.toLocaleString(undefined, { maximumFractionDigits: 3 });
      return v.toLocaleString(undefined, { maximumFractionDigits: 2 });
    };
  }, [formatValue]);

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
        title: yLabel ? {
          display: true,
          text: yLabel,
          color: tickColor,
          font: { size: 11 },
        } : undefined,
        ticks: {
          color: tickColor,
          ...(canLog ? {} : {
            callback: (_value: unknown, index: number, ticks: unknown[]) => {
              const v = (ticks[index] as { value: number }).value;
              return fmtTick(v);
            },
          }),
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
      tooltip: {
        callbacks: {
          label: (ctx: { dataset: { label?: string }; parsed: { y: number | null } }) => {
            const label = ctx.dataset.label ?? "";
            const raw = ctx.parsed.y;
            if (raw === null || raw === undefined) return label;
            return `${label}: ${fmtTick(raw)}`;
          },
        },
      },
    },
  }), [yReverse, canLog, series.length, gridColor, tickColor, yLabel, fmtTick]);

  return (
    <div style={{ height }}>
      <Line data={data} options={options} />
    </div>
  );
}
