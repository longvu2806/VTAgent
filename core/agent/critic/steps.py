"""What the critic's nodes compute: what each model call is shown, and how passages are counted and merged.
No model calls here."""

from __future__ import annotations

import re

from core.agent.critic.prompts import REWRITE_NOTE, Step
from core.generation.prompting import replace_citations, source_name
from core.models import Answer, RetrievedChunk

STEP_REF = re.compile(r"#(E\d+)", re.IGNORECASE)
NO_PASSAGES = "(no passages found)"


def valid(numbers: list[int], sources: list[RetrievedChunk]) -> list[int]:
    """A number without a source is something the model made up."""
    return [n for n in dict.fromkeys(numbers) if 1 <= n <= len(sources)]


def numbered(sources: list[RetrievedChunk]) -> str:
    return "\n\n".join(f"[{n}] {source_name(s.chunk)}\n{s.chunk.text}" for n, s in enumerate(sources, 1))


def case(question: str, draft: Answer) -> str:
    """What the critic reads: everything the draft was written from. Tessera cuts the sources the draft does not
    cite to 400 characters; that hides the very passage a wrong draft overlooked."""
    return (f"Question: {question}\n\nDraft answer:\n---\n{draft.text}\n---\n\n"
            f"Passages, cited in the draft as [S1], [S2]...:\n\n{numbered(draft.sources) or NO_PASSAGES}")


def assignment(question: str, known: list[RetrievedChunk], gaps: list[str], reason: str) -> str:
    """What the planner reads: what is missing, and only the names of what was found."""
    names = "\n".join(f"- {source_name(s.chunk)}: {' '.join(s.chunk.text.split())[:160]}" for s in known[:8])
    missing = "\n".join(f"- {gap}" for gap in gaps)
    return (f"Question: {question}\n\nAlready found:\n{names or NO_PASSAGES}\n\nSearches already run:\n- {question}\n\n"
            f"Still missing:\n{missing}\n{reason}\n\nPlan the searches for what is missing.")


def note(draft: Answer, gaps: list[str], reason: str, values: list[str]) -> str:
    finding = [f"- {reason}", *(f"- no source covered: {gap}" for gap in gaps)]
    if values:
        finding += ["Found since by searching again:", *(f"- {value}" for value in values)]
    names = {f"S{n}": f"«{source_name(s.chunk)}»" for n, s in enumerate(draft.sources, 1)}
    return REWRITE_NOTE.format(draft=replace_citations(draft.text, names), finding="\n".join(finding))


def step_id(step: Step) -> str:
    return step.id.upper().lstrip("#")


def refs(step: Step) -> list[str]:
    return [r.upper() for r in STEP_REF.findall(step.query)]


def needed(steps: list[Step]) -> list[Step]:
    """The plan without the extracts no later search uses: the answer is written from the passages themselves."""
    used: set[str] = set()
    for step in reversed(steps):
        if step.tool == "retrieve" or step_id(step) in used:
            used.update(refs(step))
    return [s for s in steps if s.tool == "retrieve" or step_id(s) in used]


def merged(sources: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Without repeats, first found first. A section already there as a whole takes in its own passages."""
    whole = {s.chunk.parent_id for s in sources if is_section(s)}
    kept: dict[str, RetrievedChunk] = {}
    for s in sources:
        key = s.chunk.parent_id if s.chunk.parent_id in whole else s.chunk.chunk_id
        if key not in kept or (is_section(s) and not is_section(kept[key])):
            kept[key] = s
    return list(kept.values())


def is_section(source: RetrievedChunk) -> bool:
    return source.chunk.parent_id is not None and source.chunk.text == source.chunk.parent_text
