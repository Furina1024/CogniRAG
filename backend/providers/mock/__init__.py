from providers.pipeline import Pipeline

from .answers import MockAdapters


class MockProvider(Pipeline):
    def __init__(self):
        super().__init__(*[MockAdapters()] * 4)
