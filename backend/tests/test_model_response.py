import io
import json
import unittest
from unittest.mock import patch

from cognirag_research_agent.model import ChatCompletionsModel, ModelError


class ResponseTests(unittest.TestCase):
    def response(self, reason="stop"):
        return io.BytesIO(json.dumps({"choices": [{
            "finish_reason": reason, "message": {"content": '{"ok": true}'}
        }]}).encode())

    def test_deepseek_limits_and_complete_response(self):
        model = ChatCompletionsModel("deepseek-flash", base_url="https://api.deepseek.com", api_key="test")
        with patch("cognirag_research_agent.model.urlopen", return_value=self.response()) as call:
            result = model._request("Return JSON", {"mode": "compare"})
        body = json.loads(call.call_args.args[0].data)
        self.assertEqual(body["max_tokens"], 8192)
        self.assertTrue(result["ok"])

    def test_length_is_reported_without_using_partial_json(self):
        model = ChatCompletionsModel("deepseek-flash", base_url="https://api.deepseek.com", api_key="test")
        with patch("cognirag_research_agent.model.urlopen", return_value=self.response("length")):
            with self.assertRaisesRegex(ModelError, "长度上限"):
                model._request("Return JSON", {"mode": "qa"})
