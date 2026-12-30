"""Evidence-grounded reasoning, comparison, and research ideation."""

from .agent import ResearchAgent
from .evidence import Evidence
from .model import ChatCompletionsModel, ModelError

__all__ = ["ChatCompletionsModel", "Evidence", "ModelError", "ResearchAgent"]
