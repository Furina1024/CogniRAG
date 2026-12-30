"""Run a real-provider API smoke test against disposable local data."""
import json
import os
import tempfile
import time


def main():
    with tempfile.TemporaryDirectory() as directory:
        os.environ.update(COGNIRAG_DATA=directory, COGNIRAG_PROVIDER="real",
                          COGNIRAG_AGENT_MODE="offline", COGNIRAG_SPEED="0")
        from fastapi.testclient import TestClient
        import main as app_module

        with TestClient(app_module.app, base_url="http://testserver/api/v1/") as client:
            session = client.post("sessions", json={}).json()["id"]
            for mode, ids, query in [
                ("qa", ["rag", "selfrag"], "What are the methods and limitations?"),
                ("compare", ["rag", "selfrag"], "Compare methods and datasets"),
                ("socratic", [], "Design a study of evidence support"),
            ]:
                response = client.post(f"sessions/{session}/runs", json={
                    "mode": mode, "query": query, "document_ids": ids,
                })
                assert response.status_code == 202, response.text
                run_id = response.json()["run_id"]
                stream = client.get(f"runs/{run_id}/events").text
                assert "event: run.completed" in stream, stream[-1500:]
                run = client.get(f"runs/{run_id}").json()
                assert run["result"]["mode"] == mode
                assert all(c["document_id"] in ids for c in run["citations"])
                print(mode, "completed", len(run["citations"]), "citations")
            import pymupdf
            with pymupdf.open() as pdf:
                page = pdf.new_page()
                page.insert_text((72, 72), "Zephyr accuracy reaches 93 percent.")
                data = pdf.tobytes()
            upload = client.post("documents", files={"files": ("zephyr.pdf", data, "application/pdf")})
            assert upload.status_code == 202, upload.text
            doc_id = upload.json()["items"][0]["document_id"]
            for _ in range(100):
                doc = client.get(f"documents/{doc_id}").json()
                if doc["status"] in {"ready", "failed"}:
                    break
                time.sleep(0.1)
            assert doc["status"] == "ready", doc
            response = client.post(f"sessions/{session}/runs", json={
                "mode": "qa", "query": "Zephyr accuracy", "document_ids": [doc_id],
            })
            assert response.status_code == 202, response.text
            run_id = response.json()["run_id"]
            assert "event: run.completed" in client.get(f"runs/{run_id}/events").text
            run = client.get(f"runs/{run_id}").json()
            assert any("Zephyr" in c["quote"] and c["page"] == 1 for c in run["citations"])
            print("uploaded PDF retrieval completed")
            response = client.post(f"sessions/{session}/runs", json={
                "mode": "compare", "query": "这些研究的结论有哪些分歧？",
                "document_ids": ["rag", "selfrag"],
                "options": {"language": "zh-CN", "dimensions": [
                    "方法", "数据集", "评价指标", "研究发现", "局限性", "响应延迟",
                ]},
            })
            assert response.status_code == 202, response.text
            run_id = response.json()["run_id"]
            assert "event: run.completed" in client.get(f"runs/{run_id}/events").text
            run = client.get(f"runs/{run_id}").json()
            rows = run["result"]["rows"]
            for row in rows[:5]:
                for cell in row["cells"].values():
                    assert cell["citation_ids"], row
                    assert cell["status"] == "supported", row
            assert all(c["status"] == "not_reported" for c in rows[5]["cells"].values()), rows[5]
            print("Chinese comparison dimensions completed")


if __name__ == "__main__":
    main()
