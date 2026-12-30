import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cognirag_research_agent.model import ChatCompletionsModel
from providers.real import create_real_provider, RealProvider
from providers.real.model_agent import ModelAgentProvider


class KeyFileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.local_key = Path(temp.name) / "deepseek.key"
        patcher = patch("cognirag_research_agent.model.project_key_path", return_value=self.local_key)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_project_key_takes_priority(self):
        self.local_key.write_text("project-test-key", encoding="utf-8")
        with tempfile.TemporaryDirectory() as home:
            other = Path(home) / ".config" / "cognirag" / "deepseek.key"
            other.parent.mkdir(parents=True)
            other.write_text("home-test-key", encoding="utf-8")
            with patch.dict(os.environ, {"COGNIRAG_LLM_MODEL": "deepseek-flash",
                                         "COGNIRAG_LLM_BASE_URL": "https://api.deepseek.com"}, clear=True), \
                    patch.object(Path, "home", return_value=Path(home)):
                self.assertEqual(ChatCompletionsModel.from_env().api_key, "project-test-key")
                self.assertEqual(create_real_provider().model.api_key, "project-test-key")

    def test_launcher_auto_selects_only_for_default_deepseek_file(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / ".config" / "cognirag" / "deepseek.key"
            with patch.dict(os.environ, {}, clear=True), patch.object(Path, "home", return_value=Path(home)):
                self.assertIsInstance(create_real_provider(), RealProvider)
                path.parent.mkdir(parents=True)
                path.write_text("test-file-key", encoding="utf-8")
                provider = create_real_provider()
                self.assertIsInstance(provider, ModelAgentProvider)
                self.assertEqual(provider.model.model, "deepseek-flash")
                os.environ["COGNIRAG_AGENT_MODE"] = "offline"
                self.assertIsInstance(create_real_provider(), RealProvider)
                del os.environ["COGNIRAG_AGENT_MODE"]
                os.environ["COGNIRAG_LLM_BASE_URL"] = "http://localhost:1234/v1"
                self.assertIsInstance(create_real_provider(), RealProvider)

    def test_deepseek_default_file_and_environment_precedence(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / ".config" / "cognirag" / "deepseek.key"
            path.parent.mkdir(parents=True)
            path.write_text("test-file-key\n", encoding="utf-8")
            env = {"COGNIRAG_LLM_MODEL": "deepseek-flash",
                   "COGNIRAG_LLM_BASE_URL": "https://api.deepseek.com"}
            with patch.dict(os.environ, env, clear=True), patch.object(Path, "home", return_value=Path(home)):
                self.assertEqual(ChatCompletionsModel.from_env().api_key, "test-file-key")
                os.environ["COGNIRAG_LLM_API_KEY"] = "test-env-key"
                self.assertEqual(ChatCompletionsModel.from_env().api_key, "test-env-key")

    def test_file_is_not_forwarded_to_other_providers(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / ".config" / "cognirag" / "deepseek.key"
            path.parent.mkdir(parents=True)
            path.write_text("test-file-key", encoding="utf-8")
            with patch.dict(os.environ, {"COGNIRAG_LLM_MODEL": "local",
                                         "COGNIRAG_LLM_BASE_URL": "http://localhost:1234/v1"}, clear=True), \
                    patch.object(Path, "home", return_value=Path(home)):
                self.assertEqual(ChatCompletionsModel.from_env().api_key, "")

    def test_explicit_file_rejects_invalid_key(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "key.txt"
            path.write_text("two keys", encoding="utf-8")
            with patch.dict(os.environ, {"COGNIRAG_LLM_MODEL": "local",
                                         "COGNIRAG_LLM_BASE_URL": "http://localhost:1234/v1",
                                         "COGNIRAG_LLM_API_KEY_FILE": str(path)}, clear=True):
                with self.assertRaises(ValueError):
                    ChatCompletionsModel.from_env()
