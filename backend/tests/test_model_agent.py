import unittest

from providers.base import ResearchContext, ResearchRequest, Citation
from providers.real.model_agent import ModelAgentProvider, _history


class ScriptedModel:
    def __init__(self, bad_quote=False):
        self.calls = []
        self.bad_quote = bad_quote

    async def complete(self, instructions, payload):
        self.calls.append(payload)
        if "Plan the first search" in instructions:
            return {"query": "retrieval method", "checks": ["method"]}
        if "Review each numbered claim" in instructions:
            return {"accepted": [c["id"] for c in payload["claims_to_review"]],
                    "complete": True, "revise": False, "ideas_supported": True,
                    "missing": [], "follow_up": None}
        claims = []
        for e in payload["evidence"]:
            source = {"chunk_id": e["chunk_id"],
                      "quote": "invented quote" if self.bad_quote else e["text"]}
            claim = {"text": e["text"], "sources": [source]}
            if payload["mode"] == "compare":
                claim.update(kind="cell", dimension=payload["dimensions"][0], doc_id=e["doc_id"])
            claims.append(claim)
        result = {"claims": claims, "missing": []}
        if payload["mode"] == "socratic":
            result.update(hypothesis="Test retrieval coverage.",
                          questions=[{"question": "Which metric?", "purpose": "Define success"}],
                          checklist=["Run a paired test"])
        return result


def context():
    return ResearchContext("session", "run", [
        {"id": "a", "version": 1, "title": "Paper A", "pages": ["The retrieval method is sparse."]},
        {"id": "b", "version": 2, "title": "Paper B", "pages": ["The retrieval method is dense."]},
    ], [])


class ModelAgentTests(unittest.IsolatedAsyncioTestCase):
    async def collect(self, mode, model, ids=("a", "b")):
        req = ResearchRequest(mode=mode, query="Compare retrieval methods",
                              document_ids=list(ids), options={"dimensions": ["Method"]})
        return [event async for event in ModelAgentProvider(model).run(req, context())]

    async def test_qa_compare_and_socratic(self):
        for mode in ("qa", "compare", "socratic"):
            events = await self.collect(mode, ScriptedModel())
            result = events[-1][1]
            self.assertEqual(result["mode"], mode)
            self.assertEqual(result["agent_stop_reason"], "complete")
            citations = [Citation.model_validate(p) for name, p in events if name == "citation.upsert"]
            self.assertEqual({c.document_id for c in citations}, {"a", "b"})
            if mode == "compare":
                self.assertTrue(all(c["status"] == "supported" for c in result["rows"][0]["cells"].values()))
            if mode == "socratic":
                self.assertTrue(result["questions"])
                self.assertEqual(result["ideas_review"], "passed")
                self.assertTrue(result["literature_claims"])
                ids = {c.id for c in citations}
                self.assertTrue(all(set(c["citation_ids"]) <= ids for c in result["literature_claims"]))

    async def test_invalid_quote_is_not_published(self):
        events = await self.collect("qa", ScriptedModel(bad_quote=True))
        self.assertFalse(any(name == "citation.upsert" for name, _ in events))
        self.assertEqual(events[-1][1]["reflection"]["status"], "partially_supported")

    async def test_brainstorm_without_documents(self):
        model = ScriptedModel()
        events = await self.collect("socratic", model, ())
        self.assertEqual(events[-1][1]["agent_stop_reason"], "brainstorm_only")
        self.assertEqual(len(model.calls), 1)

    def test_history_rejects_changed_sources(self):
        ctx = context()
        ctx.history.append({"id": "parent", "status": "completed", "mode": "qa",
                            "document_versions": {"a": 1}, "query": "old",
                            "result": {"blocks": [{"text": "old answer"}]}})
        req = ResearchRequest(mode="qa", query="follow up", document_ids=["a", "b"],
                              parent_run_id="parent")
        self.assertEqual(_history(req, ctx), [])
