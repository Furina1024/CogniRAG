"""Run with python -m unittest discover -s tests from backend/."""

import json
import os
import tempfile
import unittest

import pymupdf
from fastapi.testclient import TestClient

temp = tempfile.TemporaryDirectory()
os.environ.update(COGNIRAG_DATA=temp.name, COGNIRAG_SPEED="0", COGNIRAG_PROVIDER="mock")
import main
from corpus import PAPERS
from store import ROOT, db, get


class Workflow(unittest.TestCase):
    def setUp(self):
        ctx = TestClient(main.app, base_url="http://testserver/api/v1/")
        self.t = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        self.sid = self.t.post("sessions", json={}).json()["id"]
        self.url = "sessions/" + self.sid + "/runs"

    def run_case(
        self, mode="qa", keys=None, query="How do these methods work?", **extra
    ):
        data = dict(
            mode=mode,
            document_ids=list(PAPERS) if keys is None else keys,
            query=query,
            **extra,
        )
        res = self.t.post(self.url, json=data)
        self.assertEqual(res.status_code, 202, res.text)
        endpoint = "runs/" + res.json()["run_id"]
        sse = self.t.get(endpoint + "/events").text
        events = [json.loads(x[6:]) for x in sse.splitlines() if x.startswith("data: ")]
        self.assertEqual([v["seq"] for v in events], list(range(1, len(events) + 1)))
        self.assertIn("event: run.completed", sse)
        r = self.t.get(endpoint).json()
        self.assertEqual(events[-2]["payload"], r["result"])
        self.assertTrue(
            all(c["document_id"] in data["document_ids"] for c in r["citations"])
        )
        return r, sse

    def test_geometry(self):
        count = 0
        for key in PAPERS:
            with db() as c:
                content = get(c, "content", "text_" + key)
            url = "documents/" + key + "/file"
            self.assertEqual(
                self.t.get(url, headers={"Range": "bytes=0-99"}).status_code, 206
            )
            with pymupdf.open(stream=self.t.get(url).content, filetype="pdf") as pdf:
                self.assertEqual(len(pdf), 4)
                for citation in content["evidence"]:
                    page = pdf[citation["page"] - 1]
                    words = []
                    for b in citation["bboxes"]:
                        x, y = b["x"] * page.rect.width, b["y"] * page.rect.height
                        right, bottom = (
                            x + b["width"] * page.rect.width,
                            y + b["height"] * page.rect.height,
                        )
                        self.assertTrue(
                            0 <= x < right <= page.rect.width
                            and 0 <= y < bottom <= page.rect.height
                        )
                        words += page.get_textbox(
                            pymupdf.Rect(x - 0.1, y - 0.1, right + 0.1, bottom + 0.1)
                        ).split()
                    self.assertEqual(" ".join(words), citation["quote"])
                    count += 1
        self.assertEqual(count, 24)

    def test_events(self):
        r, sse = self.run_case(keys=["selfrag"])
        self.assertEqual(
            [s["stage"] for s in r["stages"]],
            ["plan", "retrieve", "reason", "reflect", "retrieve", "reflect"],
        )
        self.assertEqual(
            [s["state"] for s in r["stages"] if s["stage"] == "reflect"],
            ["gap", "verified"],
        )
        endpoint = "runs/" + r["id"]
        for query, headers in [("?after=9", {}), ("", {"Last-Event-ID": "9"})]:
            resumed = self.t.get(endpoint + "/events" + query, headers=headers).text
            self.assertEqual(sse[sse.index("id: 10\n") :], resumed)
        self.assertIn("answer.delta", sse)
        for c in r["citations"]:
            self.assertEqual(self.t.get(endpoint + "/citations/" + c["id"]).json(), c)
        r, _ = self.run_case(query="What is the latency?")
        self.assertEqual(r["result"]["reflection"]["status"], "partially_supported")

    def test_constraints(self):
        for mode, ids in [
            ("qa", []),
            ("compare", ["rag"]),
            ("qa", ["rag", "rag"]),
            ("qa", ["missing"]),
        ]:
            self.assertGreaterEqual(
                self.t.post(
                    self.url, json=dict(mode=mode, query="test", document_ids=ids)
                ).status_code,
                400,
            )
        params = dict(mode="qa", query="test", document_ids=["rag"])
        self.assertEqual(
            self.t.post(
                self.url, json=dict(params, options=dict(retrieval_strategy="graph"))
            ).status_code,
            422,
        )
        self.assertFalse(self.t.get("capabilities").json()["graph"])

        def once():
            return self.t.post(
                self.url, json=params, headers={"Idempotency-Key": "a"}
            ).json()["run_id"]

        self.assertEqual(once(), once())

    def test_compare(self):
        r, events = self.run_case(
            "compare", options=dict(dimensions=["Method", "Latency"])
        )
        self.assertIn("comparison.row.upsert", events)
        self.assertIn("conflict.upsert", events)
        self.assertEqual(len(r["result"]["conflicts"]), 2)
        self.assertEqual(
            r["result"]["rows"][1]["cells"]["rag"]["status"], "not_reported"
        )

    def test_inquiry(self):
        first, events = self.run_case("socratic", [])
        self.assertIn("socratic.question.upsert", events)
        self.assertIn("experiment.upsert", events)
        self.assertEqual(first["citations"], [])
        second, _ = self.run_case(
            "socratic", ["rag"], "Retrieval coverage", parent_run_id=first["id"]
        )
        self.assertTrue(second["result"]["questions"][-1]["citation_ids"])
        url = "sessions/" + self.sid
        exp = first["result"]["experiments"][0]["id"]
        self.t.patch(
            url + "/experiments/" + exp, json={"completed": True}
        ).raise_for_status()
        messages = self.t.get(url + "/messages").json()["items"]
        self.assertTrue(messages[1]["run"]["result"]["experiments"][0]["completed"])
        self.assertEqual(len(messages), 4)
        self.t.delete(url).raise_for_status()
        self.assertEqual(self.t.get("runs/" + first["id"]).status_code, 404)

    def test_chinese_qa_stream_and_english_default(self):
        english, _ = self.run_case()
        self.assertEqual(english["options"]["language"], "en")
        options = {"language": "zh-CN"}
        qa, stream = self.run_case(
            query="这些论文如何处理检索与推理？", options=options
        )
        self.assertEqual(qa["citations"], english["citations"])
        self.assertEqual(qa["options"]["language"], "zh-CN")
        self.assertIn("三种方法", qa["result"]["blocks"][0]["text"])
        self.assertIn("核", qa["stages"][0]["summary"])
        by_block = {}
        for frame in stream.strip().split("\n\n"):
            lines = frame.splitlines()
            name = lines[1].removeprefix("event: ")
            payload = json.loads(lines[2][6:])["payload"]
            if name.startswith("stage.") or name in ("plan.ready", "reflection.ready"):
                self.assertRegex(payload["summary"], "[一-龥]")
            if name == "answer.delta":
                by_block.setdefault(payload["block_id"], []).append(payload["delta"])
            if name == "citation.upsert":
                self.assertIn(payload, english["citations"])
        for block in qa["result"]["blocks"]:
            pieces = by_block[block["id"]]
            self.assertEqual("".join(pieces), block["text"])
            if block["type"] == "paragraph":
                self.assertRegex(block["text"], "[一-龥]")
                self.assertGreater(len(pieces), 1)
        missing, _ = self.run_case(query="响应延迟是多少？", options=options)
        self.assertEqual(
            missing["result"]["reflection"]["status"], "partially_supported"
        )
        self.assertIn("延迟", missing["result"]["blocks"][0]["text"])
        self.assertEqual(
            self.t.post(
                self.url,
                json=dict(
                    mode="qa",
                    query="test",
                    document_ids=["rag"],
                    options={"language": "fr"},
                ),
            ).status_code,
            422,
        )

    def test_chinese_matrix_and_citations(self):
        dims = [
            "Research question",
            "Method",
            "Assumptions",
            "Dataset",
            "Metrics",
            "Findings",
            "Limitations",
            "Future work",
            "Latency",
            "自定义维度",
        ]
        en, _ = self.run_case("compare", options=dict(language="en", dimensions=dims))
        zh, _ = self.run_case(
            "compare", options=dict(language="zh-CN", dimensions=dims)
        )
        self.assertEqual(zh["citations"], en["citations"])
        self.assertEqual(len(zh["citations"]), 24)
        for c in zh["citations"]:
            self.assertTrue(c["quote"].isascii() and c["bboxes"])
        result = zh["result"]
        self.assertIn("评测", result["summary"])
        self.assertEqual(result["rows"][-1]["label"], "自定义维度")
        for row in result["rows"]:
            self.assertRegex(row["label"], "[一-龥]")
            for cell in row["cells"].values():
                self.assertRegex(cell["text"], "[一-龥]")
        self.assertEqual(result["rows"][-2]["cells"]["rag"]["text"], "原文未提及")
        for conflict in result["conflicts"]:
            for field in ("title", "explanation", "suggested_validation"):
                self.assertRegex(conflict[field], "[一-龥]")
            for claim in conflict["claims"]:
                self.assertRegex(claim["text"], "[一-龥]")
        custom, _ = self.run_case(
            "compare",
            options=dict(
                language="zh-CN", dimensions=["方法", "数据集", "评价指标", "局限性"]
            ),
        )
        for row in custom["result"]["rows"]:
            self.assertTrue(row["cells"]["rag"]["citation_ids"])

    def test_bilingual_socratic_history(self):
        first, _ = self.run_case(
            "socratic", [], "如何减少无依据的回答？", options={"language": "zh-CN"}
        )
        self.assertFalse(first["citations"])
        q = first["result"]["questions"][0]
        self.assertIn("成功", q["question"])
        option = q["options"][1]["text"]
        self.assertIn("检索", option)
        second, _ = self.run_case(
            "socratic",
            ["rag"],
            option,
            parent_run_id=first["id"],
            options={"language": "zh-CN", "response_to_question_id": q["id"]},
        )
        result = second["result"]
        self.assertIn("检索覆盖率", result["hypotheses"][0]["text"])
        self.assertTrue(result["questions"][-1]["citation_ids"])
        for q in result["questions"]:
            for s in [q["question"], q["purpose"], *(o["text"] for o in q["options"])]:
                self.assertRegex(s, "[一-龥]")
        for exp in result["experiments"]:
            for s in [exp["title"], exp["description"], *exp["metrics"]]:
                self.assertRegex(s, "[一-龥]")
        url = "sessions/" + self.sid
        self.t.patch(
            url + "/experiments/" + result["experiments"][0]["id"],
            json={"completed": True},
        ).raise_for_status()
        third, _ = self.run_case(
            "socratic",
            [],
            "Paired ablation",
            parent_run_id=second["id"],
            options={"language": "en"},
        )
        self.assertIn("retrieval coverage", third["result"]["hypotheses"][0]["text"])
        turns = [
            m["run"]
            for m in self.t.get(url + "/messages").json()["items"]
            if "run" in m
        ]
        self.assertEqual(
            [r["options"]["language"] for r in turns], ["zh-CN", "zh-CN", "en"]
        )
        self.assertTrue(turns[1]["result"]["experiments"][0]["completed"])
        self.assertEqual(turns[1]["result"]["idea_summary"], result["idea_summary"])

    def test_upload(self):
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((24, 80), "A new text passage.")
            payload = pdf.tobytes()
        files = [
            ("files", (name, data, "application/pdf"))
            for name, data in [
                ("new.pdf", payload),
                ("again.pdf", payload),
                ("bad.pdf", b"not a pdf"),
                ("damaged.pdf", b"%PDF-1.5\ninvalid"),
            ]
        ]
        items = self.t.post("documents", files=files).json()["items"]
        self.assertEqual(
            [x["status"] for x in items], ["queued", "duplicate", "rejected", "queued"]
        )
        for i in (0, 3):
            key = items[i]["document_id"]
            job = "ingestion-jobs/" + items[i]["job_id"]
            events = self.t.get(job + "/events").text
            endpoint = "documents/" + key
            if i == 0:
                self.assertIn("document.ready", events)
                self.assertEqual((ROOT / (key + ".pdf")).read_bytes(), payload)
                with db() as c:
                    self.assertIn(
                        "A new text passage.",
                        get(c, "content", "text_" + key)["pages"][0],
                    )
                self.assertFalse(self.run_case(keys=[key])[0]["citations"])
            else:
                self.assertIn("document.failed", events)
                retry = self.t.post(endpoint + "/retry").json()
                self.assertIn(
                    "document.failed",
                    self.t.get("ingestion-jobs/" + retry["job_id"] + "/events").text,
                )
            self.t.delete(endpoint).raise_for_status()
            self.assertFalse((ROOT / (key + ".pdf")).exists())
