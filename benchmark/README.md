# Benchmark

`final_150.csv` holds 150 questions for measuring VTAgent end to end. `docs/` holds the 60 documents they are asked
against:

- `docs/legal/`: 36 official Vietnamese laws and decrees, all public.
- `docs/contracts/`: 24 fictional contracts of one company, written for this benchmark.

No confidential document is included.

## Composition

| Subset | Questions | easy | medium | hard | What it tests |
|---|---|---|---|---|---|
| `ordinary` | 90 (45 legal, 45 contract) | 28 | 43 | 19 | One fact, a number, a list, a scenario, a comparison, two documents |
| `global` | 30 | – | 18 | 12 | The whole archive: lists, counts, parties, relations, summaries, themes |
| `chain` | 30 | – | 12 | 18 | Several steps: the first search tells where the next must look |
| **all** | **150** | **28** | **73** | **49** | |

- **Unanswerable:** 16 questions have no answer in the documents. For those, the right reply is the not-found
  sentence.
- **Genre:** 71 questions are about contracts, 64 about legal texts, and 15 are mixed.

## How it was built

The questions were written by separate language-model sessions that saw only the document texts, and nothing of
the system. Every question was then reviewed against its quoted evidence.

The 150 were drawn from three larger held-out sets: 313 ordinary, 50 archive-wide and 40 multi-step questions. The
draw was made once, before any result:

- **Stratified random sample,** with a fixed seed.
- **Shares follow the source sets:** by genre, category and difficulty for ordinary questions, and by category and
  genre for the other two.
- **Coverage:** questions on documents not yet covered come first, so the set names 58 of the 60 documents.

The development of the system used other questions only.

## Columns

These follow `tests/eval/dataset.py`:

| Column | What it holds |
|---|---|
| `id`, `question` | The question |
| `answerable` | `yes` or `no` |
| `expected_answer`, `key_points` | The reference answer, and the facts it must contain |
| `evidence` | Verbatim quotes the answer rests on |
| `gold_refs`, `gold_pages` | Where those quotes are |
| `gold_items` | The accepted names of each item, for list questions |
| `doc` | The documents the question is about, relative to this folder |
| `subset`, `genre`, `category`, `difficulty` | For grouping the scores |
| `steps` | The search steps of a multi-step question |
| `source_set` | The held-out set it was drawn from |

## Running it

On a GPU pod, one command does everything:

```bash
bash deploy/runpod/bench.sh
```

The script indexes all 60 documents, since a user holds one collection and every question meets the whole archive,
distractors included. It then answers the 150 questions once per arm of an ablation:

- `baseline`: fixed chunks, dense search, top 5.
- `structured`: structured chunks.
- `headers`: contextual headers.
- `hybrid`: BM25 with RRF.
- `rerank`: reranking.
- `rag`: 10 passages.
- `final`: the critic and the Analyst.

Each arm adds one thing to the one before. Every arm writes its own run into `results.tgz`.

To score the runs on your own computer, with the judge key in `.env`:

```bash
python -m tests.eval.score data/eval_runs/<run name>
```

Report each subset apart, and legal apart from contract. `scores_<time>.csv` has one row per question, and joining
it with the `subset` and `genre` columns of this file gives those figures.
