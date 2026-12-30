import os
import unittest
from unittest.mock import patch

from academic_rag.reranking import RerankerError
from providers.real.hybrid_search import rank
from providers.real.integrated import dimension_hits


def citation(key, doc, quote):
    return dict(id=key, chunk_id=key, document_id=doc, document_title=doc, page=1,
                section="", quote=quote)


class HybridSearchTests(unittest.TestCase):
    def setUp(self):
        self.citations = [
            citation("a1", "a", "Method: sparse retrieval ranks passages."),
            citation("a2", "a", "The dataset contains 100 examples."),
            citation("b1", "b", "Method: a dense retriever ranks passages."),
            citation("b2", "b", "The dataset contains 200 examples."),
        ]
        self.env = patch.dict(os.environ, {"COGNIRAG_EMBEDDING_MODEL": "",
                                           "COGNIRAG_RERANKER_MODEL": ""})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_hybrid_scores_and_per_document_coverage(self):
        hits = rank(self.citations, "method retrieval", per_document=1)
        self.assertEqual({c["document_id"] for c, _ in hits}, {"a", "b"})
        for c, hit in hits:
            self.assertEqual(c["id"], hit.chunk.chunk_id)
            self.assertIsNotNone(hit.dense_score)
            self.assertIsNotNone(hit.fused_score)
        self.assertEqual(hits[0][0]["id"], "a1")

    def test_dense_strategy_and_empty_inputs(self):
        hits = rank(self.citations, "dataset", top_k=2, strategy="dense")
        self.assertEqual(len(hits), 2)
        self.assertTrue(all(h.lexical_score is None for _, h in hits))
        self.assertEqual(rank([], "query"), [])
        self.assertEqual(rank(self.citations, "  "), [])

    def test_missing_local_model_falls_back(self):
        with patch.dict(os.environ, {"COGNIRAG_EMBEDDING_MODEL": "missing-model-directory"}):
            with self.assertLogs("providers.real.hybrid_search", level="WARNING"):
                hits = rank(self.citations, "sparse retrieval", top_k=1)
        self.assertEqual(hits[0][0]["id"], "a1")

    def test_reranker_failure_uses_fusion(self):
        from unittest.mock import Mock
        from providers.real.hybrid_search import _chunk, _index
        retriever = _index(tuple(_chunk(c) for c in self.citations), "", "", "auto")
        failing = Mock()
        failing.retrieve.side_effect = [RerankerError("unavailable"),
                                        retriever.retrieve("sparse retrieval", top_k=1, rerank=False)]
        with patch("providers.real.hybrid_search._index", return_value=failing):
            with self.assertLogs("providers.real.hybrid_search", level="WARNING"):
                hits = rank(self.citations, "sparse retrieval", top_k=1)
        self.assertEqual(hits[0][0]["id"], "a1")
        self.assertFalse(failing.retrieve.call_args.kwargs["rerank"])

    def test_dimension_requires_matching_evidence(self):
        self.assertEqual(set(dimension_hits("数据集", self.citations)), {"a", "b"})
        self.assertEqual(dimension_hits("响应延迟", self.citations), {})

    def test_chinese_bigram_retrieval(self):
        docs = [citation("zh1", "a", "数据集包含一百个样本。"),
                citation("zh2", "b", "模型采用图结构进行推理。")]
        self.assertEqual(rank(docs, "数据集", top_k=1)[0][0]["id"], "zh1")


if __name__ == "__main__":
    unittest.main()
