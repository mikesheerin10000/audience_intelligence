import { SerpapiOrganicDetails } from "./CorroborationDetails";

export default function AlertCorroborationSection({
  data,
}: {
  data?: Record<string, unknown> | null;
}) {
  if (!data) return null;

  return (
    <details>
      <summary style={{ cursor: "pointer", fontWeight: 600 }}>
        Google Search Evidence
      </summary>
      <div style={{ marginTop: "0.4rem" }}>
        <div className="card inner" style={{ padding: "0.4rem 0.6rem" }}>
          <strong style={{ fontSize: "0.8rem" }}>Google Search</strong>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginTop: "0.2rem", fontSize: "0.8rem" }}>
            <SerpapiOrganicDetails data={data} />
          </div>
        </div>
      </div>
    </details>
  );
}
