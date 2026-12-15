"""Recognise which applicant-tracking system a job URL belongs to, and where its application form lives.

Only sites listed here are ever opened by the browser connector (an allow-list, so a malicious or mistyped
job URL can't make the server browse somewhere arbitrary)."""
from __future__ import annotations

import re
from urllib.parse import urlparse

# ats name -> (host regex, human label)
SITES: dict[str, tuple[str, str]] = {
    "greenhouse": (r"(^|\.)greenhouse\.io$", "Greenhouse"),
    "lever": (r"(^|\.)lever\.co$", "Lever"),
    "ashby": (r"(^|\.)ashbyhq\.com$", "Ashby"),
    "workable": (r"(^|\.)workable\.com$", "Workable"),
}
# Known but NOT automatable: they require an account/sign-in, so we hand over to the user.
UNSUPPORTED = {
    r"(^|\.)myworkdayjobs\.com$": "Workday requires you to create an account and sign in",
    r"(^|\.)workday\.com$": "Workday requires you to create an account and sign in",
    r"(^|\.)linkedin\.com$": "LinkedIn forbids automated applications",
    r"(^|\.)indeed\.com$": "Indeed forbids automated applications",
    r"(^|\.)icims\.com$": "iCIMS requires you to create an account",
    r"(^|\.)taleo\.net$": "Taleo requires you to create an account",
}


def unsupported_reason(url: str) -> str | None:
    host = (urlparse(url).hostname or "").lower()
    for pat, why in UNSUPPORTED.items():
        if re.search(pat, host):
            return why
    return None


def detect_ats(url: str, extra_hosts: tuple[str, ...] = ()) -> str | None:
    """Return the ATS key for a URL, or None when unsupported. `extra_hosts` (dev/test only) are treated as
    local replicas: the first path segment names the ATS they imitate, e.g. http://127.0.0.1:8080/lever/jobs/1."""
    p = urlparse(url or "")
    host = (p.hostname or "").lower()
    if p.scheme == "https":
        for name, (pat, _) in SITES.items():
            if re.search(pat, host):
                return name
    if host in extra_hosts and p.scheme in ("http", "https"):
        first = p.path.strip("/").split("/")[0]
        return first if first in SITES else "generic"
    return None


def application_url(ats: str, url: str) -> str:
    """Posting URL -> URL of the page that contains the form."""
    p = urlparse(url)
    path = p.path.rstrip("/")
    if ats == "lever" and not path.endswith("/apply"):
        path += "/apply"
    elif ats == "ashby" and not path.endswith("/application"):
        path += "/application"
    elif ats == "workable" and not path.endswith("/apply"):
        path += "/apply"
    return p._replace(path=path).geturl()


def label(ats: str) -> str:
    return SITES.get(ats, (None, ats.title()))[1]
