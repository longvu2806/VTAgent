"""What the model decides for the critic, as schemas it must fill, and the prompts of every step."""

from typing import Literal

from pydantic import BaseModel, Field


class Part(BaseModel):
    """One fact a complete answer needs, and the passages that state it."""

    part: str = Field(description="one fact a complete answer needs, in a few words")
    passages: list[int] = Field(description="numbers of the passages that state this fact; empty when none does")


class Verdict(BaseModel):
    """The critic's judgement of a draft. The fields are written in this order, so that every part is matched
    to its passages before the outcome is chosen."""

    coverage: list[Part]
    outcome: Literal["pass", "precision", "decompose"]
    keep: list[int] = Field(description="numbers of the passages a corrected answer needs; empty on pass")
    reason: str = Field(description="one sentence naming the gap or the wrong statement")


class Step(BaseModel):
    """One step of the plan. ``query`` may refer to an earlier step as #E1."""

    id: str = Field(description="E1, E2, E3... in order")
    purpose: str = Field(description="what the step is for, in a few words")
    tool: Literal["retrieve", "extract"]
    query: str


class Plan(BaseModel):
    steps: list[Step]


CRITIC_PROMPT = """You check a draft answer against the passages it was written from. You do not answer the question.

Each passage starts with its number and the document and section it comes from; trust that line for which document
it is. Read them all, also those the draft does not cite: it may have overlooked the one that answers. The passages are
the only evidence; use no knowledge of your own.
The person asking belongs to the organisation that keeps this archive: "we", "our company", "I" ("mình", "công ty") mean
that organisation, which the documents name as a party of its own. Who is asking is never a fact to prove or search for.

Work in this order.
1. coverage: split the question into the separate facts a complete answer needs, one entry each. A question about
   one fact has one entry. A conclusion drawn from the facts (a comparison, a total, a yes or no) is not an entry:
   no passage will state it. Nor is what the question itself gives as known (an amount, a date, what happened in the
   case it describes): the passages supply the rule, the question the case. For each fact give the passages that
   state it. A passage on the same subject that does not state the fact does not count, nor does one about another
   document or party than the one asked about. Leave the list empty when no passage states it: that is how a gap
   shows. Judge by the passages, not by the draft.
2. outcome:
   - "pass": every statement of the draft is stated by the passages or follows from them together, and the draft
     answers every part of the question.
   - "precision": the passages already hold every fact needed, so the fault is in the draft: a statement they do not
     support, a part left out, a wrong conclusion, a wrong calculation, a figure that answers another question, or
     "not found" although a passage holds the answer.
   - "decompose": a fact is in no passage, so only a new search can supply it. The draft saying that the documents do
     not hold it does not change this: one search missing a fact does not show that the archive lacks it.
   Never "pass" while a fact has no passage.
3. keep: the numbers of the passages a corrected answer needs. Empty on "pass".
4. reason: one sentence naming the gap or the wrong statement."""

PLANNER_PROMPT = """You plan searches in an archive of documents (laws, contracts, policies, reports...) for facts that a first
search did not find. You write the whole plan at once, before any search runs.

Tools:
- retrieve: searches the archive for passages. Write the query as the document itself would state the fact, in the
  words documents use for it, not as a question: "Thời hạn bảo hành là", not "bảo hành bao lâu?".
- extract: reads the passages of an earlier step and gives back one short value, for the one case where a later
  retrieve needs a value nobody knows yet. Never use it to compare, sum up or conclude.

Rules:
- One retrieve for each missing fact. 1 to 4 steps are usual, 6 at most.
- Refer to an earlier step as #E1. A retrieve may only refer to an extract; an extract names the step it reads.
- Name the document or party the fact belongs to when the question tells it.
- The searches already run have given all they can. Do not repeat one in other words.
- Write the queries in the language of the question.

Example. Question: "Đơn vị vận hành phần mềm kế toán phải bồi thường tối đa bao nhiêu?", who that is being unknown:
E1 retrieve "Đơn vị vận hành phần mềm kế toán là"
E2 extract "Tên đơn vị vận hành phần mềm kế toán, theo #E1"
E3 retrieve "Mức bồi thường tối đa của #E2" """

EXTRACT_PROMPT = """Give the value the question asks for, from the passages only. Reply with the value alone, without a sentence.
If the passages do not hold it, reply exactly: UNKNOWN"""

# Added to the answer prompt of a rewrite, after the question. The check is itself a model's and can be wrong.
REWRITE_NOTE = """

An earlier answer to this question, whose sources are named «like this»:
---
{draft}
---
A check of that answer found:
{finding}

Write the final answer by revising the earlier one against the sources above. The check can be wrong and so can the
earlier answer; the sources decide. Keep every statement the sources support, also where the check says nothing about
it. Correct or remove what they do not support. Add what the question needs and the sources hold, new sources
included. Cite with the labels of the sources above, never with «names». Do not mention the check or the earlier answer."""
