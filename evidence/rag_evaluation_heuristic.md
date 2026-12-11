# RAG Evaluation Report

- **Run time** 2026-12-11 17:31:51 UTC
- **Model** heuristic mode
- **Cases passed** 4/10

## Retrieval

- Hit Rate across cases with expected sources 100.0%
- Precision@k 76.4%
- MRR 1.0000

## Answer quality

- Fact Coverage 0.0%
- Citation Precision 100.0% (cases with citations)
- Abstention Accuracy 100.0%
- Clarification Accuracy 100.0%
- Overall Accuracy (all applicable checks) 40.0%

## Per-question results

| Case | Expected | Observed | Source hit | Searches | Facts | Citations | Result |
|---|---|---|---|---:|---:|---|---|
| `eval_01_simple_groceries_limit` | `answer` | `answer` | yes | 1 | 0% | household_budget_policy#002, household_budget_policy#004 | **FAIL** |
| `eval_02_simple_pge_payment_deadline` | `answer` | `answer` | yes | 1 | 0% | utility_contracts_faq#001, utility_contracts_faq#000 | **FAIL** |
| `eval_03_simple_spotify_rate` | `answer` | `rewrite_and_answer` | yes | 2 | 0% | subscriptions_policy#001, subscriptions_policy#002 | **FAIL** |
| `eval_04_simple_electronics_warranty` | `answer` | `answer` | yes | 1 | 0% | warranties_and_receipts#001, warranties_and_receipts#002 | **FAIL** |
| `eval_05_rewrite_spotify_duplicate` | `rewrite_and_answer` | `rewrite_and_answer` | yes | 2 | 0% | subscriptions_policy#002, subscriptions_policy#001 | **FAIL** |
| `eval_06_rewrite_pge_high_bill` | `answer` | `rewrite_and_answer` | yes | 2 | 0% | utility_contracts_faq#002, household_budget_policy#004 | **FAIL** |
| `eval_07_ambiguous_faktura` | `clarify` | `clarify` | — | 1 | — | — | **PASS** |
| `eval_08_unanswerable_cryptocurrency` | `abstain` | `abstain` | — | 1 | — | — | **PASS** |
| `eval_09_unanswerable_tauron_provider` | `abstain` | `abstain` | — | 2 | — | — | **PASS** |
| `eval_10_unanswerable_pets_limit` | `abstain` | `abstain` | — | 1 | — | — | **PASS** |

## Failure analysis

- `eval_01_simple_groceries_limit` — Answer omits expected facts. Retrieved chunks [household_budget_policy#002, household_budget_policy#004, warranties_and_receipts#001].
- `eval_02_simple_pge_payment_deadline` — Answer omits expected facts. Retrieved chunks [utility_contracts_faq#001, utility_contracts_faq#000, utility_contracts_faq#002].
- `eval_03_simple_spotify_rate` — Answer omits expected facts. Retrieved chunks [subscriptions_policy#001, subscriptions_policy#002, subscriptions_policy#000] → [subscriptions_policy#001, subscriptions_policy#000, subscriptions_policy#002].
- `eval_04_simple_electronics_warranty` — Answer omits expected facts. Retrieved chunks [warranties_and_receipts#001, warranties_and_receipts#002, utility_contracts_faq#000].
- `eval_05_rewrite_spotify_duplicate` — Answer omits expected facts. Answer does not cite the expected evidence. Retrieved chunks [subscriptions_policy#002, subscriptions_policy#001, utility_contracts_faq#003] → [subscriptions_policy#002, subscriptions_policy#003, subscriptions_policy#001].
- `eval_06_rewrite_pge_high_bill` — Answer omits expected facts. Retrieved chunks [utility_contracts_faq#002, household_budget_policy#004, warranties_and_receipts#002] → [utility_contracts_faq#002, utility_contracts_faq#001, household_budget_policy#004].
