from __future__ import annotations

from dataclasses import asdict
from time import perf_counter
from typing import Any, Awaitable, Callable, Mapping, Sequence

from .dialogue import prepare_state
from .evidence import Evidence
from .model import JsonModel, ModelError
from .prompts import COMMON, DRAFT_TASKS, PLAN_TASK, REVIEW_TASK

Retriever = Callable[[str, tuple[str, ...]], Awaitable[Sequence[Evidence]]]
StepSink = Callable[[dict[str, Any]], None]
MAX_HISTORY_TURNS = 4

DEFAULT_DIMENSIONS = {
    "zh-CN": ("方法", "数据集", "指标", "结果", "局限"),
    "en": ("Method", "Dataset", "Metric", "Findings", "Limitations"),
}

NO_EVIDENCE = {
    "zh-CN": "当前未取得支持这一问题的论文段落。",
    "en": "No supporting paper passages are currently available.",
}

UNRESOLVED = {
    "zh-CN": "当前证据不足以支持完整回答。",
    "en": "The current evidence does not support a complete answer.",
}


def _strings(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        raise ModelError(f"Model field {field!r} must be a list of nonempty strings.")
    return list(dict.fromkeys(item.strip() for item in value))


def _citations(sources: Any, evidence: dict[str, Evidence]) -> list[dict[str, Any]]:
    """Reject the whole source list if any reference cannot be located."""
    if not isinstance(sources, list) or not sources:
        return []
    citations: dict[tuple[str, str], dict[str, Any]] = {}
    for source in sources:
        if not isinstance(source, dict):
            return []
        chunk_id, quote = source.get("chunk_id"), source.get("quote")
        if not isinstance(chunk_id, str) or not isinstance(quote, str):
            return []
        passage = evidence.get(chunk_id)
        excerpt = passage.find_quote(quote) if passage else None
        if not excerpt:
            return []
        citations[chunk_id, excerpt] = {
            "chunk_id": passage.chunk_id,
            "doc_id": passage.doc_id,
            "title": passage.title,
            "page_start": passage.page_start,
            "page_end": passage.page_end,
            "quote": excerpt,
        }
    return list(citations.values())


def _claims(
    value: Any,
    evidence: dict[str, Evidence],
    mode: str,
    dimensions: tuple[str, ...],
) -> tuple[list[dict[str, Any]], int]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ModelError("Model field 'claims' must be an array of objects.")
    valid = []
    for index, item in enumerate(value):
        text = item.get("text")
        citations = _citations(item.get("sources"), evidence)
        if not isinstance(text, str) or not text.strip() or not citations:
            continue
        claim = {"id": index, "text": text.strip(), "citations": citations}
        if mode == "compare":
            kind, dimension = item.get("kind"), item.get("dimension")
            if dimension not in dimensions:
                continue
            docs = {citation["doc_id"] for citation in citations}
            doc_id = item.get("doc_id")
            if kind == "cell" and isinstance(doc_id, str) and docs == {doc_id}:
                claim["doc_id"] = doc_id
            elif kind not in ("conflict", "difference") or len(docs) < 2:
                continue
            claim.update(kind=kind, dimension=dimension)
        valid.append(claim)
    return valid, len(value) - len(valid)


def _add_evidence(
    passages: dict[str, Evidence],
    incoming: Sequence[Evidence],
    allowed: tuple[str, ...],
) -> list[str]:
    added = []
    for passage in incoming:
        if passage.doc_id not in allowed:
            continue
        previous = passages.get(passage.chunk_id)
        if previous is None:
            passages[passage.chunk_id] = passage
            added.append(passage.chunk_id)
        elif previous != passage:
            raise ValueError(f"Conflicting evidence records for chunk {passage.chunk_id!r}.")
    return added


def _ideas(draft: dict[str, Any]) -> dict[str, Any]:
    hypothesis, questions = draft.get("hypothesis"), draft.get("questions")
    if not isinstance(hypothesis, str) or not hypothesis.strip():
        raise ModelError("Socratic output requires a proposed hypothesis.")
    if not isinstance(questions, list) or not questions or any(
        not isinstance(item, dict)
        or any(not isinstance(item.get(key), str) or not item[key].strip()
               for key in ("question", "purpose"))
        for item in questions
    ):
        raise ModelError("Socratic output requires questions with a purpose.")
    checklist = _strings(draft.get("checklist"), "checklist")
    if not checklist:
        raise ModelError("Socratic output requires an experiment checklist.")
    return {
        "hypothesis": hypothesis.strip(),
        "questions": [
            {"question": item["question"].strip(), "purpose": item["purpose"].strip(),
             "field": item.get("field", "") if isinstance(item.get("field", ""), str) else ""}
            for item in questions
        ],
        "checklist": checklist,
    }


def _safe_ideas(state: dict[str, Any], language: str) -> dict[str, Any]:
    """Do not surface a proposal that failed the factual precondition check."""
    zh = language == "zh-CN"
    return {
        "hypothesis": "待核实研究前提后再提出假设。" if zh else "Verify the premises before proposing a hypothesis.",
        "questions": [{
            "question": state["next_question"] or (
                "哪些证据能检验研究前提？" if zh else "What evidence could test the premises?"
            ),
            "purpose": "明确可核查的研究条件" if zh else "Establish checkable conditions",
        }],
        "checklist": ["核对论文原文与实验条件" if zh else "Check sources and experimental conditions"],
    }


def _carry_over(candidates: list[dict], previous: list[dict], first_free: int) -> None:
    """Re-submit omitted verified facts to review. They can still be rejected."""
    for prior in previous:
        if not any(prior["text"] == new["text"] and prior["citations"] == new["citations"]
                   and prior.get("kind") == new.get("kind")
                   and prior.get("dimension") == new.get("dimension") for new in candidates):
            candidates.append({**prior, "id": first_free})
            first_free += 1


class ResearchAgent:
    """A request-scoped evidence workflow with optional targeted retrieval."""

    def __init__(self, model: JsonModel, retriever: Retriever | None = None) -> None:
        self.model = model
        self.retriever = retriever

    async def run(
        self,
        question: str,
        *,
        mode: str = "qa",
        evidence: Sequence[Evidence] = (),
        doc_ids: Sequence[str] | None = None,
        dimensions: Sequence[str] | None = None,
        language: str = "zh-CN",
        history: Sequence[Mapping[str, str]] = (),
        research_state: Mapping[str, Any] | None = None,
        on_step: StepSink | None = None,
        allow_follow_up: bool = True,
    ) -> dict[str, Any]:
        started = perf_counter()
        if mode not in DRAFT_TASKS or language not in DEFAULT_DIMENSIONS:
            raise ValueError("Use mode qa, compare, or socratic and language zh-CN or en.")
        if not isinstance(question, str) or not question.strip():
            raise ValueError("A nonempty question is required.")
        if doc_ids is None:
            doc_ids = tuple(passage.doc_id for passage in evidence)
        if isinstance(doc_ids, str) or any(
            not isinstance(doc_id, str) or not doc_id.strip() for doc_id in doc_ids
        ):
            raise ValueError("doc_ids must be a sequence of nonempty document IDs.")
        selected = tuple(dict.fromkeys(doc_ids))
        if mode == "compare" and len(selected) < 2:
            raise ValueError("Comparison requires at least two selected documents.")
        if dimensions is None:
            dimensions = DEFAULT_DIMENSIONS[language] if mode == "compare" else ()
        if isinstance(dimensions, str) or any(
            not isinstance(item, str) or not item.strip() for item in dimensions
        ):
            raise ValueError("dimensions must be a sequence of nonempty names.")
        requested = tuple(dict.fromkeys(dimensions))
        if mode == "compare" and not requested:
            raise ValueError("Comparison requires at least one dimension.")

        passages: dict[str, Evidence] = {}
        _add_evidence(passages, evidence, selected)
        steps: list[dict[str, Any]] = []
        tokens: list[int | None] = []
        retrieval_calls = 0

        async def call(instructions: str, payload: dict) -> dict:
            output = await self.model.complete(COMMON + instructions, payload)
            if not isinstance(output, dict):
                raise ModelError("The model must return a JSON object.")
            tokens.append(getattr(output, "total_tokens", None))
            return output

        def finish(result: dict, reason: str) -> dict:
            result["stop_reason"] = reason
            result["usage"] = {
                "model_calls": len(tokens),
                "retrieval_calls": retrieval_calls,
                "total_tokens": None if None in tokens else sum(tokens),
                "elapsed_ms": round((perf_counter() - started) * 1000, 2),
            }
            return result

        def record(stage: str, round_number: int, **details: Any) -> None:
            event = {"stage": stage, "round": round_number, **details}
            steps.append(event)
            if on_step:
                on_step(event.copy())

        task = {
            "mode": mode, "question": question.strip(), "language": language,
            "doc_ids": list(selected), "dimensions": list(requested),
        }
        if history:
            turns = history[-MAX_HISTORY_TURNS:]
            if any(
                not isinstance(turn, Mapping)
                or any(not isinstance(turn.get(key), str) or not turn[key].strip()
                       for key in ("question", "answer"))
                for turn in turns
            ):
                raise ValueError("Each conversation turn needs a nonempty question and answer.")
            task["history"] = [
                {"question": turn["question"], "answer": turn["answer"]} for turn in turns
            ]
        if mode == "socratic":
            state = prepare_state(research_state, question, language)
            old_goal = (research_state or {}).get("confirmed", {}).get("goal")
            if old_goal and old_goal != state["confirmed"].get("goal"):
                task.pop("history", None)
            task["research_state"] = state
        search_first = not passages and self.retriever is not None and bool(selected)
        if search_first:
            plan = await call(PLAN_TASK, task)
            lookup = plan.get("query")
            if not isinstance(lookup, str) or not lookup.strip():
                raise ModelError("The plan must provide a nonempty search query.")
            lookup = lookup.strip()
            checks = _strings(plan.get("checks"), "checks")
            task = {**task, "checks": checks}
            record("plan", 1, doc_ids=list(selected), checks=checks)
            retrieval_calls += 1
            hits = await self.retriever(lookup, selected)
            added = _add_evidence(passages, hits, selected)
            record("retrieve", 1, source="retriever", query=lookup, chunk_ids=added)
        else:
            record("plan", 1, doc_ids=list(selected), dimensions=list(requested))
            record("retrieve", 1, source="input", chunk_ids=list(passages))

        if not passages and mode != "socratic":
            return finish(self._result(
                mode, selected, requested, [], False, [NO_EVIDENCE[language]],
                None, steps, language, {},
            ), "no_evidence")

        claims = []
        stop = "budget_exhausted"
        for round_number in (1, 2):
            payload = {**task, "evidence": [asdict(passage) for passage in passages.values()]}
            draft = await call(DRAFT_TASKS[mode], payload)
            candidates, discarded = _claims(draft.get("claims"), passages, mode, requested)
            _carry_over(candidates, claims, len(draft["claims"]))
            draft_gaps = _strings(draft.get("missing"), "missing")
            ideas = _ideas(draft) if mode == "socratic" else {}
            record("reason", round_number, candidates=len(candidates), discarded_claims=discarded)

            if not passages:
                ideas.update(research_state=state, ideas_review="not_applicable")
                return finish(self._result(
                    mode, selected, requested, [], False, draft_gaps, None, steps, language, ideas,
                ), "brainstorm_only")
            verification = {**payload, "claims_to_review": candidates, "draft_gaps": draft_gaps}
            if ideas:
                verification["ideas_to_review"] = ideas.copy()
            review_task = REVIEW_TASK
            if claims:
                review_task += (
                    "\nRecheck carried-over claims. Reject redundant or outdated ones silently. "
                    "If the accepted subset fully answers the question, set complete=true, "
                    "missing=[] and revise=false even if other candidates were wrong."
                )
            review = await call(review_task, verification)
            revise = review.get("revise", False)
            if type(revise) is not bool:
                raise ModelError("Review revise must be a boolean.")
            if ideas:
                safe = review.get("ideas_supported") is True
                if not safe:
                    ideas = _safe_ideas(state, language)
                ideas.update(research_state=state, ideas_review="passed" if safe else "withheld")
            accepted, complete = review.get("accepted"), review.get("complete")
            known = {claim["id"] for claim in candidates}
            if (
                not isinstance(accepted, list)
                or any(type(item) is not int or item not in known for item in accepted)
                or type(complete) is not bool
            ):
                raise ModelError("The review must return known claim IDs and a boolean completeness flag.")
            accepted_ids = set(accepted)
            claims = [claim for claim in candidates if claim["id"] in accepted_ids]
            missing = _strings(review.get("missing"), "missing")
            # A reviewer can approve all local facts yet overlook an unanswered
            # part of the question. Only a fresh draft can close that gap.
            if not missing and draft_gaps and mode != "socratic":
                missing = draft_gaps
            complete = complete and bool(claims) and not missing and not revise
            if mode == "compare":
                covered = {
                    (claim["dimension"], claim["doc_id"])
                    for claim in claims if claim["kind"] == "cell"
                }
                complete = complete and len(covered) == len(requested) * len(selected)
            follow_up = self._follow_up(review.get("follow_up"), selected) if not complete else None
            if (self.retriever and selected and draft_gaps and review["complete"] and not revise
                    and review.get("follow_up") is None and mode != "socratic"):
                follow_up = {"query": missing[0][:240], "doc_id": None}
            if complete:
                stop = "complete"
            elif not follow_up and not revise:
                stop = "insufficient_evidence"
            elif not allow_follow_up:
                stop = "reflection_disabled"
            elif round_number == 2:
                stop = "budget_exhausted"
            elif follow_up and not self.retriever:
                stop = "retriever_unavailable"
            else:
                stop = ""
            action = "stop" if stop else ("retrieve" if follow_up else "revise")
            record("reflect", round_number, accepted=len(claims), complete=complete, action=action)
            if stop:
                break
            added = []
            if follow_up:
                target = (follow_up["doc_id"],) if follow_up["doc_id"] else selected
                retrieval_calls += 1
                hits = await self.retriever(follow_up["query"], target)
                added = _add_evidence(passages, hits, target)
                record("retrieve", 2, source="retriever", query=follow_up["query"], chunk_ids=added)
                if not added:
                    stop = "no_new_evidence"
                    break
            task = {**task, "revision": {
                "action": action, "accepted": claims, "missing": missing or draft_gaps,
                "new_chunk_ids": added,
            }}

        return finish(self._result(
            mode, selected, requested, claims, complete, missing, follow_up, steps, language, ideas,
        ), stop)

    @staticmethod
    def _follow_up(value: Any, selected: tuple[str, ...]) -> dict[str, Any] | None:
        if value is None or not selected:
            return None
        if not isinstance(value, dict) or not isinstance(value.get("query"), str):
            raise ModelError("A follow-up must specify a plain-text search query.")
        query, doc_id = value["query"].strip(), value.get("doc_id")
        if not query or (doc_id is not None and doc_id not in selected):
            return None
        return {"query": query, "doc_id": doc_id}

    @staticmethod
    def _result(
        mode: str,
        selected: tuple[str, ...],
        dimensions: tuple[str, ...],
        claims: list[dict[str, Any]],
        complete: bool,
        missing: list[str],
        follow_up: dict[str, Any] | None,
        steps: list[dict[str, Any]],
        language: str,
        ideas: dict[str, Any],
    ) -> dict[str, Any]:
        result = {
            "mode": mode, "claims": claims, "missing": missing,
            "follow_up": follow_up, "steps": steps,
        }
        if mode == "socratic":
            result.update(status="grounded_ideation" if claims else "brainstorm_only", **ideas)
            return result

        if mode == "compare":
            cells: dict[tuple[str, str], dict[str, Any]] = {}
            for claim in claims:
                if claim["kind"] == "cell":
                    cells.setdefault((claim["dimension"], claim["doc_id"]), claim)
            result["matrix"] = []
            for dimension in dimensions:
                row = []
                for doc_id in selected:
                    cell = cells.get((dimension, doc_id))
                    row.append({
                        "doc_id": doc_id,
                        "status": "supported" if cell else "not_found",
                        "claim_id": cell["id"] if cell else None,
                    })
                result["matrix"].append({"dimension": dimension, "cells": row})
            result["conflicts"] = [claim["id"] for claim in claims if claim["kind"] == "conflict"]
            result["differences"] = [claim["id"] for claim in claims if claim["kind"] == "difference"]

        result["status"] = "supported" if complete else "insufficient_evidence"
        if not complete and not missing:
            result["missing"] = [UNRESOLVED[language]]
        if mode == "qa":
            answer = [claim["text"] for claim in claims]
            answer.extend(result["missing"])
            result["answer"] = "\n".join(answer)
        return result
