"""Answer prompt with [S#]-labelled sources, and mapping labels back to chunks (SAD 6.7–6.8)."""

import re
from collections.abc import Mapping

from core.ingestion.metadata import document_label
from core.models import Chunk, Citation, RetrievedChunk

NOT_FOUND = "Không tìm thấy thông tin này trong tài liệu đã nạp."

# Chosen by the `prompt` setting. v2 adds rules against the answer errors found in the R4 run:
# items listed for a range they only partly match, answers longer than asked, documents named
# by their file name, whole questions refused when the sources answer part of them.
SYSTEM_PROMPTS = {
    "v1": f"""You answer questions about the user's documents using only the numbered sources provided.
- Use only information in the sources [S1]...[Sn]. Never use outside knowledge.
- End every sentence that uses information from a source with its label, e.g. [S1] or [S1][S3].
- If the sources do not contain the answer, reply exactly: {NOT_FOUND}
- Answer in the language of the question.""",
    "v2": f"""You answer questions about the user's documents using only the numbered sources provided.
- Use only information in the sources [S1]...[Sn]. Never use outside knowledge.
- End every sentence that uses information from a source with its label, e.g. [S1] or [S1][S3].
- Reply exactly "{NOT_FOUND}" only when the sources contain nothing that answers the question.
  If they answer part of it, answer that part and say which part is missing.
- Answer only what the question asks. Give the direct answer first, then only the details needed to support it.
- When the question asks which items meet a condition (an amount, range, date, duration, party or status),
  include an item only if the source states that same condition for that item, directly or through the
  heading or lead-in sentence of the list it belongs to. A partial match does not count: a range that shares
  only one end, a different amount, or a condition stated for a neighbouring item. List every item that meets
  the condition, and nothing else.
- Copy numbers, amounts, dates and names exactly as the source writes them.
- Name a document by the title or number written in the source text; use the file name only when the text gives none.
- Say where the answer is (section, article, clause or page), as the source shows it.
- Answer in the language of the question.""",
}
# v3: v2 without "direct answer first", which made the model commit to a conclusion before matching
# it to the sources (wrong licence class, wrong threshold), and cut details the question needed.
SYSTEM_PROMPTS["v3"] = SYSTEM_PROMPTS["v2"].replace(
    "- Answer only what the question asks. Give the direct answer first, then only the details needed to support it.",
    """- Answer only what the question asks, with only the details needed to support the answer.
- When the answer depends on matching the question to the sources (which item, category, threshold, range
  or condition applies), reason before you conclude: first quote the source words that match, with their
  label, then state the conclusion that follows from them. Put the conclusion last.""",
)

# "[S1]" or "[S1, S3]"
_LABEL_GROUP = re.compile(r"\[(S\d+(?:\s*,\s*S\d+)*)\]")


def build_messages(question: str, sources: list[RetrievedChunk],
                   system_prompt: str = SYSTEM_PROMPTS["v1"], note: str = "") -> list[tuple[str, str]]:
    """``note`` follows the question: what an agent tells the model when it has an answer rewritten."""
    evidence = "\n\n".join(
        f"[S{i}] {source_name(s.chunk)}\n{s.chunk.text}" for i, s in enumerate(sources, start=1)
    )
    return [("system", system_prompt), ("human", f"Sources:\n\n{evidence}\n\nQuestion: {question}{note}")]


def extract_citations(answer: str, sources: list[RetrievedChunk]) -> list[Citation]:
    """Sources cited in ``answer``, in order of first appearance.
    Labels that match no source are dropped (SAD Table 5.10)."""
    numbers: list[int] = []
    for group in _LABEL_GROUP.finditer(answer):
        for label in group.group(1).split(","):
            n = int(label.strip()[1:])
            if 1 <= n <= len(sources) and n not in numbers:
                numbers.append(n)
    return [Citation(label=f"S{n}", chunk=sources[n - 1].chunk) for n in numbers]


def replace_citations(answer: str, names: Mapping[str, str]) -> str:
    """``answer`` with "[S1, S3]" replaced by the names of those sources; labels of no source disappear."""
    return _LABEL_GROUP.sub(lambda group: "; ".join(
        dict.fromkeys(names[label] for label in re.findall(r"S\d+", group[0]) if label in names)), answer)


def source_name(chunk: Chunk) -> str:
    """'contract.pdf · Điều 5. Phạt vi phạm › Khoản 1 · page 6' (SAD 6.7); from R2 the document's
    title and number replace the file name (SDD 6.7)."""
    page = None if chunk.page is None else f"page {chunk.page}"
    document = document_label(chunk.title, chunk.doc_number) or chunk.source
    return " · ".join(part for part in (document, chunk.section, page) if part)
