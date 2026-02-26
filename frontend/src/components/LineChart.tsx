import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Tooltip,
  Legend,
  TimeScale,
} from "chart.js";
import { Line } from "react-chartjs-2";

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Tooltip, Legend, TimeScale);

export type LineSeries = {
  label: string;
  data: (number | null)[];
  borderColor?: string;
  backgroundColor?: string;
  tension?: number;
};

type LineChartProps = {
  labels: string[];
  series: LineSeries[];
  height?: number;
  yReverse?: boolean;
  yLog?: boolean;
};

export default function LineChart({ labels, series, height = 260, yReverse, yLog }: LineChartProps) {
  const data = {
    labels,
    datasets: series.map((s) => ({
      ...s,
      fill: false,
      borderWidth: 2,
      pointRadius: 2,
      tension: s.tension ?? 0.3,
    })),
  };

  const options = {
    responsive: true,
    maintainAspectRatio: false,
    scales: {
      x: {
        ticks: {
          maxTicksLimit: 6,
        },
        grid: {
          color: "rgba(0,0,0,0.04)",
        },
      },
      y: {
        reverse: Boolean(yReverse),
        type: yLog ? "logarithmic" : "linear",
        grid: {
          color: "rgba(0,0,0,0.04)",
        },
      },
    },
    plugins: {
      legend: {
        display: series.length > 1,
        position: "top" as const,
      },
    },
  };

  return (
    <div style={{ height }}>
      <Line data={data} options={options} />
    </div>
  );
}
