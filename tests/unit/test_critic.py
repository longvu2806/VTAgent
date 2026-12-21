"""The critic: what each verdict leads to, and the checks on what the model writes."""

from dataclasses import replace

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.language_models import FakeListChatModel
from qdrant_client import QdrantClient

from core.agent.critic.graph import Critic, CriticConfig
from core.agent.critic.prompts import Part, Plan, Step, Verdict
from core.generation.pipeline import RAGPipeline
from core.models import Chunk, RetrievedChunk
from core.retrieval.retriever import Retrieval, Retriever
from core.storage.vector_store import VectorStore

PASS = Verdict(coverage=[Part(part="phí", passages=[1])], outcome="pass", keep=[], reason="")
MISSING = Verdict(coverage=[Part(part="phí", passages=[1]), Part(part="thời hạn", passages=[])], outcome="decompose",
                  keep=[1], reason="Thiếu thời hạn.")
QUESTION = "Phí và thời hạn là gì?"


def _chunk(n, text, parent="", document="v1"):
    return Chunk(f"00000000-0000-0000-0000-{n:012d}", document, f"{document}.pdf", 1, n, text, document_id=document,
                 section=f"Điều {n}", parent_id=f"p-{parent}" if parent else None, parent_text=parent)


PASSAGES = [_chunk(n, f"Đoạn {n} nói về việc {n}.") for n in range(1, 13)]


class Agent:
    """A critic whose model calls are scripted; keeps the prompts they were given."""

    def __init__(self, verdict, steps=(), first=PASSAGES[:3], read_closely=False, extracted="UNKNOWN", keep=2, store=30, room=0,
                 rewrite_cut=False):
        self.prompts, self.seen, self.queries = [], {}, []
        embedder = DeterministicFakeEmbedding(size=16)
        vectors = VectorStore(QdrantClient(":memory:"), "c")
        vectors.upsert(PASSAGES, embedder.embed_documents([c.text for c in PASSAGES]))
        search = Retriever(embedder, vectors, top_k=2)
        retrieve = search.retrieve

        def recorded(query, timings):
            self.queries.append(query)
            return retrieve(query, timings)

        search.retrieve = recorded
        rag = RAGPipeline(None, FakeListChatModel(responses=["Nháp [S1].", "Bản sửa [S1]."]))
        answer = rag.answer

        def answered(question, retrieval, timings, note=""):
            self.prompts.append((retrieval.sources, note))
            reply = answer(question, retrieval, timings, note)
            return replace(reply, timed_out=True) if rewrite_cut and note else reply  # the rewrite stopped at the limit

        rag.answer = answered
        sources = [RetrievedChunk(c, 1.0) for c in first]

        def ask(name, reply):
            return lambda text: (self.seen.__setitem__(name, text), reply)[1]

        self.critic = Critic(
            rag, lambda question, timings: Retrieval(sources, sources, read_closely), search,
            rerank=lambda question, found: sorted(found, key=lambda h: -h.chunk.index)[:keep],
            check=ask("critic", verdict), plan=ask("planner", Plan(steps=list(steps))), extract=ask("extract", extracted),
            count_tokens=lambda text: len(text.split()),
            config=CriticConfig(max_steps=3, store=store, room=room, passage_tokens=100))
        self.answer = self.critic.ask(QUESTION)

    @property
    def read(self):
        """Indexes of the passages the final answer was written from."""
        return [s.chunk.index for s in self.answer.sources]


def _find(n, query, tool="retrieve"):
    return Step(id=f"E{n}", purpose="", tool=tool, query=query)


def test_a_draft_that_passes_is_the_answer():
    agent = Agent(PASS)

    assert (agent.answer.text, len(agent.prompts), agent.queries) == ("Nháp [S1].", 1, [])


def test_a_faulty_draft_is_rewritten_from_the_best_passages_and_those_the_critic_keeps():
    agent = Agent(Verdict(coverage=[Part(part="phí", passages=[1])], outcome="precision", keep=[1], reason="Sai phí."), keep=1)

    assert agent.answer.text == "Bản sửa [S1]."
    assert agent.read == [1, 3]  # 3 is the reranker's best, 1 the critic's
    assert agent.queries == []


def test_the_rewrite_is_told_the_fault_and_shown_the_draft_with_names_for_labels():
    agent = Agent(Verdict(coverage=[], outcome="precision", keep=[], reason="Sai phí."))

    note = agent.prompts[1][1]
    assert "Sai phí." in note and "Nháp «v1.pdf · Điều 1 · page 1»." in note and "[S1]" not in note


def test_closely_read_evidence_is_never_narrowed():
    agent = Agent(Verdict(coverage=[], outcome="precision", keep=[1], reason="Sót ý."), read_closely=True, keep=1)

    assert agent.read == [1, 2, 3] and agent.answer.text == "Bản sửa [S1]."


