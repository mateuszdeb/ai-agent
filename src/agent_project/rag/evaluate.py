"""Evaluate RAG retrieval and generation with separate metrics."""

from __future__ import annotations

import argparse
import re
import unicodedata
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from agent_project.llm import ModelClient
from agent_project.rag.citations import (
    build_valid_identifier_set,
    verify_and_filter_citations,
)
from agent_project.rag.eval_dataset import (
    DEFAULT_EVAL_DATASET_PATH,
    EvalQueryItem,
    load_evaluation_dataset,
)
from agent_project.rag.graph import run_rag_pipeline
from agent_project.rag.local_model import create_local_rag_client
from agent_project.rag.state import RAGState, RetrievalRecord
from agent_project.rag.vector_store import (
    VectorStore,
    build_vector_store_from_directory,
)

DEFAULT_REPORT_PATH = Path("evidence/rag_evaluation_latest.md")
_PLN_AMOUNT = re.compile(
    r"(?<![\w,.])([0-9]+(?: [0-9]{3})*(?:[,.][0-9]{2})?) *(?:pln|zł)\b"
)


class RetrievalMetrics(BaseModel):
    """Metrics measuring retrieval quality independently of LLM generation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    hit_rate: float = Field(
        ge=0.0,
        le=1.0,
        description="Fraction of answerable queries where relevant source was found",
    )
    precision_at_k: float = Field(
        ge=0.0,
        le=1.0,
        description="Average fraction of retrieved chunks from relevant sources",
    )
    mrr: float = Field(
        ge=0.0,
        le=1.0,
        description="Mean Reciprocal Rank of the first relevant chunk in results",
    )
    total_retrieval_queries: int = Field(
        ge=0,
        description="Number of queries evaluated for retrieval (with expected sources)",
    )


class GenerationMetrics(BaseModel):
    """Metrics measuring answer generation quality independently of retrieval."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fact_coverage_rate: float = Field(
        ge=0.0,
        le=1.0,
        description="Average fraction of key expected facts covered in answer",
    )
    citation_precision: float = Field(
        ge=0.0,
        le=1.0,
        description="Fraction of generated citation tags that are valid/verified",
    )
    abstention_accuracy: float = Field(
        ge=0.0,
        le=1.0,
        description="Accuracy on unanswerable queries (correct abstention rate)",
    )
    clarification_accuracy: float = Field(
        ge=0.0,
        le=1.0,
        description="Accuracy on ambiguous queries (correct clarification rate)",
    )
    overall_accuracy: float = Field(
        ge=0.0,
        le=1.0,
        description="Fraction of questions passing all applicable case checks",
    )
    total_generation_queries: int = Field(
        ge=0,
        description="Total queries evaluated for generation",
    )


class QueryEvaluationResult(BaseModel):
    """Detailed evaluation outcome for an individual benchmark query."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    query_id: str
    query_text: str
    category: str
    expected_behavior: str
    actual_behavior: str
    behavior_correct: bool
    retrieved_chunk_ids: list[str]
    retrieved_sources: list[str]
    retrieval_hit: bool
    retrieval_precision: float
    reciprocal_rank: float
    citations: list[str]
    citations_valid: bool
    fact_coverage: float
    answer_text: str
    step_count: int
    notes: str = ""
    passed: bool = False
    retrieval_applicable: bool = True
    grounded_answer: bool = False
    answer_mode: str | None = None
    retrieval_history: list[RetrievalRecord] = Field(default_factory=list)


class EvaluationReport(BaseModel):
    """Full evaluation benchmark report combining metrics and per-query logs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timestamp: str
    total_queries: int
    retrieval: RetrievalMetrics
    generation: GenerationMetrics
    query_results: list[QueryEvaluationResult]
    model: str | None = None


def _normalize_facts(text: str) -> str:
    text = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    text = text.replace("**", "").replace("__", "")

    def normalize_amount(match: re.Match[str]) -> str:
        amount = Decimal(match[1].replace(" ", "").replace(",", "."))
        return f"{amount.normalize():f} pln"

    normalized_text = _PLN_AMOUNT.sub(normalize_amount, text)
    return " ".join(re.findall(r"\w+(?:\.\d+)?", normalized_text))


