"""Data passed between pipeline stages."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class PageText:
    """Text of one page; ``page`` is 1-based, or None for formats without pages (DOCX)."""

    page: int | None
    text: str


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    version_id: str  # the indexed file: the first 32 hex digits of its SHA-256
    source: str  # original file name, shown in citations
    page: int | None
    index: int  # position of the chunk within its document
    text: str
    section: str = ""  # heading path in the document's outline, e.g. "Chương II › Điều 8. … › Khoản 8" (structured chunking)
    parent_id: str | None = None  # children of one parent share it (structured chunking)
    parent_text: str = ""  # the parent's text, stored with each child
    document_id: str = ""  # the document the version belongs to; one version per document here
    title: str = ""  # the document's title, read from its opening (contextual headers)
    doc_number: str = ""  # the document's number, e.g. "389/2026/NĐ-CP" (contextual headers)
    header: str = ""  # contextual header, embedded with the text; text itself stays verbatim
    parent_section: str = ""  # the section the parent covers: ``section`` without the item (structured chunking)
    tenant_id: str = ""  # the organisation that owns the document; "" for the single-user CLI and the evals


@dataclass(frozen=True)
class SparseVector:
    """Term weights for keyword matching (hybrid search)."""

    indices: list[int]  # term ids: hashed tokens (BM25) or tokenizer ids (bge-m3)
    values: list[float]


@dataclass(frozen=True)
class RetrievedChunk:
    chunk: Chunk
    score: float


@dataclass(frozen=True)
class Citation:
    label: str  # "S1", "S2", ... as written in the answer
    chunk: Chunk


@dataclass(frozen=True)
class Answer:
    text: str
    citations: list[Citation]
    sources: list[RetrievedChunk]  # everything the LLM was shown, in label order
    timings: dict[str, float] = field(default_factory=dict)  # stage -> seconds
    tokens: dict[str, int] = field(default_factory=dict)  # input_tokens, output_tokens
    timed_out: bool = False  # the LLM was stopped at its time limit; text is incomplete
    retrieved: list[RetrievedChunk] = field(default_factory=list)  # search hits by rank, before assembly
    trace: dict = field(default_factory=dict)  # what an agent decided on the way to the answer (JSON values only)


@dataclass(frozen=True)
class DocumentRecord:
    version_id: str
    source: str
    stored_path: str
    n_chunks: int
    ingested_at: str  # ISO 8601, UTC
