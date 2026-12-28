"""The Analyst: what it reads for each kind of question, and the checks on what the model chooses."""

from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.language_models import FakeListChatModel
from qdrant_client import QdrantClient

from core.agent.analyst.graph import Analyst, AnalystConfig
from core.agent.analyst.prompts import Choice, Picked, Scope
from core.agent.analyst.tools import in_turn
from core.generation.pipeline import RAGPipeline
from core.models import Chunk
from core.retrieval.retriever import Retriever
from core.storage.vector_store import VectorStore

DOCUMENTS = {
    "Hợp đồng thuê kho": ["Bên thuê là Công ty An Bình.", "Giá thuê là 20 triệu đồng mỗi tháng.", "Thời hạn 12 tháng."],
    "Hợp đồng bảo vệ": ["Bên cung cấp là Công ty Hòa Phát.", "Phí dịch vụ là 15 triệu đồng.", "Phạt chậm trả 0,05% mỗi ngày."],
    "Quy chế nghỉ phép": ["Quy chế áp dụng cho nhân viên.", "Nhân viên có 12 ngày phép.", "Đơn gửi trước 3 ngày."],
}
QUESTION = "Phí bao nhiêu?"


def _analyst(scope, choose=None, pick=lambda question, passages: Picked(passages=[]), whole_tokens=1000, passages=6, sweep_documents=3):
    embedder = DeterministicFakeEmbedding(size=16)
    store = VectorStore(QdrantClient(":memory:"), "c")
    chunks = [Chunk(f"00000000-0000-0000-000{d}-{i:012d}", f"v{d}", f"{d}.pdf", 1, i, text, document_id=f"v{d}", title=title)
              for d, (title, texts) in enumerate(DOCUMENTS.items(), 1) for i, text in enumerate(texts)]
    store.upsert(chunks, embedder.embed_documents([c.text for c in chunks]))
    rag = RAGPipeline(Retriever(embedder, store, top_k=1), FakeListChatModel(responses=["Trả lời [S1]."]))
    return Analyst(rag, Retriever(embedder, store, 9), Retriever(embedder, store, passages), Retriever(embedder, store, 3),
                   store, sort=lambda question: Scope(scope=scope), choose=choose, pick=pick, count_tokens=lambda text: len(text.split()),
                   config=AnalystConfig(top_k=1, top_k_budget_tokens=1000, documents=3, excerpts=2, excerpt_chars=30,
                                        whole_tokens=whole_tokens, passages=passages, budget_tokens=1000,
                                        sweep_documents=sweep_documents, sweep_keep=9, parallel=2))


def _names(*titles):
    """Chooses documents by title, whatever order the search listed them in."""

    def choose(question, passages, documents):
        numbers = {line.split(". ", 1)[1]: int(line.split(".")[0]) for line in documents.splitlines() if line[:1].isdigit()}
        return Choice(missing="", documents=[numbers[t] for t in titles])

    return choose


def _pick(*texts):
    """Picks the passages with these texts, in whichever document they are shown."""

    def pick(question, passages):
        entries = passages.split("\n\n")[1:]  # the first says which document it is
        return Picked(passages=[n for n, entry in enumerate(entries, 1) if entry.split("\n", 1)[1] in texts])

    return pick


def _texts(answer, document=None):
    return [s.chunk.text for s in answer.sources if document in (None, s.chunk.document_id)]


def test_a_detail_is_answered_as_plain_rag_does():
    analyst = _analyst("detail")

    assert analyst.ask(QUESTION).sources == analyst.rag.ask(QUESTION).sources


def test_a_summary_reads_the_document_whole_and_in_order():
    answer = _analyst("documents", _names("Hợp đồng bảo vệ")).ask("Tóm tắt hợp đồng bảo vệ")

    assert _texts(answer, "v2") == DOCUMENTS["Hợp đồng bảo vệ"]


def test_documents_too_long_to_read_whole_each_give_passages():
    answer = _analyst("documents", _names(*DOCUMENTS), whole_tokens=0).ask("So sánh các văn bản")

    assert len(answer.sources) == 6 and {s.chunk.document_id for s in answer.sources} == {"v1", "v2", "v3"}


