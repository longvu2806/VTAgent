"""What the model decides for the Analyst, as schemas it must fill (SDD 6.4, 10.2), and their prompts."""

from typing import Literal

from pydantic import BaseModel, Field


class Scope(BaseModel):
    """Where the answer to a question lies, judged from the question alone."""

    scope: Literal["detail", "documents", "archive", "catalogue"]


class Choice(BaseModel):
    """The documents to read closely. What is missing is written first, so that the choice follows from it."""

    missing: str = Field(description="what the passages leave out, in a few words; empty when nothing")
    documents: list[int] = Field(description="numbers of the documents to read")


class Picked(BaseModel):
    """The passages of one document that hold part of the answer."""

    passages: list[int] = Field(description="numbers of the passages")


SCOPE_PROMPT = """You sort questions about an archive of documents (laws, contracts, policies, reports...) by where their
answer lies. You do not answer them.

- "detail": a fact, rule, amount, date, condition or calculation that one or a few clauses settle, even when the
  question describes a case, asks two things at once, or touches two documents.
- "documents": many parts of one document, or of a few particular ones the question names or describes: a summary,
  an overview of rights and duties, a comparison of them, what one changes in another.
- "archive": the question does not say which documents hold the answer, and several may each hold an item of it:
  which documents, parties, people or provisions meet a condition, how many there are, which is the highest,
  everything about one person or company, what all documents of a kind say on a subject.
- "catalogue": only the list of documents itself: which ones the archive has, how many, of what kind."""

CHOICE_PROMPT = """You choose which documents to read closely for a question. You do not answer it.
You get the passages a search found, then a numbered list of documents of the archive, each with
its title and the excerpts that best match the question. Fill in:

- missing: in at most 15 words, what a complete answer needs and the passages do not state. Empty when nothing.
- documents: the numbers of every listed document that holds part of the answer. Leave out a document that only
  shares words with the question."""

PICK_PROMPT = """You read passages of one document for someone who puts together an answer from many documents.
The question is about the whole archive, so this document may hold one item of the answer, several, or none.
- passages: the numbers of the passages that state an item of the answer, or a condition, exception or date that
  belongs to it. An empty list when this document holds none, which is common.
- A passage that only shares words with the question, or states something else than what is asked, does not count.
- Use the opening of the document to tell who its parties are and what it is about."""
