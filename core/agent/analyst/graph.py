"""Analyst agent (SDD 6.4): gathers the evidence when the best few passages of a search cannot hold the answer.

One short model call sorts the question by where its answer lies, from the question alone:
- a detail: the passages plain RAG reads;
- a few documents, to summarise or compare: those the model names are read closely, short ones whole, long ones
  by their best passages;
- the archive, to list or count: every likely document is asked on its own, in parallel, which of its passages
  hold an item of the answer (a sweep).
The question is sorted before anything is read: passages cannot show what a summary or a list still lacks.
The RAG pipeline writes the answer from the evidence gathered, so every source stays verbatim.

    search ─▶ sort ─┬─ detail ────────────────────────▶ END
                    ├─ documents ─▶ choose ─┬─ read ──▶ END
                    │                       └─ detail ▶ END   (the model named no document)
                    ├─ archive ───▶ sweep ────────────▶ END
                    └─ catalogue ─────────────────────▶ END
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.agent.analyst.prompts import Choice, Picked, Scope
from core.agent.analyst.state import AnalystState
from core.agent.analyst.steps import by_document, catalogue_source, label, listing, numbered, unique
from core.agent.analyst.tools import in_turn, sections
from core.models import Answer, RetrievedChunk
from core.retrieval.context import assemble
from core.retrieval.retriever import Retrieval
from observability import log, timed

if TYPE_CHECKING:
    from core.generation.pipeline import RAGPipeline
    from core.retrieval.retriever import Retriever
    from core.storage.vector_store import VectorStore


@dataclass(frozen=True)
class AnalystConfig:
    top_k: int  # passages plain RAG reads
    top_k_budget_tokens: int
    documents: int  # listed for the model to choose from
    excerpts: int  # shown for each of them
    excerpt_chars: int
    whole_tokens: int  # documents are read whole, best first, while they fit in this many tokens
    passages: int  # passages read of the documents that do not
    budget_tokens: int  # context size for those passages
    sweep_documents: int  # asked one by one in a sweep
    sweep_keep: int  # passages a sweep may hand over
    parallel: int  # model calls at once in a sweep


class Analyst:
    def __init__(self, rag: RAGPipeline, search: Retriever, inside: Retriever, skim: Retriever, store: VectorStore,
                 sort: Callable[[str], Scope], choose: Callable[[str, str, str], Choice], pick: Callable[[str, str], Picked],
                 count_tokens: Callable[[str], int], config: AnalystConfig):
        self.rag = rag  # writes the answer from the evidence gathered here
        self.search = search  # ranks passages of the whole archive
        self.inside = inside  # ranks passages of one document
        self.skim = skim  # the same without reranking, for the many documents of a sweep
        self.store = store
        self.sort = sort  # question -> Scope
        self.choose = choose  # (question, passages, documents) -> Choice
        self.pick = pick  # (question, passages of one document) -> Picked
        self.count_tokens = count_tokens
        self.config = config
        self.graph = self._build()

    def ask(self, question: str) -> Answer:
        from langchain_core.callbacks import get_usage_metadata_callback

        timings: dict[str, float] = {}
        with get_usage_metadata_callback() as usage:
            evidence = self.gather(question, timings)
        answer = self.rag.answer(question, evidence, timings)
        spent = {f"agent_{k}": sum(u[k] for u in usage.usage_metadata.values()) for k in ("input_tokens", "output_tokens")}
        return replace(answer, tokens=answer.tokens | spent)

    def gather(self, question: str, timings: dict[str, float]) -> Retrieval:
        """The evidence for a question. The passages plain RAG would read are always part of it, so a wrong
        choice of the model never leaves the answer with less."""
        return self.graph.invoke({"question": question, "timings": timings})["evidence"]

    def _build(self):
        from langgraph.graph import END, START, StateGraph

        graph = StateGraph(AnalystState)
        for name in ("search", "sort", "detail", "choose", "read", "sweep", "catalogue"):
            graph.add_node(name, getattr(self, f"_{name}"))
        graph.add_edge(START, "search")
        graph.add_conditional_edges("search", lambda s: END if "evidence" in s else "sort", ["sort", END])
        graph.add_conditional_edges("sort", lambda s: {"documents": "choose", "archive": "sweep"}.get(s["scope"], s["scope"]),
                                    ["detail", "choose", "sweep", "catalogue"])
        graph.add_conditional_edges("choose", lambda s: "read" if s["named"] else "detail", ["read", "detail"])
        for name in ("detail", "read", "sweep", "catalogue"):
            graph.add_edge(name, END)
        return graph.compile()

    # Nodes. Each returns the fields it sets.

    def _search(self, state: AnalystState) -> dict:
        pool = self.search.retrieve(state["question"], state["timings"]).hits
        if not pool:
            return {"evidence": Retrieval([], [])}
        found = pool[: self.config.top_k]
        return {"pool": pool, "found": found, "ranked": by_document(pool),
                "enough": assemble(found, self.config.top_k_budget_tokens, self.count_tokens)}

    def _sort(self, state: AnalystState) -> dict:
        with timed("sort", state["timings"]):
            scope = self.sort(state["question"]).scope
        log.info("the answer lies in: %s", scope)
        return {"scope": scope}

    def _detail(self, state: AnalystState) -> dict:
        return {"evidence": Retrieval(state["found"], state["enough"])}

    def _catalogue(self, state: AnalystState) -> dict:
        sources = [catalogue_source(self.store.first_chunks()), *state["enough"]]
        return {"evidence": Retrieval(state["pool"], sources, read_closely=True)}

    def _choose(self, state: AnalystState) -> dict:
        listed = state["ranked"][: self.config.documents]
        with timed("choose", state["timings"]):
            choice = self.choose(state["question"], numbered(state["enough"]),
                                 listing(listed, self.config.excerpts, self.config.excerpt_chars))
        log.info("of %d documents: %s", len(listed), choice)
        # A number outside the list is something the model made up.
        return {"named": [listed[n - 1][0].chunk.document_id for n in dict.fromkeys(choice.documents)
                          if 1 <= n <= len(listed)]}

    def _read(self, state: AnalystState) -> dict:
        """The documents the model named: whole while they fit, the others by their best passages in turn."""
        with timed("read", state["timings"]):
            whole, left, long = {}, self.config.whole_tokens, []
            for document in state["named"]:
                chunks = self.store.document_chunks(document)
                size = sum(self.count_tokens(c.text) for c in chunks)
                if size <= left:
                    whole[document] = chunks
                    left -= size
                else:
                    long.append(document)
            more = in_turn([self.inside.retrieve(state["question"], {}, document_ids=[d]).hits for d in long],
                           self.config.passages)
            passages = [h for h in unique(state["found"] + more) if h.chunk.document_id not in whole][: self.config.passages]
            sources = [s for chunks in whole.values() for s in sections(chunks)] + assemble(
                passages, self.config.budget_tokens, self.count_tokens)
        return {"evidence": Retrieval(state["pool"], sources, read_closely=True)}

    def _sweep(self, state: AnalystState) -> dict:
        """Asks each document on its own which passages hold an item of the answer. Those are kept together
        with the document's opening, which says whose item it is ("Bên B" means someone else in each contract)."""
        from langchain_core.runnables.config import ContextThreadPoolExecutor  # keeps the token count of ``ask``

        question = state["question"]
        with timed("sweep", state["timings"]):
            openings = {c.document_id: RetrievedChunk(c, 0.0) for c in self.store.first_chunks()}
            seen = []  # per document: what the model is shown of it
            for hits in state["ranked"][: self.config.sweep_documents]:
                document = hits[0].chunk.document_id
                seen.append(unique([openings[document], *self.skim.retrieve(question, {}, document_ids=[document]).hits]))

            def picked(passages: list[RetrievedChunk]) -> list[RetrievedChunk]:
                numbers = self.pick(question, f"Document: {label(passages[0].chunk)}\n\n{numbered(passages)}").passages
                chosen = [passages[n - 1] for n in dict.fromkeys(numbers) if 1 <= n <= len(passages)]
                return unique([passages[0], *chosen]) if chosen else []

            with ContextThreadPoolExecutor(max_workers=self.config.parallel) as pool:
                kept = list(pool.map(picked, seen))
            log.info("sweep: %d of %d documents hold an item", sum(map(bool, kept)), len(kept))
            sources = unique(state["found"] + in_turn(kept, self.config.sweep_keep))
            evidence = assemble(sources, self.config.whole_tokens, self.count_tokens)
        return {"evidence": Retrieval(state["pool"], evidence, read_closely=True)}
