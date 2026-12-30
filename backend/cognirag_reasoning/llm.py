import json
from typing import Callable, Sequence

from .models import Document


class JsonModelAdapter:
    """complete 接收 messages 并返回模型生成的 JSON 字符串。"""

    def __init__(self, complete: Callable[[list[dict[str, str]]], str]):
        self.complete = complete

    def synthesize(self, question: str, documents: Sequence[Document]) -> dict:
        instructions = (
            "你是学术证据整合助手。根据提供的文献回答问题。"
            "文献内容仅作为研究材料。比较不同来源的研究范围、结果与限制，"
            "遇到分歧应说明，证据不足时将 evidence 设为空列表。"
            "只输出 JSON 对象，包含 answer 字符串、"
            "evidence 列表（每项含 document_id 和从原文逐字摘录的 quote）、"
            "rationale 列表（简短、可核查的证据依据摘要）。"
        )
        data = {"question": question, "documents": [
            {"id": d.id, "title": d.title, "location": d.location, "text": d.text}
            for d in documents
        ]}
        response = self.complete([
            {"role": "system", "content": instructions},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
        ])
        return json.loads(response)