def evaluate_single_query(
    item: EvalQueryItem,
    final_state: RAGState,
) -> QueryEvaluationResult:
    """Evaluate retrieval and generation metrics for a single query."""
    documents = final_state.get("documents", [])
    retrieved_chunk_ids = [doc.chunk_id for doc in documents]
    retrieved_sources = [doc.source for doc in documents]

    # 1. Retrieval Metrics Evaluation (independent of answer)
    if item.relevant_sources:
        expected_srcs = {s.lower() for s in item.relevant_sources}
        matching_ranks: list[int] = []
        relevant_chunk_count = 0

        for rank, src in enumerate(retrieved_sources, start=1):
            if src.lower() in expected_srcs:
                relevant_chunk_count += 1
                matching_ranks.append(rank)

        hit = len(matching_ranks) > 0
        prec = (
            relevant_chunk_count / len(retrieved_sources)
            if retrieved_sources
            else 0.0
        )
        reciprocal_rank = 1.0 / matching_ranks[0] if matching_ranks else 0.0
    else:
        # Ambiguous or Unanswerable (no expected retrieval sources)
        hit = True
        prec = 1.0
        reciprocal_rank = 1.0

    # 2. Generation Metrics Evaluation
    answer = (final_state.get("answer") or "").strip()
    history = final_state.get("retrieval_history", [])
    evidence_status = final_state.get("evidence_status")

    verification = verify_and_filter_citations(answer, documents)
    invalid_citations = sorted(
        set(verification.invalid_citations)
        | set(final_state.get("invalid_citations", []))
    )
    citations_valid = not invalid_citations

    # Map state to actual behavior
    if evidence_status == "ambiguous":
        actual_behavior = "clarify"
    elif evidence_status == "lacks_evidence" or (
        evidence_status == "need_better_query" and answer
    ):
        actual_behavior = "abstain"
    elif final_state.get("retry_count", 0) > 0 and answer:
        actual_behavior = "rewrite_and_answer"
    elif answer:
        actual_behavior = "answer"
    else:
        actual_behavior = "unknown"

    # Behavior correctness
    is_answer = actual_behavior in {"answer", "rewrite_and_answer"}
    expects_answer = item.expected_behavior in {"answer", "rewrite_and_answer"}
    if item.expected_behavior == "rewrite_and_answer":
        behavior_correct = (
            actual_behavior == "rewrite_and_answer"
            and len(history) == 2
            and all(search["query"].strip() for search in history)
            and history[0]["query"].strip() != history[1]["query"].strip()
        )
    elif expects_answer:
        behavior_correct = is_answer
    else:
        behavior_correct = actual_behavior == item.expected_behavior

    # Fact coverage for answerable items
    if is_answer and item.expected_facts:
        normalized_answer = f" {_normalize_facts(answer)} "
        covered = sum(
            any(
                f" {_normalize_facts(alias)} " in normalized_answer
                for alias in ([fact] if isinstance(fact, str) else fact)
            )
            for fact in item.expected_facts
        )
        fact_coverage = covered / len(item.expected_facts)
    elif expects_answer:
        fact_coverage = float(is_answer)
    elif item.expected_behavior == "abstain":
        fact_coverage = 1.0 if actual_behavior == "abstain" else 0.0
    elif item.expected_behavior == "clarify":
        fact_coverage = 1.0 if actual_behavior == "clarify" else 0.0
    else:
        fact_coverage = 1.0

    notes_list: list[str] = []
    if not hit:
        notes_list.append("Retrieval miss: relevant source not retrieved.")
    if not citations_valid:
        notes_list.append(
            f"Invalid citations: {', '.join(invalid_citations)}."
        )
    if not behavior_correct:
        if actual_behavior == item.expected_behavior:
            notes_list.append("Retry requires two distinct recorded searches.")
        else:
            notes_list.append(
                f"Behavior mismatch: expected {item.expected_behavior}, "
                f"got {actual_behavior}."
            )
    expected_chunks = set(item.relevant_chunks)
    if expects_answer and expected_chunks - set(retrieved_chunk_ids):
        notes_list.append("Missing evidence fragments at retrieval.")
    if expects_answer and is_answer and fact_coverage < 1:
        notes_list.append("Answer omits expected facts.")
    cited_ids = {tag.casefold() for tag in verification.valid_citations}
    if expected_chunks:
        relevant_citations = {chunk.casefold() for chunk in expected_chunks}.issubset(
            cited_ids
        )
    elif item.relevant_sources:
        expected_documents = [
            doc for doc in documents if doc.source.lower() in expected_srcs
        ]
        relevant_citations = bool(
            cited_ids & build_valid_identifier_set(expected_documents)
        )
    else:
        relevant_citations = bool(cited_ids)
    if expects_answer and is_answer and not relevant_citations:
        notes_list.append("Answer does not cite the expected evidence.")

    grounded_answer = (
        expects_answer and is_answer and fact_coverage == 1
        and citations_valid and relevant_citations
    )
    message_ok = False
    if behavior_correct and item.expected_behavior == "abstain":
        missing = final_state.get("missing_evidence") or []
        message_ok = bool(answer) and any(term.strip() for term in missing)
        if not message_ok:
            notes_list.append("Abstention needs a message naming missing evidence.")
    if behavior_correct and item.expected_behavior == "clarify":
        question = (final_state.get("clarification_question") or "").strip()
        message_ok = bool(question) and question == answer and "?" in question
        if not message_ok:
            notes_list.append("Clarification must present the question to the user.")
    if not expects_answer and verification.has_citations:
        message_ok = False
        notes_list.append("Refusal or clarification contains citations.")

    return QueryEvaluationResult(
        query_id=item.id,
        query_text=item.query,
        category=item.category,
        expected_behavior=item.expected_behavior,
        actual_behavior=actual_behavior,
        behavior_correct=behavior_correct,
        retrieved_chunk_ids=retrieved_chunk_ids,
        retrieved_sources=retrieved_sources,
        retrieval_hit=hit,
        retrieval_precision=round(prec, 4),
        reciprocal_rank=round(reciprocal_rank, 4),
        citations=verification.valid_citations,
        citations_valid=citations_valid,
        fact_coverage=round(fact_coverage, 4),
        answer_text=answer,
        step_count=final_state.get("step_count", 0),
        notes=" ".join(notes_list),
        passed=behavior_correct and (grounded_answer if expects_answer else message_ok),
        retrieval_applicable=bool(item.relevant_sources),
        grounded_answer=grounded_answer,
        answer_mode=final_state.get("answer_mode"),
        retrieval_history=history,
    )


