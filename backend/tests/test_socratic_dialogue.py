import unittest

from providers.base import ResearchContext, ResearchRequest
from providers.real.integrated import IntegratedAdapters
from providers.real.model_agent import ModelAgentProvider
from providers.real.socratic import turn_state


class IdeaModel:
    async def complete(self, instructions, payload):
        return {
            "claims": [], "missing": [], "hypothesis": "Test the proposed approach.",
            "questions": [{"question": "What is your research goal?", "purpose": "Define the goal."}],
            "checklist": ["Compare on a fixed dataset"],
        }


def request(query, parent=None, question=None):
    return ResearchRequest(mode="socratic", query=query, document_ids=[], parent_run_id=parent,
                           options={"language": "zh-CN", "response_to_question_id": question})


def parent_run(result):
    return {"id": "parent", "mode": "socratic", "status": "completed",
            "document_versions": {}, "query": "研究想法", "result": result}


class SocraticTests(unittest.IsolatedAsyncioTestCase):
    async def test_offline_answers_advance_and_reset(self):
        ctx = ResearchContext("s", "first", [], [])
        first = await IntegratedAdapters().guide(request("减少幻觉"), ctx, [])
        self.assertEqual(first["questions"][0]["field"], "goal")
        ctx.history = [parent_run(first)]
        qid = first["questions"][0]["id"]
        second = await IntegratedAdapters().guide(request("减少无依据回答", "parent", qid), ctx, [])
        self.assertEqual(second["agent_research_state"]["confirmed"]["goal"], "减少无依据回答")
        self.assertEqual(second["questions"][0]["field"], "metric")
        ctx.history = [parent_run(second)]
        third = await IntegratedAdapters().guide(
            request("证据支持率", "parent", second["questions"][0]["id"]), ctx, [])
        self.assertEqual(third["agent_research_state"]["confirmed"]["metric"], "证据支持率")
        self.assertEqual(third["questions"][0]["field"], "baseline")
        reset = turn_state(request("目标：提高检索速度", "parent"), ResearchContext(
            "s", "next", [], [parent_run(third)]))
        self.assertEqual(reset["confirmed"], {"goal": "提高检索速度"})

    async def test_unknown_question_does_not_confirm(self):
        ctx = ResearchContext("s", "r", [], [])
        self.assertEqual(turn_state(request("随便回答", question="unknown"), ctx)["confirmed"], {})

    async def test_model_mode_keeps_confirmed_answers_without_papers(self):
        ctx = ResearchContext("s", "first", [], [])
        async def run(req, context):
            events = [e async for e in ModelAgentProvider(IdeaModel()).run(req, context)]
            return events[-1][1]
        first = await run(request("减少幻觉"), ctx)
        ctx.history = [parent_run(first)]
        ctx.run_id = "second"
        second = await run(request("减少幻觉", "parent", first["questions"][0]["id"]), ctx)
        self.assertEqual(second["agent_research_state"]["confirmed"]["goal"], "减少幻觉")
        self.assertEqual(second["questions"][0]["field"], "metric")
