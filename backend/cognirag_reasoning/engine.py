import re
from collections import defaultdict
from typing import Any, Protocol, Sequence

from .models import Citation, Document, ReasoningResult


class Retriever(Protocol):
    def retrieve(self, question: str, *, top_k: int) -> Sequence[Document]: ...


class StructuredModel(Protocol):
    def synthesize(self, question: str, documents: Sequence[Document]) -> dict[str, Any]:
        """返回 answer、evidence（document_id 和 quote）、rationale 列表。"""
        ...


def _tokens(text: str) -> set[str]:
    words = set(re.findall(r"[a-z0-9]+", text.lower()))
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        words.update(run[i:i + 2] for i in range(len(run) - 1))
        if len(run) == 1:
            words.add(run)
    return words


def _score(question: str, text: str) -> int:
    return len(_tokens(question) & _tokens(text))


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。！？!?；;])\s*|\n+|(?<=\.)\s+", text) if s.strip()]


def _conflicts(documents: Sequence[Document]) -> tuple[str, ...]:
    groups: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for doc in documents:
        for fact in doc.facts:
            groups[(fact.key, fact.scope)][fact.value].add(doc.id)
    result = []
    for (key, scope), values in sorted(groups.items()):
        if len(values) > 1:
            details = "；".join(f"{v} [{', '.join(sorted(ids))}]" for v, ids in sorted(values.items()))
            result.append(f"{key}（范围：{scope or '未指定'}）存在不同记录：{details}")
    return tuple(result)


class Reasoner:
    """跨文档证据整合。无模型时使用可解释的抽取式基线。"""

    def __init__(self, model: StructuredModel | None = None):
        self.model = model

    def trace(self, start: str, predicates: Sequence[str], documents: Sequence[Document]) -> ReasoningResult:
        """按给定关系顺序连接实体，支持跨文档多跳。"""
        if not start.strip() or not predicates or any(not p.strip() for p in predicates):
            raise ValueError("起点与关系序列不能为空")
        docs = list(documents)
        if any(not d.id.strip() for d in docs) or len({d.id for d in docs}) != len(docs):
            raise ValueError("文档 ID 必须非空且唯一")
        paths = [(start, ())]
        for predicate in predicates:
            next_paths = []
            for entity, path in paths:
                for doc in docs:
                    for rel in doc.relations:
                        if (rel.subject == entity and rel.predicate == predicate
                                and rel.object.strip() and rel.quote.strip() and rel.quote in doc.text):
                            cite = Citation(doc.id, rel.quote, doc.title, doc.location)
                            next_paths.append((rel.object, path + (cite,)))
            paths = next_paths
            if not paths:
                return ReasoningResult("现有证据无法完成全部关系连接。", (), (), (), "insufficient")
        evidence = tuple(dict.fromkeys(c for _, path in paths for c in path))
        endpoints = sorted({entity for entity, _ in paths})
        summaries = tuple(
            f"关系路径终点 {entity}，依据 " + ", ".join(c.document_id for c in path)
            for entity, path in paths
        )
        answer = "关系路径可达：" + "、".join(endpoints)
        return ReasoningResult(answer, evidence, summaries, (), "supported")

    def run(self, question: str, documents: Sequence[Document]) -> ReasoningResult:
        if not question.strip():
            raise ValueError("question 不能为空")
        docs = list(documents)
        if any(not d.id.strip() for d in docs) or len({d.id for d in docs}) != len(docs):
            raise ValueError("文档 ID 必须非空且唯一")
        if not docs:
            return ReasoningResult("没有可用的检索证据。", (), (), (), "insufficient")
        conflicts = _conflicts(docs)
        by_id = {d.id: d for d in docs}
        if self.model is None:
            ranked = []
            for doc in docs:
                sentences = _sentences(doc.text)
                if sentences:
                    best = max(sentences, key=lambda s: _score(question, s))
                    score = _score(question, best)
                    if score:
                        ranked.append((score, doc, best))
            ranked.sort(key=lambda item: -item[0])
            citations = tuple(Citation(d.id, s, d.title, d.location) for _, d, s in ranked[:5])
            if not citations:
                return ReasoningResult("现有文档中未找到与问题直接匹配的证据。", (), (), conflicts, "insufficient")
            answer = "相关文献记录如下：" + " ".join(f"{c.quote} [{c.document_id}]" for c in citations)
            rationale = ("按问题与原文片段的词项重合度筛选证据。", "保留各文档原文供核查；结论仍需结合研究范围判断。")
            # 仅整合与问题相关且附有可核对原文的规范化断言。
            groups = defaultdict(list)
            for doc in docs:
                for fact in doc.facts:
                    if fact.quote and fact.quote in doc.text and _score(question, fact.key + " " + fact.quote):
                        groups[(fact.key, fact.scope)].append((doc, fact))
            findings = []
            all_citations = list(citations)
            for (key, scope), entries in sorted(groups.items()):
                if len({doc.id for doc, _ in entries}) < 2:
                    continue
                values = sorted({fact.value for _, fact in entries})
                refs = ", ".join(sorted({doc.id for doc, _ in entries}))
                label = f"{key}（{scope or '范围未指定'}）"
                findings.append(f"{label}的跨文档记录：{' / '.join(values)} [{refs}]")
                for doc, fact in entries:
                    cite = Citation(doc.id, fact.quote, doc.title, doc.location)
                    if cite not in all_citations:
                        all_citations.append(cite)
            if findings:
                answer = "；".join(findings) + "。\n" + answer
                citations = tuple(all_citations)
                rationale += ("按相同断言键和研究范围比较多个文档的记录，保留不同值供核查。",)
        else:
            payload = self.model.synthesize(question, docs)
            if not isinstance(payload, dict):
                raise ValueError("模型必须返回字典")
            raw_evidence = payload.get("evidence", [])
            if not isinstance(raw_evidence, list):
                raise ValueError("evidence 必须为列表")
            checked = []
            for item in raw_evidence:
                if not isinstance(item, dict):
                    raise ValueError("证据格式错误")
                doc = by_id.get(item.get("document_id"))
                quote = item.get("quote")
                if doc is None or not isinstance(quote, str) or not quote.strip() or quote not in doc.text:
                    raise ValueError("模型引用必须对应已提供文档中的原文")
                citation = Citation(doc.id, quote, doc.title, doc.location)
                if citation not in checked:
                    checked.append(citation)
            citations = tuple(checked)
            if not citations:
                return ReasoningResult("证据不足，无法可靠回答。", (), (), conflicts, "insufficient")
            answer = payload.get("answer")
            rationale_list = payload.get("rationale", [])
            if not isinstance(answer, str) or not answer.strip() or not isinstance(rationale_list, list) or not all(isinstance(s, str) for s in rationale_list):
                raise ValueError("模型回答格式错误")
            rationale = tuple(rationale_list)
        status = "conflict" if conflicts else "supported"
        return ReasoningResult(answer, citations, rationale, conflicts, status)


class AgentAdapter:
    """供 agent 调用的同步工具入口，结果可直接序列化为 JSON。"""

    def __init__(self, retriever: Retriever, reasoner: Reasoner | None = None):
        self.retriever = retriever
        self.reasoner = reasoner or Reasoner()

    def ask(self, question: str, *, top_k: int = 8) -> dict[str, Any]:
        if top_k < 1:
            raise ValueError("top_k 必须大于 0")
        if not question.strip():
            raise ValueError("question 不能为空")
        docs = self.retriever.retrieve(question, top_k=top_k)
        return self.reasoner.run(question, docs).to_dict()
