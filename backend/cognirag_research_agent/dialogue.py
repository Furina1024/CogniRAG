"""Small, user-controlled research plan independent of the chat history window."""

from typing import Any, Mapping


# The order also determines which missing decision to ask about next.
QUESTIONS = {
    "goal": ("你想解决什么研究问题？", "What research goal will you pursue?"),
    "metric": ("用什么指标衡量效果？", "Which metric will measure success?"),
    "baseline": ("选择哪种方法作为对照？", "Which baseline will you compare against?"),
    "controls": ("为了公平比较，哪些条件应保持固定？", "Which conditions will you keep fixed?"),
    "falsification": ("什么结果会推翻你的假设？", "What result would refute your hypothesis?"),
}
LABELS = {
    "目标": "goal", "研究目标": "goal",
    "指标": "metric", "评价指标": "metric",
    "对照": "baseline", "对照组": "baseline",
    "控制变量": "controls", "证伪条件": "falsification",
    **{key: key for key in QUESTIONS},
}


def prepare_state(
    research_state: Mapping[str, Any] | None, question: str, language: str,
) -> dict[str, Any]:
    """Apply explicit label/value pairs from the current user turn to saved choices.

    Use a new line or semicolon between fields. A dash withdraws a choice.
    Derived fields from a previous turn are always recomputed.
    """
    if research_state is None:
        research_state = {}
    if not isinstance(research_state, Mapping):
        raise ValueError("research_state must be an object.")
    saved = research_state.get("confirmed", {})
    if not isinstance(saved, Mapping) or any(
        k not in QUESTIONS or not isinstance(v, str) or not v.strip() for k, v in saved.items()
    ):
        raise ValueError("research_state.confirmed requires known fields and nonempty text.")
    confirmed = {key: value.strip() for key, value in saved.items()}
    updates = {}
    for line in question.replace("；", "\n").replace(";", "\n").splitlines():
        label, _, value = line.replace("：", ":", 1).partition(":")
        key = LABELS.get(label.strip().lower())
        value = value.strip()
        if not key or not value or "?" in value or "？" in value:
            continue
        if value.lower() in {"待定", "未定", "不知道", "不确定", "tbd", "unknown", "unsure"}:
            continue
        updates[key] = value

    # A new project starts with only the choices supplied in this same turn.
    if "goal" in updates and "goal" in confirmed and updates["goal"] != confirmed["goal"]:
        confirmed.clear()
    for key, value in updates.items():
        if value == "-":
            confirmed.pop(key, None)
        else:
            confirmed[key] = value
    pending = [key for key in QUESTIONS if key not in confirmed]
    next_question = QUESTIONS[pending[0]][0 if language == "zh-CN" else 1] if pending else ""
    return {"confirmed": confirmed, "pending": pending, "next_question": next_question}
