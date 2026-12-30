"""Shared, user-confirmed research state for the Socratic workspace."""
from cognirag_research_agent.dialogue import LABELS, QUESTIONS, prepare_state

FIELDS = {
    "goal": ("研究目标", "Research goal"),
    "metric": ("评价指标", "Metric"),
    "baseline": ("对照方法", "Baseline"),
    "controls": ("控制变量", "Controls"),
    "falsification": ("证伪条件", "Falsification"),
}
EXAMPLES = {
    "metric": (["准确率", "证据支持率", "响应延迟"], ["Accuracy", "Evidence support", "Latency"]),
    "baseline": (["单次检索", "关键词检索", "现有方法"], ["Single retrieval", "Keyword search", "Current method"]),
    "controls": (["相同数据集和模型", "相同计算预算"], ["Same dataset and model", "Same compute budget"]),
}


def answered_question(request, context):
    parent = next((r for r in context.history if r.get("id") == request.parent_run_id
                   and r.get("mode") == "socratic" and r.get("status") == "completed"), {})
    result = parent.get("result") or {}
    question = next((q for q in result.get("questions", [])
                     if q["id"] == request.options.response_to_question_id), None)
    return result, question


def turn_state(request, context):
    """Only an explicit answer to a known field or a labeled entry confirms it."""
    result, question = answered_question(request, context)
    previous = result.get("agent_research_state") or {}
    state = prepare_state(previous, request.query, request.options.language)
    field = question.get("field") if question else None
    if field in QUESTIONS:
        value = request.query.strip()
        label, separator, _ = value.replace("：", ":", 1).partition(":")
        if separator and LABELS.get(label.strip().lower()) == field:
            value = state["confirmed"].get(field, value)
        confirmed = dict(state["confirmed"])
        if field == "goal" and confirmed.get("goal") != value:
            confirmed = {}
        if value == "-":
            confirmed.pop(field, None)
        else:
            confirmed[field] = value
        state = prepare_state({"confirmed": confirmed}, "", request.options.language)
    return state


def question_card(state, language, run_id, question=None, purpose=None):
    zh = language == "zh-CN"
    field = state["pending"][0] if state["pending"] else ""
    if field:
        prompt = question or state["next_question"]
        goal = state["confirmed"].get("goal")
        if goal and field != "goal" and not question:
            prompt = (f"围绕“{goal}”，{prompt}" if zh else f"For “{goal}”, {prompt}")
        why = purpose or ("确认后将用于下一轮研究设计。" if zh else "Your answer will guide the next research design.")
        examples = EXAMPLES.get(field, ([], []))[0 if zh else 1]
    else:
        prompt = question or ("哪些情况可能推翻当前设计？" if zh else "What could invalidate this design?")
        why = purpose or ("检查研究设计的边界。" if zh else "Check the design's limits.")
        examples = []
    return dict(id=f"{run_id}_question", category="Research", field=field, question=prompt,
                purpose=why, options=[dict(id=f"o{i}", text=v) for i, v in enumerate(examples)],
                citation_ids=[])