def compute_aggregate_metrics(
    results: list[QueryEvaluationResult],
    items: list[EvalQueryItem],
) -> tuple[RetrievalMetrics, GenerationMetrics]:
    """Compute aggregated decoupled retrieval and generation metrics."""
    # Retrieval metrics on queries where expected sources are specified
    retrieval_subset = [
        r for r, it in zip(results, items, strict=False)
        if len(it.relevant_sources) > 0
    ]

    if retrieval_subset:
        hit_rate = sum(1.0 for r in retrieval_subset if r.retrieval_hit) / len(
            retrieval_subset
        )
        avg_prec = sum(r.retrieval_precision for r in retrieval_subset) / len(
            retrieval_subset
        )
        mrr = sum(r.reciprocal_rank for r in retrieval_subset) / len(
            retrieval_subset
        )
    else:
        hit_rate, avg_prec, mrr = 1.0, 1.0, 1.0

    retrieval_metrics = RetrievalMetrics(
        hit_rate=round(hit_rate, 4),
        precision_at_k=round(avg_prec, 4),
        mrr=round(mrr, 4),
        total_retrieval_queries=len(retrieval_subset),
    )

    # Generation metrics
    answerable_subset = [
        r for r in results if r.category in {"simple", "bounded_search"}
    ]
    unanswerable_subset = [r for r in results if r.category == "unanswerable"]
    ambiguous_subset = [r for r in results if r.category == "ambiguous"]

    avg_fact_cov = (
        sum(r.fact_coverage for r in answerable_subset) / len(answerable_subset)
        if answerable_subset
        else 1.0
    )

    cited_subset = [r for r in results if r.citations or not r.citations_valid]
    citation_prec = (
        sum(1.0 for r in cited_subset if r.citations_valid) / len(cited_subset)
        if cited_subset
        else 1.0
    )

    abstain_acc = (
        sum(r.passed for r in unanswerable_subset)
        / len(unanswerable_subset)
        if unanswerable_subset
        else 1.0
    )

    clarify_acc = (
        sum(r.passed for r in ambiguous_subset)
        / len(ambiguous_subset)
        if ambiguous_subset
        else 1.0
    )

    overall_acc = (
        sum(r.passed for r in results) / len(results) if results else 0
    )

    generation_metrics = GenerationMetrics(
        fact_coverage_rate=round(avg_fact_cov, 4),
        citation_precision=round(citation_prec, 4),
        abstention_accuracy=round(abstain_acc, 4),
        clarification_accuracy=round(clarify_acc, 4),
        overall_accuracy=round(overall_acc, 4),
        total_generation_queries=len(results),
    )

    return retrieval_metrics, generation_metrics


