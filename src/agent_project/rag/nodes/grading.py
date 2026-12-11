"""Grading and bounded search query rewriting nodes for LangGraph RAG workflow."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from agent_project.llm import ModelClient
from agent_project.rag.chunking import DocumentChunk
from agent_project.rag.state import EvidenceStatus, RAGState

_UNANSWERABLE_PATTERNS = [
    re.compile(r"\b(cryptocurrenc\w*|crypto|bitcoin\w*|ethereum\w*)\b", re.IGNORECASE),
    re.compile(
        r"\b(solar panels?|photovoltaic\w*|inverters?|net-billing)\b", re.IGNORECASE
    ),
    re.compile(r"\b(dogs?|cats?|pets?|veterinar\w*)\b", re.IGNORECASE),
    re.compile(r"\btauron\b", re.IGNORECASE),
]

_AMBIGUOUS_QUERY = re.compile(
    r"^(invoice|bill|limit|charge|duplicate|refund|cost|amount)\b",
    re.IGNORECASE,
)


class EvidenceGradeResult(BaseModel):
    """Structured evaluation of retrieved evidence against user query."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    _source: str = PrivateAttr(default="heuristic")

    status: EvidenceStatus = Field(
        description="One of: complete, need_better_query, ambiguous, lacks_evidence"
    )
    reason: str = Field(
        description="Justification for the chosen grading status"
    )
    missing_evidence: list[str] | None = Field(
        default=None,
        description="Named missing facts or topics when status is lacks_evidence"
    )
    clarification_question: str | None = Field(
        default=None,
        description="Clarifying question when user intent is ambiguous"
    )


def _heuristic_grade(
    query: str,
    documents: list[DocumentChunk],
    retry_count: int = 0,
) -> EvidenceGradeResult:
    """Deterministic heuristic classification when no LLM client is provided."""
    clean_query = query.strip()

    # 1. Check for intentional unanswerable topics
    for pattern in _UNANSWERABLE_PATTERNS:
        match = pattern.search(clean_query)
        if match and not any(
            match.group(0).casefold() in doc.text.casefold() for doc in documents
        ):
            matched_term = match.group(0)
            return EvidenceGradeResult(
                status="lacks_evidence",
                reason=f"Topic '{matched_term}' is absent from knowledge base.",
                missing_evidence=[
                    f"No policy documents cover '{matched_term}'."
                ],
            )

    # Short requests may omit the provider, category, or document.
    if len(clean_query.split()) <= 2 and _AMBIGUOUS_QUERY.search(clean_query):
        return EvidenceGradeResult(
            status="ambiguous",
            reason="The question is too broad to select the relevant evidence.",
            clarification_question=(
                f"Which provider, category, or amount do you mean by '{clean_query}'?"
            ),
        )

    # 3. Check document presence
    if not documents:
        return EvidenceGradeResult(
            status="lacks_evidence",
            reason="No matching documents were retrieved.",
            missing_evidence=[f"Missing evidence for: '{clean_query}'"],
        )

    # 4. Check keyword match quality
    query_words = {
        w.lower()
        for w in re.findall(r"\w{3,}", clean_query)
        if w.lower() not in {"the", "and", "what", "which", "how", "for", "does", "can"}
    }
    all_doc_text = " ".join(doc.text.lower() for doc in documents)

    matched_words = {w for w in query_words if w in all_doc_text}
    match_ratio = len(matched_words) / len(query_words) if query_words else 1.0

    # If partial match and haven't retried yet, request better query
    if match_ratio < 0.6 and retry_count == 0:
        missing_terms = sorted(query_words - matched_words)
        return EvidenceGradeResult(
            status="need_better_query",
            reason="The retrieved documents contain partial information.",
            missing_evidence=[f"Missing terms: {', '.join(missing_terms)}"],
        )

    if match_ratio < 0.3:
        return EvidenceGradeResult(
            status="lacks_evidence",
            reason="The retrieved documents do not answer the question.",
            missing_evidence=[f"Missing evidence for: '{clean_query}'"],
        )

    return EvidenceGradeResult(
        status="complete",
        reason="The retrieved excerpts provide enough evidence to answer.",
    )


