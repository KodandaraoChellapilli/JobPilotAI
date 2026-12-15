"""Job fingerprinting for de-duplication across sources and repeated searches."""
from __future__ import annotations

import hashlib
import re

_NOISE = re.compile(r"\b(remote|hybrid|onsite|on-site)\b|[^a-z0-9 ]")
_ABBREV = {"sr": "senior", "jr": "junior"}


def _norm(s: str) -> str:
    words = _NOISE.sub(" ", (s or "").lower()).split()
    return " ".join(_ABBREV.get(w, w) for w in words)


def _norm_company(s: str) -> str:
    s = re.sub(r"\b(inc|llc|ltd|corp|corporation|co|gmbh|plc)\b\.?", " ", (s or "").lower())
    return re.sub(r"[^a-z0-9]", "", s)


def fingerprint(title: str, company: str, location: str = "") -> str:
    """Same title at the same company (and city) is the same job regardless of board or casing.

    Seniority is kept (Senior != Junior); only abbreviations (Sr/Jr) and work-mode words are normalised."""
    key = f"{_norm(title)}|{_norm_company(company)}|{_norm(location.split(',')[0]) if location else ''}"
    return hashlib.sha256(key.encode()).hexdigest()[:32]
