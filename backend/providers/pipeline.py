import re
from collections.abc import AsyncIterator
from cognirag_agent import needs_follow_up

from adapters import (
    ComparisonAdapter,
    ReasoningAdapter,
    RetrievalAdapter,
    SocraticAdapter,
)
from providers.base import Event, ResearchContext, ResearchProvider, ResearchRequest


class Pipeline(ResearchProvider):
    def __init__(
        self,
        retrieval: RetrievalAdapter,
        reasoning: ReasoningAdapter,
        comparison: ComparisonAdapter,
        socratic: SocraticAdapter,
    ):
        self.search = retrieval
        self.qa = reasoning
        self.compare = comparison
        self.socratic = socratic

    async def run(
        self, r: ResearchRequest, ctx: ResearchContext
    ) -> AsyncIterator[Event]:
        tr = r.options.tr

        def stage(name, summary, n=1, state="complete", **more):
            return dict(
                stage_id=f"{name}_{n}",
                stage=name,
                round=n,
                summary=summary,
                state=state,
                **more,
            )

        plan = stage(
            "plan",
            {
                "qa": tr(
                    "Identify the claims and check their supporting evidence.",
                    "梳理需要核实的陈述，并核对支撑证据。",
                ),
                "compare": tr(
                    "Align the requested dimensions across sources.",
                    "按所选维度整理各篇文献的可比信息。",
                ),
                "socratic": tr(
                    "Identify a testable objective and a suitable control.",
                    "明确可检验的研究目标，并选择合适的对照条件。",
                ),
            }[r.mode],
        )
        yield "stage.started", plan
        yield "plan.ready", plan
        yield "stage.completed", plan
        evidence = []
        retry = r.mode == "qa" and r.options.enable_reflection
        for n in range(1, 3 if retry else 2):
            if ctx.documents:
                yield (
                    "stage.started",
                    stage(
                        "retrieve",
                        tr("Locating relevant passages.", "正在查找相关段落。")
                        if n == 1
                        else tr(
                            "Checking methods and limitations.",
                            "正在补查研究方法和局限性。",
                        ),
                        n,
                    ),
                )
                batch = await self.search.retrieve(r, ctx, n)
                yield (
                    "stage.progress",
                    stage(
                        "retrieve",
                        tr(
                            f"Checking {len(batch)} candidate passages.",
                            f"正在核对 {len(batch)} 个候选段落。",
                        ),
                        n,
                        "running",
                    ),
                )
                for c in batch:
                    if getattr(self, "adaptive", False) and any(x["id"] == c["id"] for x in evidence):
                        continue
                    yield "citation.upsert", c
                    evidence.append(c)
                yield (
                    "stage.completed",
                    stage(
                        "retrieve",
                        tr(
                            f"Located {len(batch)} supporting passages.",
                            f"找到 {len(batch)} 个相关证据段落。",
                        ),
                        n,
                        citation_ids=[c["id"] for c in batch],
                    ),
                )
            if n == 1:
                reason = stage(
                    "reason",
                    {
                        "qa": tr(
                            "Map claims to the available evidence.",
                            "逐项匹配陈述与现有证据。",
                        ),
                        "compare": tr(
                            "Check each dimension for comparable evidence.",
                            "逐项检查各维度的证据是否可比。",
                        ),
                        "socratic": tr(
                            "Define controls and measurable outcomes.",
                            "确定对照条件与可量化的结果指标。",
                        ),
                    }[r.mode],
                )
                yield "stage.started", reason
                if r.mode == "qa":
                    result = await self.qa.synthesize(r, ctx, evidence)
                elif r.mode == "compare":
                    result = await self.compare.compare(r, ctx, evidence)
                else:
                    result = await self.socratic.guide(r, ctx, evidence)
                yield "stage.completed", reason
            if not retry:
                break
            yield (
                "stage.started",
                stage(
                    "reflect",
                    tr(
                        "Checking the scope of each claim.",
                        "正在核实各项结论的适用范围。",
                    ),
                    n,
                ),
            )
            if n == 1 and evidence and not getattr(self, "adaptive", False):
                event = stage(
                    "reflect",
                    tr(
                        "The first pass lacks context. Check the study design and failure modes.",
                        "首次检索缺少必要背景，需补充核查研究设计和失效情形。",
                    ),
                    n,
                    "gap",
                )
            else:
                if n == 2:
                    result = await self.qa.synthesize(r, ctx, evidence)
                check = result["reflection"]
                event = stage("reflect", check["summary"], n,
                              "gap" if getattr(self, "adaptive", False) and n == 1
                              and check["status"] != "verified" else check["status"])
            yield "reflection.ready", event
            yield "stage.completed", event
            if getattr(self, "adaptive", False) and not needs_follow_up(result["reflection"]["status"]):
                break
            if not evidence and not getattr(self, "adaptive", False):
                break
        if r.mode == "qa":
            for block in result["blocks"]:
                # Chinese has no reliable inter-word whitespace. Keep deltas bounded and lossless.
                pattern = (
                    r"[\s\S]{1,12}"
                    if r.options.language == "zh-CN"
                    else r"(?:\S+\s*){1,5}|\s+"
                )
                for piece in re.findall(pattern, block["text"]):
                    yield (
                        "answer.delta",
                        dict(block_id=block["id"], type=block["type"], delta=piece),
                    )
                yield "answer.block.completed", block
        elif r.mode == "compare":
            yield "comparison.columns", dict(columns=result["columns"])
            for row in result["rows"]:
                yield "comparison.row.upsert", row
            for conflict in result["conflicts"]:
                yield "conflict.upsert", conflict
        else:
            yield "socratic.idea", dict(idea_summary=result["idea_summary"])
            for question in result["questions"]:
                yield "socratic.question.upsert", question
            for exp in result["experiments"]:
                yield "experiment.upsert", exp
        yield "result.ready", result
