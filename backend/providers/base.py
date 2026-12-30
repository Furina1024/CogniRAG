from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

Mode = Literal["qa", "compare", "socratic"]


class Options(BaseModel):
    language: Literal["en", "zh-CN", "en-US"] = "en"

    retrieval_strategy: Literal["auto", "dense", "hybrid", "graph"] = "auto"
    dimensions: list[str] = Field(
        default_factory=lambda: [
            "Method",
            "Dataset",
            "Metrics",
            "Findings",
            "Limitations",
        ],
        max_length=16,
    )
    enable_reflection: bool = True
    detect_conflicts: bool = True
    max_questions: int = Field(default=3, ge=1, le=3)
    focus: str = "hypothesis"
    response_to_question_id: str | None = None

    def tr(self, en: str, zh: str) -> str:
        """Choose display text without changing protocol fields or source data."""
        return zh if self.language == "zh-CN" else en


class ResearchRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=6000)
    document_ids: list[str] = Field(max_length=50)
    mode: Mode
    parent_run_id: str | None = None
    options: Options = Field(default_factory=Options)


class Box(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def bounds(self):
        if self.x + self.width > 1.000001 or self.y + self.height > 1.000001:
            raise ValueError("Box outside page")
        return self


class Citation(BaseModel):
    id: str
    document_id: str
    document_version: int
    document_title: str
    chunk_id: str
    page: int = Field(ge=1)
    page_label: str = ""
    section: str = ""
    quote: str = Field(min_length=1)
    bboxes: list[Box] = []
    extensions: dict = {}
    model_config = ConfigDict(extra="allow")


@dataclass
class ResearchContext:
    session_id: str
    run_id: str
    documents: list[dict]
    history: list[dict]


Event = tuple[str, dict]


class ResearchProvider(Protocol):
    def run(
        self, request: ResearchRequest, context: ResearchContext
    ) -> AsyncIterator[Event]: ...
