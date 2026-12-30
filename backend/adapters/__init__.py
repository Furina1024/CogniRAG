"""Implement these async boundaries without importing FastAPI or SQLite."""

from typing import Protocol

from providers.base import ResearchContext, ResearchRequest


class RetrievalAdapter(Protocol):
    async def retrieve(
        self, request: ResearchRequest, context: ResearchContext, round_no: int
    ) -> list[dict]: ...


class ReasoningAdapter(Protocol):
    async def synthesize(
        self, request: ResearchRequest, context: ResearchContext, evidence: list[dict]
    ) -> dict: ...


class ComparisonAdapter(Protocol):
    async def compare(
        self, request: ResearchRequest, context: ResearchContext, evidence: list[dict]
    ) -> dict: ...


class SocraticAdapter(Protocol):
    async def guide(
        self, request: ResearchRequest, context: ResearchContext, evidence: list[dict]
    ) -> dict: ...
