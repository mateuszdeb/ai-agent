# RAG Evaluation Report

- **Run time** 2026-12-11 18:06:38 UTC
- **Model** hf.co/unsloth/gemma-4-12b-it-GGUF:Q4_K_M
- **Cases passed** 10/10

## Retrieval

- Hit Rate across cases with expected sources 100.0%
- Precision@k 76.7%
- MRR 1.0000

## Answer quality

- Fact Coverage 100.0%
- Citation Precision 100.0% (cases with citations)
- Abstention Accuracy 100.0%
- Clarification Accuracy 100.0%
- Overall Accuracy (all applicable checks) 100.0%

## Per-question results

| Case | Expected | Observed | Source hit | Searches | Facts | Citations | Result |
|---|---|---|---|---:|---:|---|---|
| `eval_01_simple_groceries_limit` | `answer` | `answer` | yes | 1 | 100% | household_budget_policy#002 | **PASS** |
| `eval_02_simple_pge_payment_deadline` | `answer` | `answer` | yes | 1 | 100% | utility_contracts_faq#001 | **PASS** |
| `eval_03_simple_spotify_rate` | `answer` | `answer` | yes | 1 | 100% | subscriptions_policy#001 | **PASS** |
| `eval_04_simple_electronics_warranty` | `answer` | `answer` | yes | 1 | 100% | warranties_and_receipts#001 | **PASS** |
| `eval_05_rewrite_spotify_duplicate` | `rewrite_and_answer` | `rewrite_and_answer` | yes | 2 | 100% | subscriptions_policy#002, subscriptions_policy#003 | **PASS** |
| `eval_06_rewrite_pge_high_bill` | `answer` | `answer` | yes | 1 | 100% | utility_contracts_faq#002 | **PASS** |
| `eval_07_ambiguous_faktura` | `clarify` | `clarify` | — | 1 | — | — | **PASS** |
| `eval_08_unanswerable_cryptocurrency` | `abstain` | `abstain` | — | 1 | — | — | **PASS** |
| `eval_09_unanswerable_tauron_provider` | `abstain` | `abstain` | — | 1 | — | — | **PASS** |
| `eval_10_unanswerable_pets_limit` | `abstain` | `abstain` | — | 1 | — | — | **PASS** |

## Failure analysis

All cases met their applicable checks.
