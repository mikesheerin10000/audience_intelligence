import CorroborationSection from "./CorroborationSection";

export default function AlertCorroborationSection({
  corroboration,
  hiddenSources,
}: {
  corroboration?: Record<string, unknown> | null;
  hiddenSources?: string[];
}) {
  return (
    <CorroborationSection
      corroboration={corroboration}
      hiddenSources={hiddenSources}
    />
  );
}
