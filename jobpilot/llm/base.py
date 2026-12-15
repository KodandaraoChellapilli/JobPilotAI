"""LLM abstraction. Agents ask for a *task* with *facts*; providers turn that into prose.

Providers must only use the supplied facts. Callers still validate output with services.truth_guard."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class LLMResult:
    text: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0


class LLMError(Exception):
    pass


class LLMProvider(Protocol):
    name: str

    def generate(self, task: str, facts: dict, instructions: str = "") -> LLMResult: ...


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)