def test_the_best_passage_is_read_even_from_a_document_the_model_left_out():
    analyst = _analyst("documents", _names("Quy chế nghỉ phép"))

    assert _texts(analyst.rag.ask(QUESTION))[0] in _texts(analyst.ask(QUESTION))


def test_document_numbers_the_model_made_up_are_ignored():
    analyst = _analyst("documents", lambda *_: Choice(missing="", documents=[0, 7]))

    assert analyst.ask(QUESTION).sources == analyst.rag.ask(QUESTION).sources


def test_the_model_sees_the_passages_and_each_document_with_its_excerpts():
    seen = []
    analyst = _analyst("documents", lambda question, *shown: seen.append(shown) or Choice(missing="", documents=[]))
    best = _texts(analyst.ask(QUESTION))[0]

    passages, documents = seen[0]
    assert passages.startswith("[1] ") and passages.endswith(best)
    entries = documents.split("\n\n")
    assert len(entries) == 3 and all(title in documents for title in DOCUMENTS)
    assert all(len(line) <= 30 + len("   - : ") for entry in entries for line in entry.splitlines()[1:])


def test_a_question_about_the_whole_archive_gets_the_items_of_every_document():
    fees = ["Giá thuê là 20 triệu đồng mỗi tháng.", "Phí dịch vụ là 15 triệu đồng."]

    answer = _analyst("archive", pick=_pick(*fees)).ask("Những hợp đồng nào có phí?")

    assert set(fees) <= set(_texts(answer))


def test_a_passage_kept_by_a_sweep_brings_the_opening_that_says_whose_it_is():
    answer = _analyst("archive", pick=_pick("Phí dịch vụ là 15 triệu đồng.")).ask(QUESTION)

    assert _texts(answer, "v2")[:2] == ["Bên cung cấp là Công ty Hòa Phát.", "Phí dịch vụ là 15 triệu đồng."]


def test_a_sweep_that_finds_nothing_leaves_what_plain_rag_reads():
    analyst = _analyst("archive")

    assert analyst.ask(QUESTION).sources == analyst.rag.ask(QUESTION).sources


def test_passage_numbers_the_model_made_up_are_ignored():
    analyst = _analyst("archive", pick=lambda question, passages: Picked(passages=[0, 99]))

    assert analyst.ask(QUESTION).sources == analyst.rag.ask(QUESTION).sources


def test_a_sweep_asks_each_likely_document_once_with_its_name():
    asked = []
    _analyst("archive", pick=lambda question, passages: asked.append(passages.split("\n")[0]) or Picked(passages=[])).ask(QUESTION)

    assert sorted(asked) == sorted(f"Document: {title}" for title in DOCUMENTS)


def test_a_sweep_stops_at_the_configured_number_of_documents():
    asked = []
    _analyst("archive", pick=lambda *shown: asked.append(shown) or Picked(passages=[]), sweep_documents=2).ask(QUESTION)

    assert len(asked) == 2


def test_a_question_about_which_documents_there_are_gets_the_catalogue():
    source = _analyst("catalogue").ask("Kho có những văn bản nào?").sources[0]

    assert source.chunk.text == "1. Hợp đồng thuê kho\n2. Hợp đồng bảo vệ\n3. Quy chế nghỉ phép"


def test_the_agents_own_model_calls_are_counted_apart_from_the_answers():
    tokens = _analyst("detail").ask(QUESTION).tokens

    assert tokens["agent_input_tokens"] == tokens["agent_output_tokens"] == 0  # nothing here is a real model


def test_each_stage_is_timed_for_the_caller():
    timings = {}
    _analyst("documents", _names("Hợp đồng bảo vệ")).gather("Tóm tắt hợp đồng bảo vệ", timings)

    assert {"sort", "choose", "read"} <= timings.keys()


def test_lists_are_taken_in_turn():
    assert in_turn([["a1", "a2", "a3"], ["b1"]], 3) == ["a1", "b1", "a2"]
