"""What every chunker returns, and how a chunk's place in the outline is written."""

from __future__ import annotations

from dataclasses import dataclass

SECTION_SEP = " › "  # "Điều 8. Các hành vi bị nghiêm cấm › Khoản 8"


@dataclass(frozen=True)
class Piece:
    """A chunk before it gets ids. Pieces with the same ``parent_key`` share one parent."""

    text: str
    page: int | None
    section: str = ""
    parent_key: str | None = None
    parent_text: str = ""
    parent_section: str = ""  # the section the parent covers: ``section`` without the item
