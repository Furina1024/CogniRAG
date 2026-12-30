from typing import Any, Callable

from cognirag_reasoning import Reasoner, Retriever

FollowUp = Callable[[str, dict[str, Any], int], str | None]


def needs_follow_up(status: str) -> bool:
    """共享的补充检索决策，兼容推理结果与流式反思状态。"""
    return status not in {"supported", "verified"}


class AcademicAgent:
    """有限轮次的检索、推理和可选补充检索编排。"""

    def __init__(self, retriever: Retriever, reasoner: Reasoner | None = None,
                 follow_up: FollowUp | None = None):
        self.retriever = retriever
        self.reasoner = reasoner or Reasoner()
        self.follow_up = follow_up

    def ask(self, question: str, *, top_k: int = 8, max_rounds: int = 2) -> dict[str, Any]:
        if not question.strip() or top_k < 1 or max_rounds < 1:
            raise ValueError("问题不能为空，top_k 和 max_rounds 必须大于 0")
        query = question
        seen_queries = set()
        documents = {}
        steps = []
        for round_number in range(1, max_rounds + 1):
            seen_queries.add(query.strip())
            hits = list(self.retriever.retrieve(query, top_k=top_k))[:top_k]
            for doc in hits:
                if doc.id in documents and documents[doc.id] != doc:
                    raise ValueError("同一文档 ID 对应了不同内容")
                documents[doc.id] = doc
            result = self.reasoner.run(question, list(documents.values())).to_dict()
            steps.append({"round": round_number, "query": query,
                          "document_ids": [d.id for d in hits], "status": result["status"]})
            if not needs_follow_up(result["status"]) or not self.follow_up or round_number == max_rounds:
                break
            next_query = self.follow_up(question, result, round_number)
            if not next_query or not next_query.strip() or next_query.strip() in seen_queries:
                break
            query = next_query
        return {**result, "steps": steps}