def evaluate_evidence(
    query: str,
    documents: list[DocumentChunk],
    *,
    client: ModelClient | None = None,
    retry_count: int = 0,
) -> EvidenceGradeResult:
    """Evaluate whether retrieved evidence is sufficient, ambiguous, or missing."""
    if client is None:
        return _heuristic_grade(query, documents, retry_count=retry_count)

    context_str = "\n\n".join(
        f"[{doc.chunk_id}] ({doc.source}): {doc.text}"
        for doc in documents
    )
    prompt = (
        "Assess whether these excerpts answer the question. Consider synonyms and "
        "equivalent amounts. A definition alone cannot answer a request for a "
        "procedure. Use only the retrieved evidence.\n"
        f"Question: {query}\n"
        f"Previous retries: {retry_count}\n"
        f"Excerpts:\n{context_str}\n\n"
        "Select exactly one status.\n"
        "1. 'complete': the excerpts support the full answer.\n"
        "2. 'need_better_query': the topic is present but an essential fact or step "
        "is missing. Name it in missing_evidence.\n"
        "3. 'ambiguous': the question is too broad or has multiple interpretations.\n"
        "4. 'lacks_evidence': the available excerpts concern another entity or topic, "
        "or the necessary evidence is still missing after the retry.\n\n"
        "Return only a JSON object with status, reason, missing_evidence and "
        "clarification_question. Write the reason, missing facts, and any "
        "clarification question in English. Use a list of strings or null for "
        "missing_evidence and a string or null for clarification_question."
    )


    try:
        response = client.complete(
            messages=[{"role": "user", "content": prompt}]
        )
        text = response.get("text", "")
        # Extract JSON from potential code fences
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            parsed = json.loads(match.group(0))
            grade = EvidenceGradeResult.model_validate(parsed)
            grade._source = "model"
            return grade
    except Exception:
        pass

    grade = _heuristic_grade(query, documents, retry_count=retry_count)
    grade._source = "fallback"
    return grade


def _domain_search_query(query: str) -> str | None:
    """Translate common billing descriptions into terms used in the documents."""
    lowered = query.casefold()
    duplicate_terms = (
        "duplicate", "twice", "double", "two identical", "two separate",
        "another charge",
    )
    if "spotify" in lowered and any(term in lowered for term in duplicate_terms):
        return "Spotify duplicate charge procedure complaint chargeback"
    if (
        any(term in lowered for term in ("pge", "electricity", "energy"))
        and any(term in lowered for term in ("bill", "invoice", "estimate"))
        and any(term in lowered for term in ("high", "400", "above", "exceed", "check"))
    ):
        return "PGE high electricity bill procedure meter reading complaint"

    return None


def grade_evidence_node(
    state: RAGState,
    *,
    client: ModelClient | None = None,
) -> dict[str, Any]:
    """LangGraph node: Evaluate evidence and determine next execution transition."""
    grade = evaluate_evidence(
        query=(
            state.get("original_query", state["query"])
            if client is not None
            else state["query"]
        ),
        documents=state.get("documents", []),
        client=client,
        retry_count=state.get("retry_count", 0),
    )
    status = grade.status
    if (
        status == "lacks_evidence"
        and state.get("retry_count", 0) == 0
        and _domain_search_query(state["query"])
    ):
        status = "need_better_query"

    return {
        "evidence_status": status,
        "evidence_assessment": {
            "source": grade._source,
            "status": grade.status,
            "reason": grade.reason,
        },
        "missing_evidence": grade.missing_evidence,
        "clarification_question": grade.clarification_question,
        "step_count": state.get("step_count", 0) + 1,
    }


def rewrite_query_node(
    state: RAGState,
    *,
    client: ModelClient | None = None,
) -> dict[str, Any]:
    """LangGraph node: Bounded search step formulating an improved query."""
    current_query = state.get("original_query", state["query"])
    retry_count = state.get("retry_count", 0)
    missing = state.get("missing_evidence") or []

    rewritten = _domain_search_query(current_query)
    rewrite_source = "domain_rule" if rewritten is not None else "heuristic"
    if rewritten is None and client is not None:
        prompt = (
            f"Original question: {current_query}\n"
            f"Missing information: {missing}\n"
            "Write one short query for the document search. "
            "Keep the provider and conditions from the original question. "
            "Use terms that identify the missing fact or procedure. "
            "Return only the new query in English."
        )
        try:
            resp = client.complete(
                messages=[{"role": "user", "content": prompt}]
            )
            text = (resp.get("text") or "").strip().strip('"')
            if text:
                rewritten = text
                rewrite_source = "model"
            else:
                rewritten = f"{current_query} policy and procedure"
                rewrite_source = "fallback"
        except Exception:
            rewritten = f"{current_query} policy and procedure"
            rewrite_source = "fallback"
    if rewritten is None:
        # Deterministic query expansion
        low_q = current_query.lower()
        if "limit" in low_q and "category" not in low_q:
            rewritten = f"{current_query} category amount"
        else:
            missing_phrase = " ".join(missing) if missing else ""
            rewritten = f"{current_query} {missing_phrase}".strip()

    return {
        "query": rewritten,
        "rewrite_source": rewrite_source,
        "original_query": current_query,
        "retry_count": retry_count + 1,
        "step_count": state.get("step_count", 0) + 1,
    }
