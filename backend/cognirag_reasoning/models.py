from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass(frozen=True)
class Fact:
    """可选的规范化断言。相同 key 和 scope 下不同 value 表示待核实的分歧。"""
    key: str
    value: str
    scope: str = ""
    quote: str = ""


@dataclass(frozen=True)
class Relation:
    """带原文出处的规范化关系，供显式多跳查询使用。"""
    subject: str
    predicate: str
    object: str
    quote: str


@dataclass(frozen=True)
class Document:
    id: str
    text: str
    title: str = ""
    location: str = ""
    facts: tuple[Fact, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
    relations: tuple[Relation, ...] = ()


@dataclass(frozen=True)
class Citation:
    document_id: str
    quote: str
    title: str = ""
    location: str = ""


@dataclass(frozen=True)
class ReasoningResult:
    answer: str
    evidence: tuple[Citation, ...]
    rationale: tuple[str, ...]
    conflicts: tuple[str, ...]
    status: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
