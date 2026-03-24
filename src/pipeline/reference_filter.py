from __future__ import annotations

import re


REFERENCE_PATTERNS = (
    re.compile(r"\bet al\.", re.IGNORECASE),
    re.compile(r"\bdoi\b", re.IGNORECASE),
    re.compile(r"\[\d+(?:,\s*\d+)*\]"),
    re.compile(r"\(\d{4}[a-z]?\)"),
)


def has_reference_like_pattern(text: str | None) -> bool:
    candidate = (text or "").strip()
    if not candidate:
        return False
    hits = sum(1 for pattern in REFERENCE_PATTERNS if pattern.search(candidate))
    return hits >= 2 or candidate.lower().startswith("references")


def is_reference_block(section: str | None, text: str | None) -> bool:
    if (section or "").strip().lower() == "references":
        return True
    return has_reference_like_pattern(text)


def filter_reference_candidates(chunks: list) -> list:
    return [chunk for chunk in chunks if not getattr(chunk, "is_reference", False)]
