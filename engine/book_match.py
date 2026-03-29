from __future__ import annotations

import re


def normalize_match_text(value: str | None) -> str:
    tokens = re.findall(r"[^\W_]+", (value or "").casefold(), flags=re.UNICODE)
    return " ".join(tokens)


def strip_title_suffixes(title: str | None) -> str:
    cleaned = re.sub(r"\s*\([^)]*\)\s*$", "", (title or "")).strip()
    return cleaned.split(":", 1)[0].strip()


def build_book_query_candidates(
    title: str | None, author: str | None = None
) -> list[str]:
    full_title = (title or "").strip()
    base_title = strip_title_suffixes(full_title)
    author_value = (author or "").strip()

    candidates: list[str] = []
    if author_value:
        if full_title:
            candidates.append(f"{full_title} {author_value}")
        if base_title:
            candidates.append(f"{base_title} {author_value}")
    if full_title:
        candidates.append(full_title)
    if base_title:
        candidates.append(base_title)

    deduped: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate and candidate not in seen:
            deduped.append(candidate)
            seen.add(candidate)
    return deduped
