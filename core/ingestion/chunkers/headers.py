"""R2 contextual headers: the document's title and a chunk's heading path, embedded with the chunk (SDD 5.5)."""

from __future__ import annotations

import re
from collections.abc import Callable

from core.ingestion.chunkers.base import SECTION_SEP

# The number a header keeps whole: "Khoản 7, 8", "ĐIỀU 1: ", "2.1 ", "IV ".
_SECTION_NUMBER = re.compile(r"(?:(?:phần|chương|tiểu mục|mục|điều|khoản|phụ lục)\s+)?"
                             r"(?:\d+(?:\.\d+)*|[IVXLC]+)\b(?:,\s*\d+(?:\.\d+)*)*[.:]?\s*", re.IGNORECASE)


def context_header(title: str, number: str, section: str, count_tokens: Callable[[str], int],
                   max_tokens: int) -> str:
    """R2 contextual header, embedded with the chunk (SDD 5.5):
    "[Luật đầu tư (24/2026/QH16) › Chương I. Quy định chung › Điều 2. Điều khoản thi hành › Khoản 1]".
    Over ``max_tokens`` the longest of the document title and the section names loses its last
    word, in turn, so each keeps its first words; the document number and the heading numbers
    (Chương I, Điều 2, Khoản 1, 2.1) always stay. Empty when there is nothing to name."""
    names = [title.split()] + [_split_heading(p)[1].split() for p in section.split(SECTION_SEP) if section]
    prefixes = [""] + [_split_heading(p)[0] for p in section.split(SECTION_SEP) if section]
    full = [len(n) for n in names]
    least = [1] + [0 if p else 1 for p in prefixes[1:]]  # an unnumbered name keeps a word

    def render() -> str:
        parts = []
        for i, (prefix, words) in enumerate(zip(prefixes, names)):
            part = (prefix + " ".join(words) if words else prefix.rstrip(". :")) + ("…" if len(words) < full[i] else "")
            if i == 0:
                part = f"{part} ({number})" if part and number else part or number
            parts.append(part)
        path = SECTION_SEP.join(p for p in parts if p)
        return f"[{path}]" if path else ""

    header = render()
    while count_tokens(header) > max_tokens:
        longest = max((i for i in range(len(names)) if len(names[i]) > least[i]), key=lambda i: len(names[i]), default=None)
        if longest is None:
            break
        names[longest].pop()
        header = render()
    return header


def _split_heading(part: str) -> tuple[str, str]:
    """A section part as (prefix kept whole, name that may be shortened): "Điều 2. Hiệu lực"
    → ("Điều 2. ", "Hiệu lực"); "2.1 Doanh thu" → ("2.1 ", "Doanh thu"); "Khoản 1" → ("Khoản 1", "")."""
    head, dot, name = part.partition(". ")
    if dot:
        return head + dot, name
    m = _SECTION_NUMBER.match(part)
    return (part[: m.end()], part[m.end() :]) if m else ("", part)
