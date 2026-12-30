"""Optional model-backed research agent and CogniRAG event adapter."""
import asyncio
import re

from cognirag_research_agent import ChatCompletionsModel, Evidence, ResearchAgent
from providers.real.hybrid_search import rank
from providers.real.integrated import expanded, passages
from providers.real.socratic import answered_question, question_card, turn_state


def _history(request, context):
    """Only reuse the parent chain for the same source versions."""
    versions = {d["id"]: d["version"] for d in context.documents}
    by_id = {r["id"]: r for r in context.history}
    chain, seen = [], set()
    parent = request.parent_run_id
    while parent and parent not in seen and len(chain) < 4:
        seen.add(parent)
        run = by_id.get(parent)
        if (not run or run.get("status") != "completed"
                or run.get("document_versions") != versions
                or run.get("mode") != request.mode):
            break
        result = run.get("result") or {}
        answer = "\n".join(b["text"] for b in result.get("blocks", []))
        if request.mode == "socratic":
            answer = result.get("idea_summary", "")
        if answer:
            chain.append(dict(question=run["query"], answer=answer))
        parent = run.get("parent_run_id")
    return list(reversed(chain))


class ModelAgentProvider:
    """Enabled explicitly with COGNIRAG_AGENT_MODE=llm."""

    def __init__(self, model=None):
        self.model = model if model is not None else ChatCompletionsModel.from_env()

    async def run(self, request, context):
        tr = request.options.tr
        citations = {}
        queue = asyncio.Queue()
        history = _history(request, context)
        state = turn_state(request, context) if request.mode == "socratic" else None
        query = request.query
        if request.mode == "socratic" and request.options.response_to_question_id:
            _, question = answered_question(request, context)
            if question and not question.get("field"):
                query = tr(f"Answer to follow-up: {question['question']}\n{query}",
                           f"追问「{question['question']}」的回答\n{query}")

        async def retrieve(query, doc_ids):
            allowed = set(doc_ids)
            candidates = [c for d in context.documents if d["id"] in allowed for c in passages(d)]
            ranked = await asyncio.to_thread(
                rank, candidates, expanded(query), None,
                request.options.retrieval_strategy, 3,
            )
            result = []
            for c, hit in ranked:
                citations[c["id"]] = c
                result.append(Evidence(c["document_id"], c["id"], c["quote"],
                                       c["page"], title=c["document_title"]))
            return result

        def step(event):
            queue.put_nowait(event)

        async def execute():
            try:
                agent = ResearchAgent(self.model, retrieve)
                return await agent.run(
                    query, mode=request.mode, doc_ids=request.document_ids,
                    dimensions=request.options.dimensions if request.mode == "compare" else None,
                    language="zh-CN" if request.options.language == "zh-CN" else "en",
                    history=history, research_state=state, on_step=step,
                    allow_follow_up=request.options.enable_reflection,
                )
            finally:
                queue.put_nowait(None)

        task = asyncio.create_task(execute())
        labels = {
            "plan": tr("Planning the research task.", "正在规划研究任务。"),
            "retrieve": tr("Locating source passages.", "正在定位文献原文。"),
            "reason": tr("Drafting evidence-backed claims.", "正在整理有原文依据的陈述。"),
            "reflect": tr("Checking claims and evidence coverage.", "正在核查陈述与证据覆盖情况。"),
        }
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                name, number = event["stage"], event["round"]
                payload = dict(stage_id=f"{name}_{number}", stage=name, round=number,
                               state="complete", summary=labels.get(name, name))
                yield "stage.started", payload
                yield "stage.completed", payload
            result = await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        used = {s["chunk_id"] for claim in result["claims"] for s in claim["citations"]}
        for cid in sorted(used):
            yield "citation.upsert", citations[cid]

        def refs(claim):
            return list(dict.fromkeys(s["chunk_id"] for s in claim["citations"]))

        claims = result["claims"]
        if request.mode == "qa":
            blocks = [dict(id=f"block_{c['id']}", type="paragraph", text=c["text"],
                           citation_ids=refs(c)) for c in claims]
            if not blocks:
                blocks = [dict(id="block_0", type="paragraph", text=tr(
                    "The available evidence is insufficient.", "当前证据不足以支持完整回答。"),
                    citation_ids=[])]
            output = dict(mode="qa", blocks=blocks, reflection=dict(
                status="verified" if result["status"] == "supported" else "partially_supported",
                summary=tr("Claims were checked against source passages.", "已核查陈述与原文依据。"),
                limitations=result["missing"], citation_ids=sorted(used)),
                suggested_followups=[])
            for block in blocks:
                pattern = r"[\s\S]{1,12}" if request.options.language == "zh-CN" else r"(?:\S+\s*){1,5}|\s+"
                for piece in re.findall(pattern, block["text"]):
                    yield "answer.delta", dict(block_id=block["id"], type=block["type"], delta=piece)
                yield "answer.block.completed", block
        elif request.mode == "compare":
            columns = [dict(document_id=d["id"], title=d["title"]) for d in context.documents]
            rows = []
            for i, label in enumerate(request.options.dimensions):
                cells = {}
                for d in context.documents:
                    cell = next((c for c in claims if c.get("kind") == "cell"
                                 and c.get("dimension") == label and c.get("doc_id") == d["id"]), None)
                    cells[d["id"]] = dict(
                        text=cell["text"] if cell else tr("Evidence unavailable", "未找到已核实的证据"),
                        status="supported" if cell else "not_reported",
                        citation_ids=refs(cell) if cell else [], conflict_ids=[],
                    )
                rows.append(dict(id=f"row_{i}", label=label, cells=cells))
            conflicts = []
            for c in claims:
                if c.get("kind") not in ("conflict", "difference"):
                    continue
                sources = {}
                for s in c["citations"]:
                    sources.setdefault(s["doc_id"], []).append(s["chunk_id"])
                conflicts.append(dict(id=f"conflict_{c['id']}", title=c["text"], type=c["kind"],
                    claims=[dict(document_id=d, text=c["text"], citation_ids=ids)
                            for d, ids in sources.items()],
                    comparability=tr("Review scope", "需核查研究范围"),
                    explanation=c["text"], suggested_validation=tr("Check sources", "核对原文")))
            output = dict(mode="compare", columns=columns, rows=rows, conflicts=conflicts,
                          summary=tr("Comparison uses reviewed claims.", "对比基于已复核的陈述。"))
            yield "comparison.columns", dict(columns=columns)
            for row in rows:
                yield "comparison.row.upsert", row
            for conflict in conflicts:
                yield "conflict.upsert", conflict
        else:
            hypothesis = result["hypothesis"]
            proposed = result["questions"]
            questions = []
            for i, q in enumerate(proposed[:request.options.max_questions]):
                if i == 0:
                    pending = result["research_state"]["pending"]
                    aligned = bool(pending and q.get("field") == pending[0])
                    card = question_card(result["research_state"], request.options.language,
                                         context.run_id, q["question"] if aligned or not pending else None,
                                         q["purpose"] if aligned or not pending else None)
                else:
                    card = dict(id=f"{context.run_id}_question_{i}", category=tr("Research", "研究"),
                                field="", question=q["question"], purpose=q["purpose"],
                                options=[], citation_ids=[])
                questions.append(card)
            experiments = [dict(id=f"{context.run_id}_e{i}", title=item, description=item,
                                metrics=[], priority=i + 1, completed=False, citation_ids=[])
                           for i, item in enumerate(result["checklist"])]
            output = dict(mode="socratic", topic=request.query, target="hypothesis", stage="hypothesis",
                          idea_summary=hypothesis, questions=questions, experiments=experiments,
                          hypotheses=[dict(id="h1", text=hypothesis, status="proposed")],
                          agent_research_state=result["research_state"],
                          literature_claims=[dict(text=c["text"], citation_ids=refs(c)) for c in claims],
                          ideas_review=result["ideas_review"], suggested_followups=[])
            yield "socratic.idea", dict(idea_summary=hypothesis)
            for q in questions:
                yield "socratic.question.upsert", q
            for experiment in experiments:
                yield "experiment.upsert", experiment
        output["agent_usage"] = result["usage"]
        output["agent_stop_reason"] = result["stop_reason"]
        yield "result.ready", output