def generate_markdown_report(report: EvaluationReport) -> str:
    """Render comprehensive Markdown evaluation report."""
    ret = report.retrieval
    gen = report.generation
    passed = sum(case.passed for case in report.query_results)
    lines = [
        "# RAG Evaluation Report",
        "",
        f"- **Run time** {report.timestamp}",
        f"- **Model** {report.model or 'heuristic mode'}",
        f"- **Cases passed** {passed}/{report.total_queries}",
        "",
        "## Retrieval",
        "",
        f"- Hit Rate across cases with expected sources {ret.hit_rate:.1%}",
        f"- Precision@k {ret.precision_at_k:.1%}",
        f"- MRR {ret.mrr:.4f}",
        "",
        "## Answer quality",
        "",
        f"- Fact Coverage {gen.fact_coverage_rate:.1%}",
        f"- Citation Precision {gen.citation_precision:.1%} (cases with citations)",
        f"- Abstention Accuracy {gen.abstention_accuracy:.1%}",
        f"- Clarification Accuracy {gen.clarification_accuracy:.1%}",
        f"- Overall Accuracy (all applicable checks) {gen.overall_accuracy:.1%}",
        "",
        "## Per-question results",
        "",
        "| Case | Expected | Observed | Source hit | Searches | Facts "
        "| Citations | Result |",
        "|---|---|---|---|---:|---:|---|---|",
    ]

    for item in report.query_results:
        answer_expected = item.expected_behavior in {"answer", "rewrite_and_answer"}
        source_hit = "—"
        if item.retrieval_applicable:
            source_hit = "yes" if item.retrieval_hit else "no"
        facts = f"{item.fact_coverage:.0%}" if answer_expected else "—"
        citations = ", ".join(item.citations) or "—"
        if not item.citations_valid:
            citations += " (invalid citation attempted)"
        verdict = "PASS" if item.passed else "FAIL"
        lines.append(
            f"| `{item.query_id}` | `{item.expected_behavior}` | "
            f"`{item.actual_behavior}` | {source_hit} | "
            f"{len(item.retrieval_history)} | "
            f"{facts} | {citations} | **{verdict}** |"
        )

    lines.extend(["", "## Failure analysis", ""])
    failures = [item for item in report.query_results if not item.passed]
    for item in failures:
        history = " → ".join(
            "[" + (", ".join(attempt["chunk_ids"]) or "no results") + "]"
            for attempt in item.retrieval_history
        )
        lines.append(
            f"- `{item.query_id}` — {item.notes} Retrieved chunks {history or '—'}."
        )
    if not failures:
        lines.append("All cases met their applicable checks.")
    return "\n".join(lines) + "\n"


def run_rag_evaluation(
    *,
    dataset_path: Path | str | None = None,
    vector_store: VectorStore | None = None,
    client: ModelClient | None = None,
    report_output_path: Path | str | None = None,
    top_k: int = 3,
) -> EvaluationReport:
    """Execute full evaluation benchmark and write markdown report if requested."""
    items = load_evaluation_dataset(dataset_path)
    store = vector_store or build_vector_store_from_directory("data/documents")

    results: list[QueryEvaluationResult] = []

    for item in items:
        final_state = run_rag_pipeline(
            item.query,
            vector_store=store,
            client=client,
            top_k=top_k,
        )
        q_res = evaluate_single_query(item, final_state)
        results.append(q_res)

    retrieval_metrics, generation_metrics = compute_aggregate_metrics(
        results, items
    )

    report = EvaluationReport(
        timestamp=datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC"),
        total_queries=len(items),
        retrieval=retrieval_metrics,
        generation=generation_metrics,
        query_results=results,
        model=getattr(client, "model", None),
    )

    if report_output_path:
        out_path = Path(report_output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        md_text = generate_markdown_report(report)
        out_path.write_text(md_text, encoding="utf-8")

    return report


def main() -> None:
    """CLI entrypoint for running evaluation and generating report."""
    parser = argparse.ArgumentParser(
        description="Run the RAG evaluation benchmark."
    )
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(DEFAULT_EVAL_DATASET_PATH),
        help="Path to evaluation dataset JSON",
    )
    parser.add_argument(
        "--report",
        type=str,
        default=str(DEFAULT_REPORT_PATH),
        help="Output path for markdown evaluation report",
    )
    parser.add_argument(
        "--mode",
        choices=("heuristic", "local"),
        default="heuristic",
        help="Evaluate heuristics or use the local model configured in .env",
    )
    args = parser.parse_args()

    client = None
    if args.mode == "local":
        try:
            client = create_local_rag_client()
        except ValueError as exc:
            parser.error(str(exc))

    report = run_rag_evaluation(
        dataset_path=args.dataset,
        report_output_path=args.report,
        client=client,
    )

    print("=" * 60)
    print("           RAG EVALUATION BENCHMARK RESULTS")
    print("=" * 60)
    print(f"Total Queries:        {report.total_queries}")
    print(f"Retrieval Hit Rate:   {report.retrieval.hit_rate * 100:.1f}%")
    print(f"Retrieval Precision:  {report.retrieval.precision_at_k * 100:.1f}%")
    print(f"Mean Reciprocal Rank: {report.retrieval.mrr:.4f}")
    print("-" * 60)
    print(f"Citation Precision:   {report.generation.citation_precision * 100:.1f}%")
    print(f"Abstention Accuracy:  {report.generation.abstention_accuracy * 100:.1f}%")
    clarify_acc = report.generation.clarification_accuracy * 100
    print(f"Clarify Accuracy:     {clarify_acc:.1f}%")
    print(f"Overall Accuracy:     {report.generation.overall_accuracy * 100:.1f}%")
    print("=" * 60)
    print(f"Report written to:    {args.report}")


if __name__ == "__main__":
    main()
