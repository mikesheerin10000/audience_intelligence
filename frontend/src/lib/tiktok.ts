export function normalizeTikTokGroupIds(
  groupIds: Array<number | string> | null | undefined,
): number[] {
  const normalized: number[] = [];
  const seen = new Set<number>();

  for (const value of groupIds ?? []) {
    const parsed = Number(value);
    if (!Number.isFinite(parsed) || parsed <= 0 || seen.has(parsed)) continue;
    seen.add(parsed);
    normalized.push(parsed);
  }

  return normalized;
}

export function tiktokDiscoveryHref(
  bookTitle: string,
  groupIds: Array<number | string> | null | undefined,
): string {
  const params = new URLSearchParams();
  params.set("book_title", bookTitle);
  params.set("source", "inbox");
  params.set("view", "discoveries");
  normalizeTikTokGroupIds(groupIds).forEach((groupId) => {
    params.append("group_id", String(groupId));
  });
  return `/tiktok?${params.toString()}`;
}
