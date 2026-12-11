# Historical RAG Evaluation

The original heuristic benchmark ran on 2026-11-07 at 20:37:47 UTC.
This record preserves the observed results and corrects two erroneous pass
labels. See the [current local-model report](rag_evaluation_local.md) and
[heuristic report](rag_evaluation_heuristic.md) for scores under the current rubric.

## Original measurements

| Metric | Recorded value |
|---|---:|
| Source Hit Rate | 100.0% across six answerable questions |
| Precision@k | 72.2% |
| Mean reciprocal rank | 1.0000 |
| Expected-fact coverage | 8.3% |
| Citation precision for assessed answers | 100.0% |
| Intended abstentions | 3/3 |
| Intended clarifications | 1/1 |

The original report listed 90% route accuracy. Comparing the observed and
expected routes in the historical table gives 7/10 exact matches. The record
does not contain enough per-question answer evidence to apply the current
pass rubric to every historical row.

## Recorded outcomes with corrected verdicts

| Case | Expected route at the time | Observed route | Source precision | Cited chunks | Verdict under the current rubric |
|---|---|---|---:|---|---|
| `eval_01_simple_groceries_limit` | `answer` | `answer` | 0.67 | `household_budget_policy#002`, `household_budget_policy#004` | Not rescored |
| `eval_02_simple_pge_payment_deadline` | `answer` | `answer` | 1.00 | `utility_contracts_faq#001`, `utility_contracts_faq#000` | Not rescored |
| `eval_03_simple_spotify_rate` | `answer` | `rewrite_and_answer` | 1.00 | `subscriptions_policy#001`, `subscriptions_policy#002` | Not rescored |
| `eval_04_simple_electronics_warranty` | `answer` | `answer` | 0.67 | `warranties_and_receipts#001`, `warranties_and_receipts#002` | Not rescored |
| `eval_05_rewrite_spotify_duplicate` | `rewrite_and_answer` | `abstain` | 0.67 | — | **FAIL** |
| `eval_06_rewrite_pge_high_bill` | `rewrite_and_answer` | `abstain` | 0.33 | — | **FAIL** |
| `eval_07_ambiguous_faktura` | `clarify` | `clarify` | — | — | Not rescored |
| `eval_08_unanswerable_cryptocurrency` | `abstain` | `abstain` | — | — | Not rescored |
| `eval_09_unanswerable_tauron_provider` | `abstain` | `abstain` | — | — | Not rescored |
| `eval_10_unanswerable_pets_limit` | `abstain` | `abstain` | — | — | Not rescored |

## Failure analysis for the PGE bill

The question asked what to do when a projected electricity bill exceeded
400 PLN. The household policy called for reading the meter, checking for
overlapping billing periods, and filing a complaint before paying the disputed
amount. The first search retrieved these fragments:

| Chunk | Score | Role in this question |
|---|---:|---|
| `utility_contracts_faq#002` | 0.7461 | Contains the procedure |
| `household_budget_policy#004` | 0.7410 | Discusses utility reserves |
| `warranties_and_receipts#002` | 0.7380 | Discusses repairs and claims unrelated to the bill |

The heuristic grader matched two out of eight query terms. Differences in
Polish inflection and wording reduced the lexical match below the initial
0.60 threshold. It returned `need_better_query`. The rewrite appended unmatched
query terms and the second search returned the same three fragments, with a top
score of 0.7459. The match stayed below 0.30. The graph exhausted its single
retry and abstained despite having retrieved the procedure.

The original analysis proposed lemmatization or model-based evidence grading,
a focused rewrite, a separate chunk for the alert procedure, and hybrid
semantic and lexical retrieval. The [first iteration report](rag_iteration_1.md)
records the subsequent work.
