import asyncio
import hashlib
import re

from cognirag_reasoning import Document, Reasoner
from academic_rag.text_utils import term_tokens
from .hybrid_search import rank
from .socratic import answered_question, turn_state, question_card


def passages(doc):
    """Convert selected PDF pages to literal, page-bound citations."""
    if doc.get("sample") and doc.get("evidence"):
        return doc["evidence"]
    result = []
    for page, text in enumerate(doc["pages"], 1):
        start = 0
        while start < len(text):
            end = min(start + 700, len(text))
            quote = text[start:end].strip()
            if quote:
                key = hashlib.sha256(
                    f"{doc['id']}:{doc['version']}:{page}:{start}:{quote}".encode()
                ).hexdigest()[:20]
                result.append(dict(
                    id="cite_" + key, document_id=doc["id"],
                    document_version=doc["version"], document_title=doc["title"],
                    chunk_id="chunk_" + key, page=page, page_label=str(page),
                    section="", quote=quote, bboxes=[], extensions={},
                ))
            if end == len(text):
                break
            start = end - 100
    return result


TERMS = {
    "方法": "method approach", "数据集": "dataset", "指标": "metrics measure",
    "结果": "findings results", "局限": "limitations", "比较": "compare",
    "检索": "retrieval", "假设": "assumption", "实验": "experiment",
}

DIMENSIONS = {
    "method": (("方法", "method", "approach"), "method approach"),
    "dataset": (("数据集", "dataset", "data set"), "dataset"),
    "metrics": (("指标", "metric", "measure"), "metrics measure"),
    "findings": (("发现", "结果", "结论", "finding", "result"), "findings results"),
    "limitations": (("局限", "限制", "limitation", "weakness"), "limitations"),
    "question": (("研究问题", "research question"), "question"),
    "assumption": (("假设", "assumption"), "assumption"),
    "future": (("未来工作", "未来研究", "future work", "future"), "future"),
    "latency": (("延迟", "时延", "耗时", "latency", "response time"), "latency"),
}


def dimension_query(label):
    normalized = label.strip().casefold()
    for key, (aliases, terms) in DIMENSIONS.items():
        if any(alias in normalized for alias in aliases):
            return key, terms
    return None, label.strip()


def dimension_hits(label, candidates, strategy="auto"):
    """Select evidence independently for each dimension and document."""
    key, terms = dimension_query(label)
    selected = {}
    if key:
        for c in candidates:
            if c["chunk_id"] == f'{c["document_id"]}_{key}':
                selected[c["document_id"]] = c
    if not candidates or not terms:
        return selected
    query_terms = {t for t in term_tokens(terms) if len(t) > 1 or t.isascii()}
    if len(terms.strip()) == 1:
        query_terms.add(terms.strip().lower())
    for c, hit in rank(candidates, terms, strategy=strategy, per_document=3):
        # A dimension needs an observable match before a passage is offered
        # as evidence. Dense-only matches can still be reviewed in QA.
        if not query_terms.intersection(term_tokens(c["quote"])):
            continue
        selected.setdefault(c["document_id"], c)
    return selected


EXPLICIT_LABELS = {
    "method": ("method", "methods", "approach", "方法", "研究方法"),
    "dataset": ("dataset", "datasets", "数据集"),
    "metrics": ("metrics", "evaluation metrics", "评价指标", "评估指标"),
    "findings": ("findings", "results", "研究发现", "研究结果"),
    "limitations": ("limitations", "局限性", "局限"),
    "question": ("research question", "研究问题"),
    "assumption": ("assumption", "assumptions", "基本假设", "假设"),
    "future": ("future work", "未来工作"),
    "latency": ("latency", "response time", "响应延迟"),
}


def evidence_status(label, citation, documents):
    """Confirm explicit dimension labels; leave ambiguous matches for review."""
    key, _ = dimension_query(label)
    if not key:
        return "uncertain"
    doc = documents.get(citation["document_id"])
    if not doc:
        return "uncertain"
    quote = citation["quote"]
    page = citation["page"]
    pages = doc.get("pages", [])
    if not 1 <= page <= len(pages):
        return "uncertain"
    normalize = lambda s: " ".join(s.split())
    if not normalize(quote) or normalize(quote) not in normalize(pages[page - 1]):
        return "uncertain"
    # Teaching corpus passages are explicitly annotated by dimension at extraction.
    if doc.get("sample") and citation["chunk_id"] == f'{doc["id"]}_{key}':
        return "supported"
    # For uploaded papers, require an explicit dimension heading in the quotation.
    aliases = "|".join(re.escape(s) for s in EXPLICIT_LABELS.get(key, ()))
    if aliases and re.search(r"(?:^|\n|[。.!?]\s+)\s*(?:" + aliases +
                             r")\s*[:：]\s*\S", quote, flags=re.IGNORECASE):
        return "supported"
    return "uncertain"


def expanded(query):
    return query + " " + " ".join(en for zh, en in TERMS.items() if zh in query)