def test_a_rewritten_answer_keeps_the_time_of_every_stage():
    timings = Agent(MISSING, [_find(1, PASSAGES[8].text)]).answer.timings

    assert {"critic", "plan", "search_again", "draft", "generate"} <= timings.keys()


def test_a_rewrite_cut_at_the_time_limit_leaves_the_first_draft():
    agent = Agent(Verdict(coverage=[], outcome="precision", keep=[], reason="Sai phí."), rewrite_cut=True)

    assert (agent.answer.text, agent.answer.timed_out) == ("Nháp [S1].", False)
    assert agent.answer.trace["outcome"] == "precision, rewrite cut off"


def test_a_missing_fact_is_searched_for_and_added_to_what_was_read():
    agent = Agent(MISSING, [_find(1, PASSAGES[8].text)])

    assert agent.queries == [PASSAGES[8].text]
    assert agent.read[:3] == [1, 2, 3] and 9 in agent.read
    assert "no source covered: thời hạn" in agent.prompts[1][1]


def test_the_planner_is_told_which_facts_are_missing():
    planner = Agent(MISSING, [_find(1, "Thời hạn là")]).seen["planner"]

    assert "- thời hạn" in planner and "- phí" not in planner


def test_precision_with_a_gap_and_nothing_to_leave_out_searches_instead():
    verdict = MISSING.model_copy(update={"outcome": "precision"})

    agent = Agent(verdict, [_find(1, "Thời hạn là")], keep=3)

    assert agent.queries == ["Thời hạn là"] and agent.answer.trace["outcome"] == "decompose"


def test_an_extracted_value_completes_the_next_search():
    agent = Agent(MISSING, [_find(1, "Bên bảo trì là"), _find(2, "Tên bên đó, theo #E1", "extract"), _find(3, "Thời hạn của #E2")],
                  extracted="Tín Phát")

    assert agent.queries == ["Bên bảo trì là", "Thời hạn của Tín Phát"]
    assert "Tín Phát" in agent.prompts[1][1]


def test_a_search_that_needs_a_value_nobody_found_is_skipped():
    agent = Agent(MISSING, [_find(1, "Bên bảo trì là"), _find(2, "Tên, theo #E1", "extract"), _find(3, "Thời hạn của #E2")])

    assert agent.queries == ["Bên bảo trì là"]


def test_an_extract_no_search_uses_is_not_run():
    agent = Agent(MISSING, [_find(1, "Thời hạn là"), _find(2, "So sánh, theo #E1", "extract")])

    assert "extract" not in agent.seen


def test_a_plan_is_cut_at_its_longest_length():
    agent = Agent(MISSING, [_find(n, f"Ý {n}") for n in range(1, 6)])

    assert agent.queries == ["Ý 1", "Ý 2", "Ý 3"]


def test_without_a_plan_the_draft_stands():
    agent = Agent(MISSING)

    assert (agent.answer.text, len(agent.prompts)) == ("Nháp [S1].", 1)


@pytest.mark.parametrize(("store", "room", "expected"), [(4, 0, 4), (2, 1, 4), (2, 0, 3)])
def test_the_store_is_capped_and_never_drops_what_the_draft_read(store, room, expected):
    agent = Agent(MISSING, [_find(1, PASSAGES[8].text), _find(2, PASSAGES[10].text)], store=store, room=room)

    assert len(agent.read) == expected and agent.read[:3] == [1, 2, 3]


def test_an_unreadable_verdict_searches_again():
    agent = Agent(None, [_find(1, "Thời hạn là")])

    assert agent.queries == ["Thời hạn là"]


def test_passage_numbers_the_model_made_up_count_as_a_gap():
    verdict = Verdict(coverage=[Part(part="thời hạn", passages=[0, 99])], outcome="decompose", keep=[99], reason="")

    assert "- thời hạn" in Agent(verdict, [_find(1, "Thời hạn là")]).seen["planner"]


def test_the_critic_reads_every_passage_whole():
    shown = Agent(PASS).seen["critic"]

    assert all(p.text in shown for p in PASSAGES[:3])  # the draft cites only the first


def test_the_trace_keeps_the_verdict_the_searches_and_the_first_draft():
    trace = Agent(MISSING, [_find(1, "Thời hạn là")]).answer.trace

    assert (trace["outcome"], trace["searches"], trace["first_draft"]) == ("decompose", ["Thời hạn là"], "Nháp [S1].")
    assert trace["verdict"]["coverage"][1] == {"part": "thời hạn", "passages": []}


def test_a_passage_of_a_section_already_read_whole_is_not_repeated():
    from core.agent.critic.steps import merged as _merged

    whole, part, other = _chunk(1, "Cả điều.", parent="Cả điều."), _chunk(2, "Một khoản.", parent="Cả điều."), PASSAGES[4]
    found = [RetrievedChunk(c, 1.0) for c in (part, other, whole)]

    assert [s.chunk.text for s in _merged(found)] == ["Cả điều.", other.text]
