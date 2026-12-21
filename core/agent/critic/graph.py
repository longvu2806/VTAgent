"""Critic agent: answers, checks the answer against its passages, and repairs it once when it falls short.

Follows the critic RAG of the Tessera engine: draft → critic → one of
- pass: the draft is the answer;
- precision: the passages hold everything, the draft is at fault. It is rewritten from the passages that matter;
- decompose: a fact is in no passage. A plan of searches, written in one go, looks for the missing facts, and the
  answer is rewritten from all passages found.
Tessera runs the critic a second time on the rewritten answer and then returns it whatever the verdict. That second
call cannot change the answer, so it is left out here.

What the first draft is written from is the caller's choice: plain RAG's passages, or those the Analyst gathers
when the answer lies in whole documents or across the archive.

    gather_evidence ─▶ write_draft ─▶ criticise ─┬─ pass ───────────────────────────────────────▶ finish
                                                 ├─ precision ─▶ narrow ─┬────────▶ rewrite_answer ─▶ finish
                                                 │                       └─ (a fact is missing after all) ┐
                                                 └─ decompose ─▶ plan_searches ─┬─ run_plan ─▶ rewrite_answer
                                                                                 └─ (no plan) ─────▶ finish
finish keeps the first draft when the rewrite was cut off at the time limit (a repetition loop, for instance).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.agent.critic.prompts import Plan, Verdict
from core.agent.critic.state import CriticState
from core.agent.critic.steps import (STEP_REF, assignment, case, merged, needed, note, numbered, refs, step_id,
                                     valid)
from core.models import Answer, RetrievedChunk
from core.retrieval.context import assemble
from core.retrieval.retriever import Retrieval
from observability import log, timed

if TYPE_CHECKING:
    from core.generation.pipeline import RAGPipeline
    from core.retrieval.rerank import Reranker
    from core.retrieval.retriever import Retriever

# A verdict the model could not write: search again, the branch that can still add something.
UNREADABLE = Verdict(coverage=[], outcome="decompose", keep=[], reason="The check gave no readable verdict.")


@dataclass(frozen=True)
class CriticConfig:
    max_steps: int  # of a plan
    store: int  # passages the answer is rewritten from, at most
    room: int  # passages a plan may add even when the first draft already read ``store`` or more
    passage_tokens: int  # context size per passage found by a plan


class Critic:
    def __init__(self, rag: RAGPipeline, gather: Callable[[str, dict[str, float]], Retrieval], search: Retriever,
                 rerank: Reranker, check: Callable[[str], Verdict | None], plan: Callable[[str], Plan | None],
                 extract: Callable[[str], str], count_tokens: Callable[[str], int], config: CriticConfig):
        self.rag = rag  # writes the answers
        self.gather = gather  # (question, timings) -> what the first draft is written from
        self.search = search  # one search of a plan
        self.rerank = rerank  # keeps the passages a rewrite without new searches reads
        self.check = check  # the critic; None when it wrote no readable verdict
        self.plan = plan  # the planner; None when it wrote no readable plan
        self.extract = extract  # one value from passages, or "UNKNOWN"
        self.count_tokens = count_tokens
        self.config = config
        self.graph = self._build()

    def ask(self, question: str) -> Answer:
        from langchain_core.callbacks import get_usage_metadata_callback

        with get_usage_metadata_callback() as usage:
            answer = self.graph.invoke({"question": question, "timings": {}})["answer"]
        # What the question cost besides the answer returned: the critic, the plan, and the draft it replaced.
        spent = {f"agent_{k}": sum(u[k] for u in usage.usage_metadata.values()) - answer.tokens.get(k, 0)
                 for k in ("input_tokens", "output_tokens")}
        return replace(answer, tokens=answer.tokens | spent)

    def _build(self):
        from langgraph.graph import END, START, StateGraph

        graph = StateGraph(CriticState)
        for name in ("gather_evidence", "write_draft", "criticise", "narrow", "plan_searches", "run_plan",
                     "rewrite_answer", "finish"):
            graph.add_node(name, getattr(self, f"_{name}"))
        graph.add_edge(START, "gather_evidence")
        graph.add_edge("gather_evidence", "write_draft")
        graph.add_edge("write_draft", "criticise")
        graph.add_conditional_edges(
            "criticise", lambda s: {"pass": "finish", "precision": "narrow"}.get(s["outcome"], "plan_searches"),
            ["finish", "narrow", "plan_searches"])
        graph.add_conditional_edges("narrow", lambda s: "plan_searches" if s["outcome"] == "decompose" else "rewrite_answer",
                                    ["plan_searches", "rewrite_answer"])
        graph.add_conditional_edges("plan_searches", lambda s: "run_plan" if s["steps"] else "finish",
                                    ["run_plan", "finish"])
        graph.add_edge("run_plan", "rewrite_answer")
        graph.add_edge("rewrite_answer", "finish")
        graph.add_edge("finish", END)
        return graph.compile()

    # Nodes. Each returns the fields it sets.

    def _gather_evidence(self, state: CriticState) -> dict:
        first = self.gather(state["question"], state["timings"])
        return {"first": first, "matched": {h.chunk.chunk_id: h for h in first.hits}}

    def _write_draft(self, state: CriticState) -> dict:
        draft = self.rag.answer(state["question"], state["first"], state["timings"])
        return {"draft": draft, "timings": draft.timings}  # the draft's timings are the question's from here on

    def _criticise(self, state: CriticState) -> dict:
        with timed("critic", state["timings"]):
            verdict = self.check(case(state["question"], state["draft"])) or UNREADABLE
        gaps = [c.part for c in verdict.coverage if not valid(c.passages, state["first"].sources)]
        log.info("critic: %s, %d of %d parts without a passage: %s",
                 verdict.outcome, len(gaps), len(verdict.coverage), verdict.reason)
        return {"verdict": verdict, "gaps": gaps, "outcome": verdict.outcome, "searches": [], "values": []}

    def _narrow(self, state: CriticState) -> dict:
        """The sources the reranker finds best for the question, and those the critic wants kept. Evidence gathered
        by reading documents closely stays whole: a summary or a list needs more than the best few passages."""
        first = state["first"]
        evidence = first.sources
        if not first.read_closely:
            ranked = self.rerank(state["question"], [state["matched"].get(s.chunk.chunk_id, s) for s in first.sources])
            kept = {h.chunk.chunk_id for h in ranked} | {first.sources[n - 1].chunk.chunk_id
                                                         for n in valid(state["verdict"].keep, first.sources)}
            evidence = [s for s in first.sources if s.chunk.chunk_id in kept]
        if len(evidence) == len(first.sources) and state["gaps"]:
            return {"evidence": evidence, "outcome": "decompose"}  # nothing to leave out, and a fact is missing after all
        return {"evidence": evidence}

    def _plan_searches(self, state: CriticState) -> dict:
        with timed("plan", state["timings"]):
            plan = self.plan(assignment(state["question"], state["first"].sources, state["gaps"], state["verdict"].reason))
        return {"steps": needed(plan.steps[: self.config.max_steps]) if plan else []}

    def _run_plan(self, state: CriticState) -> dict:
        """Runs the plan: the sources found, the values extracted, and the searches run. One step after another:
        the searches share one reranker, so running them side by side would gain nothing."""
        steps, known = state["steps"], state["first"].sources
        with timed("search_again", state["timings"]):
            found: dict[str, list[RetrievedChunk]] = {}
            values: dict[str, str] = {}
            findings, searches = [], []
            extracts = {step_id(s) for s in steps if s.tool == "extract"}
            for step in steps:
                step_refs = refs(step)
                if any(r in extracts and r not in values for r in step_refs):
                    continue  # it builds on a value that was not found
                query = STEP_REF.sub(lambda m: values.get(m[1].upper(), ""), step.query).strip()
                if step.tool == "retrieve":
                    hits = self.search.retrieve(query, {}).hits
                    found[step_id(step)] = assemble(hits, len(hits) * self.config.passage_tokens, self.count_tokens)
                    searches.append(query)
                else:
                    read = [s for r in step_refs for s in found.get(r, [])] or [s for f in found.values() for s in f] or known
                    value = self.extract(f"Passages:\n\n{numbered(read)}\n\nQuestion: {query}").strip()
                    if value and value.upper() != "UNKNOWN":
                        values[step_id(step)] = value
                        findings.append(f"{query}: {value}")
            log.info("plan: %d searches, values %s", len(searches), findings)
        limit = max(self.config.store, len(known) + self.config.room)
        evidence = merged(known + [s for sources in found.values() for s in sources])[:limit]
        return {"evidence": evidence, "values": findings, "searches": searches}

    def _rewrite_answer(self, state: CriticState) -> dict:
        timings = state["timings"]
        timings["draft"] = timings.pop("generate", 0.0)
        draft = state["draft"]
        rewrite = self.rag.answer(state["question"], Retrieval(state["first"].hits, state["evidence"]), timings,
                                  note(draft, state["gaps"], state["verdict"].reason, state["values"]))
        return {"rewrite": rewrite}

    def _finish(self, state: CriticState) -> dict:
        draft, outcome, answer = state["draft"], state["outcome"], state.get("rewrite", state["draft"])
        if answer.timed_out and not draft.timed_out:  # a rewrite cut at the time limit, e.g. a repetition loop
            log.warning("critic: the rewrite hit the time limit; the first draft stands")
            outcome = f"{outcome}, rewrite cut off"
            answer = replace(draft, timings=answer.timings)
        trace = {"outcome": outcome, "verdict": state["verdict"].model_dump(), "searches": state["searches"],
                 "first_draft": draft.text}
        return {"answer": replace(answer, trace=trace)}
