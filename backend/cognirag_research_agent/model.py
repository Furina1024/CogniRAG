from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


class ModelError(RuntimeError):
    """A model transport, refusal, or response-format failure."""


def project_key_path() -> Path:
    return Path(__file__).resolve().parents[2] / "deepseek.key"


def deepseek_key_path() -> Path:
    local = project_key_path()
    return local if local.is_file() else Path.home() / ".config" / "cognirag" / "deepseek.key"


def read_key_file(path: Path) -> str:
    try:
        key = path.read_text(encoding="utf-8-sig").strip()
    except OSError as exc:
        raise ValueError("Cannot read the API key file.") from exc
    if not key or not key.isascii() or any(ch.isspace() for ch in key):
        raise ValueError("The API key file must contain one nonempty ASCII key.")
    return key


class Completion(dict):
    """Keep provider usage separate from model-generated keys, per response."""

    def __init__(self, content: dict[str, Any], usage: Any):
        super().__init__(content)
        total = usage.get("total_tokens") if isinstance(usage, dict) else None
        self.total_tokens = total if type(total) is int and total >= 0 else None


class JsonModel(Protocol):
    async def complete(self, instructions: str, payload: dict[str, Any]) -> dict[str, Any]:
        ...


class ChatCompletionsModel:
    """JSON-mode adapter for a configurable OpenAI-compatible Chat Completions API."""

    DEFAULT_BASE_URL = "https://api.openai.com/v1"
    DEEPSEEK_BASE = "https://api.deepseek.com"

    def __init__(
        self,
        model: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        api_key: str = "",
        timeout: float = 90,
    ) -> None:
        if not model.strip():
            raise ValueError("Set COGNIRAG_LLM_MODEL to a model with Chat Completions JSON mode.")
        base = urlsplit(base_url)
        local = base.hostname in {"localhost", "127.0.0.1", "::1"}
        if (
            not base.hostname
            or base.username is not None
            or base.query
            or base.fragment
            or not (base.scheme == "https" or (base.scheme == "http" and local))
        ):
            raise ValueError("Provide an HTTPS API base URL (or HTTP on localhost).")
        if base.hostname == "api.openai.com" and not api_key:
            raise ValueError("Set COGNIRAG_LLM_API_KEY for the OpenAI endpoint.")
        self.model = model.strip()
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key
        self.timeout = timeout

    @classmethod
    def deepseek(cls) -> ChatCompletionsModel:
        """Explicit opt-in. Never forward this credential to a configurable URL."""
        key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if not key:
            path = deepseek_key_path()
            if path.is_file():
                key = path.read_text(encoding="utf-8-sig").strip()
        if not key or not key.isascii() or any(ch.isspace() for ch in key):
            raise ValueError("Set DEEPSEEK_API_KEY or put one key in ~/.config/cognirag/deepseek.key.")
        return cls("deepseek-flash", base_url=cls.DEEPSEEK_BASE, api_key=key)

    @classmethod
    def from_env(cls) -> ChatCompletionsModel:
        base_url = os.environ.get("COGNIRAG_LLM_BASE_URL", cls.DEFAULT_BASE_URL)
        key = os.environ.get("COGNIRAG_LLM_API_KEY", "").strip()
        key_file = os.environ.get("COGNIRAG_LLM_API_KEY_FILE", "").strip()
        if not key:
            path = Path(key_file).expanduser() if key_file else None
            if path is None and urlsplit(base_url).hostname == "api.deepseek.com":
                default = deepseek_key_path()
                if default.is_file():
                    path = default
            if path is not None:
                key = read_key_file(path)
        if urlsplit(base_url).hostname == "api.deepseek.com" and not key:
            raise ValueError("Set a DeepSeek API key or create ~/.config/cognirag/deepseek.key.")
        return cls(
            os.environ.get("COGNIRAG_LLM_MODEL", ""),
            base_url=base_url,
            api_key=key,
        )

    async def complete(self, instructions: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(self._request, instructions, payload)

    def _request(self, instructions: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
        }
        headers = {"Content-Type": "application/json"}
        if self.url == self.DEEPSEEK_BASE + "/chat/completions":
            # Real papers and comparison matrices can require long JSON responses.
            limit = 8192 if payload.get("mode") == "compare" else 4096
            body.update(thinking={"type": "disabled"}, max_tokens=limit, temperature=0)
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        request = Request(
            self.url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers,
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                envelope = json.load(response)
        except HTTPError as exc:
            exc.close()
            raise ModelError(f"Model endpoint returned HTTP {exc.code}.") from None
        except (URLError, OSError):
            raise ModelError("Could not reach the model endpoint or the request timed out.") from None
        except ValueError:
            raise ModelError("The model endpoint returned an invalid JSON response.") from None

        try:
            choice = envelope["choices"][0]
            message = choice["message"]
            if message.get("refusal"):
                raise ModelError("The model declined to answer.")
            reason = choice["finish_reason"]
            if reason == "length":
                raise ModelError("模型输出达到长度上限，JSON 未完整生成。请缩小问题范围或减少对比维度后重试。")
            if reason != "stop":
                raise ModelError(f"模型未正常结束响应（原因：{reason if reason in ('content_filter', 'tool_calls', 'insufficient_system_resource') else 'unknown'}）。")
            result = json.loads(message["content"])
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            raise ModelError("The model completion did not contain valid JSON content.") from None
        if not isinstance(result, dict):
            raise ModelError("The model must return a JSON object.")
        return Completion(result, envelope.get("usage"))
