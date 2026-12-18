# Household Expense Checker Agent - Mateusz Dębowski 416061

Analyzes household transactions for duplicate charges and unexpected expenses.
The agent combines transaction tools, explicit approval for deletion, answers
grounded in household policy documents, and local receipt matching.

## Setup

Clone the repository and install its dependencies:

```bash
git clone <your-repository-url>
cd <your-repository-directory>
uv sync --locked
cp .env.example .env
uv run pytest
```

Configure your local model endpoint in `.env`. The example targets Ollama at
`http://localhost:11434/v1` with
`MODEL_NAME=hf.co/unsloth/gemma-4-12b-it-GGUF:Q4_K_M`. This was the model used
for the [RAG](evidence/rag_iteration_1.md) and
[Vision](evidence/vision_evaluation_report.md) evaluations. Local inference does
not incur API charges. Start Ollama and verify the exact installed model name
before testing:

```bash
uv run python -c 'from agent_project.llm import OpenRouterClient; print(OpenRouterClient().complete([{"role": "user", "content": "Reply with exactly MODEL_READY"}])["text"])'
```

## Project Brief

The agent helps people who manage a household budget investigate unclear charges,
possible duplicates, and unexpected expenses. It can choose a follow-up tool
after inspecting the result of a search, a transaction lookup, or a spending
comparison. See the [multi-step trace](evidence/trace_successful.jsonl) and the
[trace of a run reaching the step limit](evidence/trace_unsuccessful.jsonl).
These two files are English translations of historical runs. The original
recordings and input text are available in Git history at revision `35b3de8`.

