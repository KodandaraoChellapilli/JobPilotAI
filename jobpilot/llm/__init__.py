from __future__ import annotations

from ..config import Settings
from .base import LLMError, LLMProvider, LLMResult
from .heuristic import HeuristicProvider


def build_provider(settings: Settings) -> LLMProvider:
    want = settings.llm_provider
    if want == "anthropic" or (want == "auto" and settings.anthropic_api_key):
        from .anthropic_provider import AnthropicProvider
        return AnthropicProvider(settings.anthropic_api_key, settings.anthropic_model)
    return HeuristicProvider()


__all__ = ["LLMError", "LLMProvider", "LLMResult", "HeuristicProvider", "build_provider"]
