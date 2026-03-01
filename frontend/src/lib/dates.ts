export function relativeDate(dateStr: string | null | undefined): string {
  if (!dateStr) return "";
  const now = new Date();
  const d = new Date(dateStr + "T00:00:00");
  const diffMs = now.getTime() - d.getTime();
  const days = Math.floor(diffMs / 86400000);
  if (days < 0) return dateStr;
  if (days === 0) return "today";
  if (days === 1) return "1d ago";
  if (days < 30) return `${days}d ago`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months}mo ago`;
  const years = Math.floor(months / 12);
  return `${years}y ago`;
}
