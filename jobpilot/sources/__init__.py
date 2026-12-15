from __future__ import annotations

from .base import JobSource, RawJob, SourceError
from .boards import AdzunaSource, ArbeitnowSource, GreenhouseSource, LeverSource
from .remotive import RemotiveSource
from .sample import SampleSource

REGISTRY: dict[str, type] = {"sample": SampleSource, "remotive": RemotiveSource, "arbeitnow": ArbeitnowSource,
                             "greenhouse": GreenhouseSource, "lever": LeverSource, "adzuna": AdzunaSource}


def build_sources(names, settings=None) -> list[JobSource]:
    """Instantiate the named sources. Providers that need configuration read it from `settings`;
    one that is named but not configured still loads and reports a clear SourceError when searched."""
    out: list[JobSource] = []
    for n in names:
        if n not in REGISTRY:
            continue
        if n == "greenhouse":
            out.append(GreenhouseSource(getattr(settings, "greenhouse_boards", ())))
        elif n == "lever":
            out.append(LeverSource(getattr(settings, "lever_companies", ())))
        elif n == "adzuna":
            out.append(AdzunaSource(getattr(settings, "adzuna_app_id", ""), getattr(settings, "adzuna_app_key", ""), getattr(settings, "adzuna_country", "us")))
        else:
            out.append(REGISTRY[n]())
    return out


__all__ = ["JobSource", "RawJob", "SourceError", "build_sources", "REGISTRY"]
