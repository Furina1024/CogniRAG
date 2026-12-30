from providers.pipeline import Pipeline
import os
from cognirag_research_agent.model import deepseek_key_path


def adapters():
    from providers.real.integrated import IntegratedAdapters
    adapter = IntegratedAdapters()
    return dict.fromkeys(("retrieval", "reasoning", "comparison", "socratic"), adapter)


class RealProvider(Pipeline):
    def __init__(self):
        super().__init__(**adapters())
        self.adaptive = True


def create_real_provider():
    mode = os.getenv("COGNIRAG_AGENT_MODE", "auto").strip().lower()
    if mode == "auto":
        key_file = deepseek_key_path()
        custom_config = (
            os.getenv("COGNIRAG_LLM_MODEL", "").strip() not in ("", "deepseek-flash")
            or os.getenv("COGNIRAG_LLM_BASE_URL", "").strip().rstrip("/")
            not in ("", "https://api.deepseek.com")
            or any(os.getenv(name, "").strip() for name in (
                "COGNIRAG_LLM_API_KEY", "COGNIRAG_LLM_API_KEY_FILE",
            ))
        )
        if key_file.is_file() and not custom_config:
            from cognirag_research_agent.model import ChatCompletionsModel, read_key_file
            from providers.real.model_agent import ModelAgentProvider
            model = ChatCompletionsModel("deepseek-flash",
                base_url=ChatCompletionsModel.DEEPSEEK_BASE, api_key=read_key_file(key_file))
            return ModelAgentProvider(model)
        return RealProvider()
    if mode == "offline":
        return RealProvider()
    if mode == "llm":
        from providers.real.model_agent import ModelAgentProvider
        return ModelAgentProvider()
    raise ValueError("COGNIRAG_AGENT_MODE must be auto, offline or llm")
