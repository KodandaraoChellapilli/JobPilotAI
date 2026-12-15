from __future__ import annotations

from .base import JobSource, RawJob, SourceError
from .remotive import RemotiveSource
from .sample import SampleSource

REGISTRY: dict[str, type] = {"sample": SampleSource, "remotive": RemotiveSource}


def build_sources(names) -> list[JobSource]:
    return [REGISTRY[n]() for n in names if n in REGISTRY]


__all__ = ["JobSource", "RawJob", "SourceError", "build_sources", "REGISTRY"]
