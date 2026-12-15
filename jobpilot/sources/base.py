"""Job source plugins. Add a source by implementing `JobSource` and registering it in sources/__init__.py.

Sources must use official APIs/feeds and respect each site's terms and rate limits."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class RawJob:
    source: str
    external_id: str
    title: str
    company: str
    description: str
    location: str = ""
    url: str = ""
    work_mode: str = ""           # optional hint; analysed from text when empty
    salary_min: int | None = None
    salary_max: int | None = None
    employment_type: str = ""
    posted_at: str = ""
    extra: dict = field(default_factory=dict)


class SourceError(Exception):
    pass


class JobSource(Protocol):
    name: str

    def search(self, query: str, location: str = "", remote: bool | None = None, limit: int = 25) -> list[RawJob]: ...