class IntegratedAdapters:
    async def retrieve(self, request, context, round_no):
        return await asyncio.to_thread(self._retrieve, request, context, round_no)

    def _retrieve(self, request, context, round_no):
        candidates = [c for doc in context.documents for c in passages(doc)]
        if not candidates:
            return []
        if request.mode == "compare":
            chosen = {}
            for label in request.options.dimensions:
                for c in dimension_hits(label, candidates, request.options.retrieval_strategy).values():
                    chosen[c["id"]] = c
            return list(chosen.values())
        query = expanded(request.query)
        if request.mode == "socratic" or round_no > 1:
            query += " method limitations assumptions evaluation"
        # Rank within each selected document to retain coverage for comparison.
        ranked = rank(candidates, query, strategy=request.options.retrieval_strategy, per_document=3)
        per_doc = {}
        for c, hit in ranked:
            if (not hit.lexical_score and not hit.dense_score):
                continue
            bucket = per_doc.setdefault(c["document_id"], [])
            if len(bucket) < (4 if request.mode == "compare" else 3):
                bucket.append(c)
        return [c for bucket in per_doc.values() for c in bucket]

    async def synthesize(self, request, context, evidence):
        return await asyncio.to_thread(self._synthesize, request, evidence)

    def _synthesize(self, r, evidence):
        tr = r.options.tr
        unique = list({c["id"]: c for c in evidence}.values())
        docs = [Document(c["id"], c["quote"], c["document_title"]) for c in unique]
        result = Reasoner().run(expanded(r.query), docs)
        lookup = {c["id"]: c for c in unique}
        blocks = []
        for i, cite in enumerate(result.evidence):
            c = lookup[cite.document_id]
            blocks.append(dict(id=f"block_{i}", type="paragraph",
                               text=f'{c["document_title"]} — {cite.quote}',
                               citation_ids=[c["id"]]))
        if not blocks:
            blocks.append(dict(id="block_0", type="paragraph",
                               text=tr("No matching evidence found.", "未找到匹配的证据。"),
                               citation_ids=[]))
        return dict(mode="qa", blocks=blocks, reflection=dict(
            status="partially_supported",
            summary=tr("Passages are matched by terms. Check their relevance and scope before drawing conclusions.",
                       "已按词项匹配原文。形成结论前需核查相关性和研究范围。"),
            limitations=[], citation_ids=[c["id"] for c in unique],
        ), suggested_followups=[tr("What are the limitations?", "这些研究有哪些局限？")])

    async def compare(self, r, ctx, evidence):
        tr = r.options.tr
        columns = [dict(document_id=d["id"], title=d["title"]) for d in ctx.documents]
        documents = {d["id"]: d for d in ctx.documents}
        rows = []
        for i, label in enumerate(r.options.dimensions):
            hits = dimension_hits(label, evidence, r.options.retrieval_strategy)
            cells = {}
            for d in ctx.documents:
                hit = hits.get(d["id"])
                cells[d["id"]] = dict(
                    text=hit["quote"] if hit else tr("Not reported", "未检索到相关证据"),
                    status=evidence_status(label, hit, documents) if hit else "not_reported",
                    citation_ids=[hit["id"]] if hit else [], conflict_ids=[],
                )
            rows.append(dict(id=f"row_{i}", label=label, cells=cells))
        return dict(mode="compare", columns=columns, rows=rows, conflicts=[],
                    summary=tr("Matched passages require review for comparability.",
                               "请核查匹配段落的可比性。"))

    async def guide(self, r, ctx, evidence):
        tr = r.options.tr
        state = turn_state(r, ctx)
        confirmed = state["confirmed"]
        goal = confirmed.get("goal") or r.query
        metric = confirmed.get("metric")
        baseline = confirmed.get("baseline")
        hypothesis = tr(
            f"Test whether the proposed approach improves {goal}"
            + (f" using {metric}" if metric else "") + (f" against {baseline}." if baseline else "."),
            f"检验所提方法能否改善“{goal}”"
            + (f"（指标为{metric}）" if metric else "") + (f"，并与{baseline}比较。" if baseline else "。"),
        )
        _, answered = answered_question(r, ctx)
        stress = r.query if answered and not answered.get("field") and not state["pending"] else ""
        next_prompt = tr(f"How would you test “{stress}”?", f"如何设计实验检验“{stress}”？") if stress else None
        qs = [question_card(state, r.options.language, ctx.run_id, next_prompt)]
        query_terms = {t for t in term_tokens(expanded(r.query)) if len(t) > 1 or t.isascii()}
        sources = [dict(text=c["quote"], citation_ids=[c["id"]])
                   for c in evidence if query_terms.intersection(term_tokens(c["quote"]))][:3]
        return dict(mode="socratic", topic=r.query, target="claim support", stage="hypothesis",
                    idea_summary=tr("Develop a measurable study for: ", "围绕以下问题设计可测量的研究：") + r.query,
                    questions=qs, hypotheses=[dict(id="h1", status="proposed",
                    text=hypothesis)], agent_research_state=state,
                    literature_claims=sources, ideas_review="unreviewed",
                    experiments=[dict(id=ctx.run_id + "_e0",
                    title=tr("Design a paired evaluation", "设计配对评估"),
                    description=(tr(f"Include the proposed stress case: {stress}.",
                                    f"纳入提出的压力测试情形：{stress}。") if stress else
                                 tr("Confirm the research conditions, then compare methods on the same cases.",
                                    "确认研究条件后，在相同案例上比较方法。")),
                    metrics=[metric] if metric else [], priority=1,
                    completed=False, citation_ids=[])],
                    suggested_followups=[])
