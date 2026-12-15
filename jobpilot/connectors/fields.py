"""Map arbitrary application-form fields (by their label/name/placeholder) to the user's approved data.

Principles: only fill what we can answer truthfully from approved data; never tick consent boxes; never answer
demographic (EEO) questions - prefer the form's own "decline to self-identify" choice."""
from __future__ import annotations

import re

# Order matters: the first matching rule wins.
_RULES: list[tuple[str, str]] = [
    ("eeo", r"gender|\brace\b|ethnic|veteran|disabilit|sexual orientation|pronoun|hispanic|latino|transgender|demographic"),
    ("consent", r"\bagree\b|consent|privacy (policy|notice)|terms|i (have read|acknowledge|understand)|gdpr|data processing|certify"),
    ("first_name", r"first\s*name|given\s*name|\bfname\b|preferred first"),
    ("last_name", r"last\s*name|family\s*name|surname|\blname\b"),
    ("email", r"e-?mail"),
    ("phone", r"phone|mobile|telephone|\bcell\b"),
    ("linkedin", r"linked\s*-?in"),
    ("website", r"website|portfolio|personal (site|url)|github|\burl\b|\blink\b"),
    ("resume", r"resume|\bcv\b|curriculum"),
    ("cover_letter", r"cover\s*letter|motivation letter|additional (info|information)"),
    ("authorization", r"authori[sz]ed to work|legally (eligible|authori[sz]ed|permitted)|work authori[sz]ation|right to work|eligible to work"),
    ("sponsorship", r"sponsor"),
    ("salary", r"salary|compensation|pay expectation|desired pay"),
    ("availability", r"start date|notice period|availab|when can you (start|join)|earliest"),
    ("years_experience", r"years of (professional |relevant |work )?experience|how many years"),
    ("why_company", r"why (do you want|are you interested|would you like|us\b|this (company|role|position))|what (interests|excites|attracts) you|why .{0,30}(join|work (for|at|with))"),
    ("location", r"current location|\bcity\b|where are you (based|located)|\blocation\b|address"),
    ("full_name", r"^(your |full |legal )?name\b|\bfull\s*name|your name|legal name|^name\*?$"),
]
_COMPILED = [(k, re.compile(p, re.I)) for k, p in _RULES]
_DECLINE = re.compile(r"decline|prefer not|do not wish|don'?t wish|not to (say|answer|disclose|self)|rather not", re.I)


def _norm(text: str) -> str:
    """first_name / firstName / first-name -> 'first name' so one pattern covers every spelling."""
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "")
    return re.sub(r"[_\[\]]+", " ", text).strip()


def classify(descriptor: dict) -> str | None:
    """descriptor: {label, name, id, placeholder, autocomplete}. Label text is the strongest signal."""
    primary = " ".join(str(descriptor.get(k) or "") for k in ("label", "placeholder", "aria"))
    secondary = " ".join(str(descriptor.get(k) or "") for k in ("name", "id", "autocomplete"))
    for text in (primary, secondary):
        text = _norm(text)
        if not text:
            continue
        for key, pat in _COMPILED:
            if pat.search(text):
                return key
    return None


def _split_name(full: str) -> tuple[str, str]:
    parts = (full or "").split()
    return (parts[0], " ".join(parts[1:])) if parts else ("", "")


def resolve(key: str, payload: dict) -> str | None:
    """The text to enter for `key`, or None if we have no approved/truthful answer."""
    c, ans, ex = payload.get("contact", {}), payload.get("answers", {}), payload.get("extras", {})
    first, last = _split_name(c.get("name", ""))
    table = {
        "first_name": first, "last_name": last, "full_name": c.get("name", ""),
        "email": c.get("email", ""), "phone": c.get("phone", ""),
        "linkedin": ex.get("linkedin", ""), "website": ex.get("website", ""), "location": ex.get("city", ""),
        "cover_letter": payload.get("cover_letter", ""),
        "authorization": _yes_no_auth(ans.get("work_authorization", "")),
        "sponsorship": ans.get("sponsorship", ""),
        "salary": ans.get("salary_expectation", ""),
        "availability": ans.get("availability", ""),
        "years_experience": ans.get("years_experience", ""),
        "why_company": ans.get("why_company", ""),
    }
    v = (table.get(key) or "").strip()
    return v or None


def _yes_no_auth(text: str) -> str:
    """'Authorized to work in the US' / 'US citizen' -> Yes. Anything we can't read as clearly affirmative is left
    unanswered rather than guessed (it is a legal statement)."""
    t = (text or "").lower()
    if re.search(r"\b(not|no longer|without)\b.*authori[sz]ed|\bnot (a )?(citizen|permitted|eligible)", t):
        return "No"
    return "Yes" if re.search(r"authori[sz]ed|citizen|permanent resident|green card|\bgc\b|work permit|\bh-?1b\b|\bead\b|eligible", t) else ""


def choose_option(key: str, value: str, options: list[str]) -> int | None:
    """Pick the index of the option to select for a <select>/radio group, or None if none fits."""
    low = [o.strip().lower() for o in options]
    if key == "eeo":
        return next((i for i, o in enumerate(options) if _DECLINE.search(o)), None)
    v = value.strip().lower()
    if key in ("authorization",) or v in ("yes", "no"):
        want = v
        for i, o in enumerate(low):
            if o == want or o.startswith(want + " ") or o.startswith(want + ",") or o.startswith(want + "."):
                return i
        return None
    for i, o in enumerate(low):
        if o and o == v:
            return i
    for i, o in enumerate(low):
        if o and len(o) > 2 and (o in v or v in o):
            return i
    return None
