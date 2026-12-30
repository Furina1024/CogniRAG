import unittest

from providers.real.integrated import evidence_status


class DimensionStatusTests(unittest.TestCase):
    def test_explicit_and_ambiguous_upload(self):
        docs = {"p": {"id": "p", "pages": [
            "Method: We use a fixed retriever. The dataset is large."
        ]}}
        citation = {"document_id": "p", "page": 1, "chunk_id": "c",
                    "quote": "Method: We use a fixed retriever."}
        self.assertEqual(evidence_status("方法", citation, docs), "supported")
        citation["quote"] = "The dataset is large."
        self.assertEqual(evidence_status("数据集", citation, docs), "uncertain")
        citation["quote"] = "Method: invented."
        self.assertEqual(evidence_status("方法", citation, docs), "uncertain")


if __name__ == "__main__":
    unittest.main()