- **Transaction review** uses sanitized JSON data. The agent can search records,
  flag potential duplicates, compare spending against historical ranges, and
  assign categories through the [controlled tools](#tools-and-application-controls).
- **Policy questions** use a separate RAG workflow over household documents. It
  checks citations against retrieved fragments and can ask for clarification or
  report missing evidence.
- **Receipt matching** uses a local model to read the merchant, date, total,
  and currency from a JPEG. Vision matches those fields against transactions
  in an isolated copy of the dataset and asks for clarification when multiple
  records match. The examples and evaluation use synthetic receipts.

The original target of automatically categorizing 90% of routine transactions
remains an unevaluated goal. The linked reports document the measured RAG and
receipt-matching results. Use sanitized data for all workflows. Bank
credentials and unredacted personal information are outside the project scope.

## Implemented architecture

- **`agent.py`:** Bounded model/tool loop and the deterministic
  `execute_controlled_tool` controller.
- **`models.py`:** Pydantic argument models shared by validation and generated
  tool schemas. The controller forbids extra fields and validates strict types.
- **`tools.py`:** Domain functions and append-only event ledger.
- **`mcp_server.py`:** Local FastMCP stdio adapter using the same controller,
  models, functions, and state as the agent.
- **`llm.py`:** OpenAI-compatible local/OpenRouter client and `MockClient`.
  Live responses include model/provider, latency and usage. The client defaults
  to 1,024 output tokens and a 300-second read timeout.
- **`tracing.py`:** JSONL events with basic field-based secret redaction.
- **`multitool_demo.py`:** Isolated live-run demonstration and evidence validation.
- **`vision/`:** Local JPEG preparation, bounded planning, read-only receipt matching, and JSONL run metadata.
- **`data/transactions.json`:** Sanitized, immutable baseline dataset.
- **`data/transaction_changes.jsonl`:** Generated append-only state changes.
- **`traces/` and `evidence/`:** Working traces and verification results.

## Run the web application

The browser UI serves the same controlled domain logic as the CLI and MCP
tools. Start it from the repository root:

```bash
uv run python -m agent_project.web
```

Open `http://127.0.0.1:8765` in your local browser. The service listens on the
loopback interface only (`127.0.0.1` is the only accepted `--host`), so it is
not reachable from a LAN or from other devices. Alternative options:

```bash
uv run python -m agent_project.web --port 8890 \
  --data-path /tmp/transactions.json \
  --changes-path /tmp/changes.jsonl
```

Stop the service with Ctrl+C; the process exits cleanly and releases the port.
A subsequent start on the same port works without extra steps because the
disk files (baseline and append-only ledger) carry all persistent state.

### Local model configuration

The service starts and reads data without a model: opening the page shows the
English transaction list and never starts an analysis. Starting an analysis
requires the local model configured in `.env` (`MODEL_NAME`, `LLM_BASE_URL`,
for example the Ollama-compatible endpoint from the Setup section above).
Without a reachable model, a started run fails with an English catalog
message and the page keeps working for reads.

### Consents, conflicts and limitations

- Deleting a transaction or overwriting its existing category requires an
  explicit, one-time decision in the web UI. The pending-decision card applies
  to one transaction and the proposed action. For an overwrite, it shows the
  current and proposed categories. Assigning a category to an uncategorized
  transaction follows the regular reversible write path.
- There is no inference cancellation. A started analysis runs to a terminal
  status (`completed`, `step limit reached` or `failed`); while a run is
  active the start button is disabled and any other start attempt is
  rejected with a conflict message instead of being queued.
- A service restart discards in-memory session, run and pending-decision
  state. A pending decision cannot be completed after a restart: a stale
  start attempt gets a `409 instance_changed` answer from the backend and
  the page only asks you to refresh and start a new analysis. Already-approved
  effects stay in the append-only ledger.
- P1 items stay out of the MVP scope and are not implemented in this UI:
  the run-details view (AC-27) and manual category correction with undo
  (AC-28–AC-29).

## Tools and application controls

| Tool | Type | Application-controlled result |
| --- | --- | --- |
| `search_transactions` | Read-only | Filters by query, merchant, category, amount and limit (1–50). |
| `get_transaction_details`, `compute_budget_baseline`, `find_duplicate_candidates` | Read-only | Details, statistics and duplicate candidates without state changes. |
| `get_transactions` | Compatibility alias | Uses the search schema and controller dispatch. |
| `assign_category` | Reversible write | Assigns a category to an uncategorized transaction and returns an `action_id`. Changing an existing category requires explicit approval in the web app. |
| `undo_category_assignment` | Reversible write | Rejects missing/reverted actions and newer changes to the same transaction, including same-value overwrites. |
| `delete_flagged_transaction` | Sensitive | Returns `confirmation_required` unless a trusted application callback explicitly returns literal `True`. |

The model proposes a name and JSON arguments; Python decides whether execution
is allowed. Unknown names, invalid arguments and state conflicts become
structured observations for the next model decision.

```mermaid
flowchart LR
    Model[Model proposes a tool call] --> Controller[Python allowlist and validation]
    MCP[MCP client] --> Adapter[FastMCP allowlist]
    Adapter --> Controller
    Controller --> Read[Read-only domain functions]
    Controller --> State[Write and undo state checks]
    Controller --> Approval[Trusted application confirmation]
    Read --> Baseline[Immutable baseline]
    State --> Ledger[Append-only ledger]
    Approval -->|Only literal True| Ledger
    Approval -->|No approval| Pending[confirmation_required or confirmation_denied]
    Read --> Observation[Structured observation]
    State --> Observation
    Pending --> Observation
    Observation --> Model
```

`confirmed=True` supplied by the model is not approval. Without a callback,
deletion returns an ID such as `pending_del_tx_104` and changes nothing; the
application must obtain real user consent before a callback authorizes a retry.
The generic command-line agent does not implement an interactive approval UI.
Use only sanitized datasets and do not attach a callback that approves every call.

Writes append events to the ledger, never rewrite the baseline. Effective state
is reconstructed from both files; undo also records an event rather than deleting
history. Concurrent multi-process ledger writes are not claimed to be supported.

## Local MCP server

Start the stdio server from the repository root:

```bash
uv run python -m agent_project.mcp_server
```

It exposes exactly `search_transactions`, `assign_category`, and
`compute_budget_baseline`. Deletion and tools outside this MCP allowlist cannot
be called through this interface. Category assignment through MCP applies to
uncategorized transactions. Attempting to change an existing category returns
`already_assigned`, including when the client sends `force_override=True`.

A host application can choose isolated data paths at process startup:

```bash
uv run python -m agent_project.mcp_server \
  --data-path /path/to/transactions.json \
  --changes-path /path/to/changes.jsonl
```

These paths are not model-controlled tool arguments. The server expects MCP
messages on stdin and emits protocol messages on stdout, not an interactive
text prompt.

For clients using an `mcpServers` configuration, adapt the paths below:

```json
{
  "mcpServers": {
    "household-expenses": {
      "command": "/absolute/path/to/ai-agent/.venv/bin/python",
      "args": ["-m", "agent_project.mcp_server"],
      "cwd": "/absolute/path/to/ai-agent"
    }
  }
}
```

Client configuration formats vary; `cwd` must point to the project, or the
environment must otherwise make the installed package available. Use the
read-only tools for a first smoke test, because `assign_category` writes events.

## Live adaptation evidence

With the configured model server running and loopback networking permitted:

```bash
uv run python -m agent_project.multitool_demo --trace /tmp/multitool-adaptation.jsonl
```

This runs the real local model on a temporary copy of the baseline and a fresh
temporary ledger, without an approval hook. It does not change working project
data or the real ledger. The model must choose at least two distinct tools across
turns, observe data before requesting deletion, and react to
`confirmation_required` with an approval question containing the pending action
ID; state must remain unchanged and responses must include latency and usage.

Only a validated live run creates `evidence/trace_multitool_adaptation.jsonl`.
Rejected runs and connection failures are retained separately as
`evidence/trace_multitool_adaptation_attempt_<timestamp>.jsonl`; exit status is
nonzero. Injected test clients cannot create the canonical success artifact.
Existing evidence is never overwritten; choose a new name for another run:

```bash
uv run python -m agent_project.multitool_demo \
  --trace evidence/trace_multitool_adaptation_run2.jsonl
```

The December 11 English demonstration with local Gemma returned
`status: passed` and `errors: []`. The trace records the following sequence.
[Multitool demonstration trace](evidence/trace_multitool_adaptation.jsonl)

- **Step 1:** `search_transactions` returned Spotify transactions.
- **Step 2:** `delete_flagged_transaction` returned `confirmation_required`.
- **Step 3:** The model asked for approval for `tx_104`, included
  `pending_del_tx_104`, and stated that no transaction had been deleted.
- **Validation:** `accepted: true`, `errors: []`, with the baseline hash unchanged.

The trace records the local model
`hf.co/unsloth/gemma-4-12b-it-GGUF:Q4_K_M`.

For historical context, the automated device shell blocked loopback access
(`connect: operation not permitted`) during an earlier attempt on 2026-10-25.
That attempt returned `APIConnectionError`. Its
[translated trace](evidence/trace_multitool_adaptation_attempt_20261025_002216_103533.jsonl)
retains the original outcome.

Trace events include `agent_start`, `model_response`, `tool_result`, terminal
agent status, and demo validation or failure. Basic redaction is not a complete
PII scrubber; inspect evidence for secrets, personal data and absolute paths
before submitting it. A successful trace documents one observed run, not a
model quality or hardware-memory benchmark.

## Working with Gemma Locally

- The model usually requests one tool call per turn. Inform it in the system
  prompt that independent calls may be requested together.
- For typed output, such as category assignments or parsed receipt data, offer
  one tool whose parameters match your Pydantic schema and validate its arguments.
  Keep `tool_choice` at its default (`"auto"`), and provide list maximum lengths;
  free-form JSON output can repeat itself until token exhaustion.
- Results vary between runs. Run your evaluation set at least three times locally
  and report both the average and worst-case performance.
- Use `MockClient` in automated unit tests (`pytest`) to ensure fast, deterministic CI.
- Keep verification traces in `evidence/`. Check them first for keys,
  personal data, and absolute local paths.

## State, Memory, RAG, and Execution Graphs

The agent uses a stateful Retrieval-Augmented Generation (RAG) workflow with
**LangGraph**, **FastEmbed** local embeddings, and programmatic citation verification.

### Key Capabilities

1. **Domain Knowledge Documents (`data/documents/`):**
   - `household_budget_policy.md`: Budget categories, monthly caps, 80% warning and 100% stop rules.
   - `utility_contracts_faq.md`: PGE electricity contract, 14-day payment deadlines, and high-bill (>400 PLN) procedures.
   - `subscriptions_policy.md`: Approved streaming limits (e.g. Spotify 24.99 PLN) and duplicate charge handling.
   - `warranties_and_receipts.md`: Mandatory retention rules (24-month electronics warranty, receipts >= 100 PLN).

2. **Local FastEmbed Indexing (`agent_project.rag.index`):**
   - Embeddings run 100% offline using `BAAI/bge-small-en-v1.5` (~65 MB ONNX model cached in `.cache/fastembed/`).
   - Markdown documents are segmented into contextual chunks with section headings and token counters.
   - Build or refresh the vector index:
     ```bash
     uv run python -m agent_project.rag.index
     ```

3. **LangGraph Stateful Execution Graph (`agent_project.rag.graph`):**
   - Cyclical StateGraph with bounded query rewriting loop (`max_retries=1`).
   - Explicit evidence classification: `complete`, `need_better_query`, `ambiguous`, or `lacks_evidence`.
   - Programmatic citation verification in Python: every `[source: chunk_id]` tag is validated against retrieved chunks; invalid citations are stripped automatically.
   - Explicit abstention (`abstain`): when knowledge is absent, the agent refuses to answer and names the exact missing topics.

```mermaid
flowchart TD
    Start([START]) --> Retrieve[retrieve]
    Retrieve --> Grade[grade_evidence]
    Grade -->|complete| Generate[generate_answer]
    Grade -->|"need_better_query (retries < max)"| Rewrite[rewrite_query]
    Grade -->|"need_better_query (limit reached)"| Abstain[abstain]
    Grade -->|ambiguous| Clarify[clarify]
    Grade -->|lacks_evidence| Abstain
    Rewrite --> Retrieve
    Generate --> EndNode([END])
    Abstain --> EndNode
    Clarify --> EndNode
```

### Running the RAG Demonstration (`agent_project.rag.demo`)

Run the grounded answer and explicit abstention scenarios in heuristic mode.

```bash
uv run python -m agent_project.rag.demo \
  --output-grounded /tmp/rag-grounded.jsonl --output-abstain /tmp/rag-abstain.jsonl
```

The repository includes English local-model recordings of the
[grounded answer](evidence/trace_rag_grounded.jsonl) about the PGE payment
deadline and [abstention](evidence/trace_rag_abstain.jsonl) on cryptocurrency
limits.

Run the Spotify retry with local Gemma and the FastEmbed index. Choose a fresh
output path to keep earlier traces.

```bash
uv run python -m agent_project.rag.demo --local-retry --output-retry /tmp/rag-retry.jsonl
```

In the [recorded retry](evidence/trace_rag_retry.jsonl), the first search found
the definition of a duplicate charge. Gemma identified the missing complaint
procedure. The graph ran
`retrieve → grade_evidence → rewrite_query → retrieve → grade_evidence → generate_answer`.
The domain rewrite brought in `subscriptions_policy#003`, and Gemma cited it
in the answer. The trace records the assessment and rewrite sources.

### Running the Evaluation Benchmark (`agent_project.rag.evaluate`)

Run the same 10 questions with the configured local Gemma and the deterministic
heuristics. The local run uses the loopback `LLM_BASE_URL` and `MODEL_NAME` from
`.env`. Build the FastEmbed cache first.

```bash
uv run python -m agent_project.rag.evaluate --mode local --report /tmp/rag-local.md
uv run python -m agent_project.rag.evaluate --mode heuristic --report /tmp/rag-heuristic.md
```

Reports show the expected and observed behavior, retrieval, facts, citations,
and a per-question `PASS` or `FAIL`. Answer cases require the expected facts and
valid citations. The designated retry case also requires two recorded searches
with different queries. The high-bill PGE case accepts a direct answer when
the first search finds the procedure. The fact rubric normalizes PLN amounts
and groups equivalent phrases.

See the recorded [local-model results](evidence/rag_evaluation_local.md) and
[heuristic results](evidence/rag_evaluation_heuristic.md).

See the [first RAG quality iteration report](evidence/rag_iteration_1.md) for
the before-and-after results with local Gemma.

## Match a receipt locally

Start Ollama with the vision-capable model installed. Set `MODEL_NAME` to the
installed model name and `LLM_BASE_URL` to a loopback HTTP endpoint in `.env`.
The evaluation used `hf.co/unsloth/gemma-4-12b-it-GGUF:Q4_K_M` at
`http://127.0.0.1:11434/v1`.

Run the bundled synthetic example from the repository root.

```bash
uv run python -m agent_project.vision "Match the receipt in the photo to a transaction." \
  --image tests/data/vision/receipt_a.jpg \
  --data-path tests/data/vision/transactions.json
```

The example returns `matched` for `tx_vision_a`. Supply one JPEG of at most
5 MiB and 12 megapixels. Matching supports PLN and requires an exact date,
total, and merchant name after text normalization. Omit `--data-path` to
use `data/transactions.json`. Each run reads an isolated copy of the selected
dataset with an empty ledger.

The CLI prints a JSON result and saves run metadata to
`traces/vision_<run_id>.jsonl`. Exit code 0 covers a match, no match, or a
request for clarification. Exit code 2 indicates an input or configuration
error. Exit code 1 covers a blocked action, a step limit, or another failure,
including a failure to save the trace.

Vision uses local Gemma 12B with reasoning disabled and reads the printed final
total. Real-receipt trials found that date and merchant transcription errors
can prevent a match. See the [Vision evaluation report](evidence/vision_evaluation_report.md#real-receipt-evaluation)
for the results, model comparison, and release recommendation.

### Vision architecture

The local model proposes one action per inference attempt. The application
validates the action and its arguments, controls access to the read-only
sandbox, and builds the result from the sandbox observation.

```mermaid
flowchart TD
    Input["CLI input: goal, receipt JPEG, transaction data"] --> Prepare

    subgraph App["Application-controlled execution"]
        Prepare["Validate input and prepare an isolated copy with an empty ledger"]
        Budget{"Fewer than 12 inference attempts used?"}
        Validate{"Valid response with one allowed action and valid arguments?"}
        Action{"Which action?"}
        Sandbox["Read-only sandbox: match receipt against transactions"]
        ReadCheck{"Did the lookup succeed?"}
        Errors{"Second consecutive read error?"}
        Observe["Return match observation to the model"]
        ObserveError["Clear the last match and return a tool_error observation"]
        HasMatch{"Current match observation available?"}
        Outcome["Return matched, no_match, or needs_clarification for ambiguity"]
        Clarify["Return needs_clarification with missing fields"]
        Reject["Return action_denied or model_protocol_error"]
        Failure["Stop with the corresponding error"]
        Limit["Return step_limit_reached"]
    end

    Model["Local Ollama model: proposes the next action"]
    Output["CLI output: JSON result and JSONL trace"]

    Prepare -->|Ready| Budget
    Prepare -->|Input, configuration, or sandbox error| Failure
    Budget -->|Yes| Model
    Budget -->|No| Limit
    Model -->|Response| Validate
    Model -->|Model call fails| Failure
    Validate -->|Yes| Action
    Validate -->|No| Reject
    Action -->|match_receipt| Sandbox
    Action -->|request_clarification| Clarify
    Action -->|finish| HasMatch
    Sandbox --> ReadCheck
    ReadCheck -->|Yes| Observe
    ReadCheck -->|No| Errors
    Errors -->|No| ObserveError
    Errors -->|Yes| Failure
    Observe --> Budget
    ObserveError --> Budget
    HasMatch -->|Yes| Outcome
    HasMatch -->|No| Reject
    Outcome --> Output
    Clarify --> Output
    Reject --> Output
    Failure --> Output
    Limit --> Output
```

## Commands

```bash
uv run pytest
uv run ruff check .
uv run python -m agent_project.agent "Check for duplicate subscription charges"
uv run python -m agent_project.mcp_server
uv run python -m agent_project.multitool_demo --trace /tmp/multitool-adaptation.jsonl
uv run python -m agent_project.rag.index
uv run python -m agent_project.rag.demo \
  --output-grounded /tmp/rag-grounded.jsonl --output-abstain /tmp/rag-abstain.jsonl
uv run python -m agent_project.rag.evaluate --mode local --report /tmp/rag-local.md
```

The deterministic suite covers validation, state transitions, trusted approval,
observation-driven mock scenarios, a real MCP stdio subprocess, and the live-demo
validator. It does not call a real model or use the network. In a sandbox with
the existing virtual environment and restricted cache access, use:

```bash
UV_CACHE_DIR=/tmp/ai-agent-uv-cache UV_OFFLINE=1 uv run --no-sync pytest -ra
UV_CACHE_DIR=/tmp/ai-agent-uv-cache UV_OFFLINE=1 uv run --no-sync ruff check .
```

### Browser test components

The automated browser test (`tests/test_browser_env.py`) opens the real
locally served UI in headless Chromium while the backend model client stays
stubbed (`tests/browser_env.py` builds the app on an isolated loopback port
with disposable temporary data). The test tooling is an explicit development
dependency, and the browser binary is installed once as a component, not
during test runs:

```bash
uv sync --group dev            # installs httpx, pytest, ruff and pytest-playwright
uv run --no-sync playwright install chromium   # one-time headless Chromium binary
uv run --no-sync pytest tests/test_browser_env.py
```

No model is downloaded or invoked as part of the tests: the scripted offline
client answers all backend calls, so the browser test runs without a live
model, network access, or writes to the working ledger.
