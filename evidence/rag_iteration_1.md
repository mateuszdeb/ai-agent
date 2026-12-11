# RAG Quality Iteration 1

## Method

This English translation records the December 4, 2026 evaluation. The same
ten questions were used before and after the change. The graph at revision
`bc1f3ea` was the baseline. Both model runs used local Gemma 4 12B Q4_K_M in
Ollama, temperature 0, reasoning disabled, a local FastEmbed index, and at most
one search retry. Each search returned up to three fragments. The heuristic mode
used the same questions. The original Polish benchmark is available in Git
history at revision `35b3de8`.

Both runs used the same rubric. An answer needed every expected fact and a
citation to the required fragment. The rubric accepted equivalent PLN formats
and listed paraphrases. The evaluator checked citation IDs against retrieved
fragments and counted abstention on an answerable question as a failure.
Document hits and hits on the specific evidence fragment were measured separately.

The iteration targeted at least 4/6 grounded answers, 3/4 simple answers, one
harder question answered after a retry, 3/3 correct abstentions, and one correct
clarification.

## Results

| Metric | Gemma before | Gemma after | Heuristic before | Heuristic after |
|---|---:|---:|---:|---:|
| Source document hits | 6/6 | 6/6 | 6/6 | 6/6 |
| Required fragment hits | 5/6 | 6/6 | 5/6 | 6/6 |
| Answers with facts and citations | 5/6 | 6/6 | 0/6 | 0/6 |
| Expected-fact coverage | 83.3% | 100% | 0% | 0% |
| Correct simple answers | 4/4 | 4/4 | 0/4 | 0/4 |
| Harder questions answered after a retry | 0/2 | 1/2 | 0/2 | 0/2 |
| Correct abstentions | 3/3 | 3/3 | 3/3 | 3/3 |
| Correct clarifications | 1/1 | 1/1 | 1/1 | 1/1 |

The final Gemma result combines the full ten-question run with a final rerun of
both billing cases after the search change. The full run correctly refused the
question on pet expenses. The initial report mislabeled that refusal as an answer
after a retry. The table counts the actual refusal. The code now records the
refusal status when the retry limit is reached.

The local model met the iteration target. The heuristic mode often quoted
headings that lacked the necessary facts.

## Spotify and PGE

- **Duplicate Spotify charge.** The first search found the definition in
  `subscriptions_policy#002`. The original retry returned the same fragments
  and the graph abstained. A rewrite using the policy's terms for the duplicate
  complaint procedure retrieved `subscriptions_policy#003`. Gemma cited the
  procedure and recommended flagging the second transaction, then filing a
  complaint with the provider or requesting a bank chargeback.
- **High PGE bill.** The original question about the 400 PLN threshold was
  answered from the first retrieval of `utility_contracts_faq#002`. A 460 PLN
  variant required a retry using terms for the high-bill procedure, meter
  reading, and a complaint. Gemma then cited the fragment and gave all three steps.
- **Additional wording.** Before the document vocabulary change, Gemma abstained
  on both variants. After the change, it gave cited answers for the 460 PLN bill
  and two identical Spotify charges on the same day.

## Reproducing the benchmark

For direct comparison with the historical results, check out revision
`35b3de8` and use the original documents and questions. The same commands run
the current English benchmark from the current revision.

```bash
HF_HUB_OFFLINE=1 uv run --no-sync python -m agent_project.rag.evaluate --mode local --report /tmp/rag-local.md
HF_HUB_OFFLINE=1 uv run --no-sync python -m agent_project.rag.evaluate --mode heuristic --report /tmp/rag-heuristic.md
```
