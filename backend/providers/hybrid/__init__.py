import os

from providers.mock import MockAdapters
from providers.pipeline import Pipeline
from providers.real import adapters


class HybridProvider(Pipeline):
    def __init__(self):
        selected = {}
        for name, real in adapters().items():
            choice = os.getenv(name.upper() + "_PROVIDER", "mock")
            selected[name] = {"mock": MockAdapters(), "real": real}[choice]
        super().__init__(**selected)
        self.adaptive = os.getenv("REASONING_PROVIDER", "mock") == "real"
