export default function ScoreBar({ score }: { score: number | null }) {
  if (score === null) return <span className="muted">--</span>;
  const width = Math.min(100, Math.max(0, score));
  let colorVar = "--score-none";
  if (score >= 70) colorVar = "--score-high";
  else if (score >= 50) colorVar = "--score-mid-high";
  else if (score >= 25) colorVar = "--score-mid";
  else if (score >= 10) colorVar = "--score-low";
  return (
    <div
      className="score-meter"
      role="meter"
      aria-valuenow={score}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={`Composite score: ${score.toFixed(0)} out of 100`}
    >
      <div className="score-meter-track">
        <div
          className="score-meter-fill"
          style={{ width: `${width}%`, background: `var(${colorVar})` }}
        />
      </div>
      <span className="score-meter-label">{score.toFixed(0)}</span>
    </div>
  );
}
