export function relativeDate(dateStr: string | null | undefined): string {
  if (!dateStr) return "";
  const dayMatch = dateStr.match(/^(\d{4}-\d{2}-\d{2})/);
  const now = new Date();
  const d = new Date(dayMatch ? `${dayMatch[1]}T00:00:00` : dateStr);
  if (Number.isNaN(d.getTime())) return dateStr;
  const diffMs = now.getTime() - d.getTime();
  const days = Math.floor(diffMs / 86400000);
  if (days < 0) return dayMatch?.[1] ?? dateStr;
  if (days === 0) return "today";
  if (days === 1) return "1d ago";
  if (days < 30) return `${days}d ago`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months}mo ago`;
  const years = Math.floor(months / 12);
  return `${years}y ago`;
}
