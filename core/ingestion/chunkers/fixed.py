"""R0 chunking: fixed-size token windows (SAD Table 6.5)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from core.ingestion.chunkers.base import Piece

if TYPE_CHECKING:
    from tokenizers import Tokenizer

    from core.models import PageText


def split_fixed(text: str, tokenizer: Tokenizer, chunk_size: int, overlap: int) -> list[str]:
    """Split ``text`` into windows of ``chunk_size`` tokens, consecutive windows sharing
    ``overlap`` tokens. Chunks are slices of the original text, so citations quote the
    source verbatim."""
    if not 0 <= overlap < chunk_size:
        raise ValueError(f"need 0 <= overlap < chunk_size, got {overlap=} {chunk_size=}")

    offsets = tokenizer.encode(text, add_special_tokens=False).offsets
    step = chunk_size - overlap
    chunks = []
    for start in range(0, len(offsets), step):
        window = offsets[start : start + chunk_size]
        chunks.append(text[window[0][0] : window[-1][1]].strip())
        if start + chunk_size >= len(offsets):
            break
    return chunks


def split_pages_fixed(pages: list[PageText], tokenizer: Tokenizer, chunk_size: int, overlap: int) -> list[Piece]:
    """R0: fixed windows per page, so every chunk cites exactly one page."""
    return [Piece(text, page.page) for page in pages for text in split_fixed(page.text, tokenizer, chunk_size, overlap)]
