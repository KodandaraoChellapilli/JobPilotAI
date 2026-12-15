from __future__ import annotations

from pydantic import BaseModel, Field


class Credentials(BaseModel):
    email: str = Field(min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=200)


class ProfileIn(BaseModel):
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    headline: str | None = None
    summary: str | None = None
    skills: list[str] | None = None
    experience: list[dict] | None = None
    education: list[str] | None = None
    certifications: list[str] | None = None
    projects: list[str] | None = None
    target_titles: list[str] | None = None
    locations: list[str] | None = None
    remote_preference: str | None = Field(default=None, pattern="^(remote|hybrid|onsite|any)$")
    salary_min: int | None = Field(default=None, ge=0)
    work_authorization: str | None = None
    requires_sponsorship: bool | None = None
    answers: dict[str, str] | None = None


class ResumeText(BaseModel):
    text: str = Field(min_length=20, max_length=100_000)


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    location: str = ""
    remote: bool | None = None
    sources: list[str] | None = None


class ImportJob(BaseModel):
    title: str
    company: str
    description: str = Field(min_length=20)
    location: str = ""
    url: str = ""


class WorkflowIn(BaseModel):
    query: str = Field(min_length=1)
    location: str = ""
    remote: bool | None = None
    sources: list[str] | None = None
    min_score: float = 60
    max_prepare: int = Field(default=3, ge=1, le=20)


class AnswersIn(BaseModel):
    answers: dict[str, str]
    remember: bool = True


class ConfirmIn(BaseModel):
    reference: str = ""


class StatusIn(BaseModel):
    status: str


class NotesIn(BaseModel):
    notes: str | None = None
    follow_up_date: str | None = None


class CoverLetterIn(BaseModel):
    text: str = Field(min_length=10)


class FeedbackIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    answer: str = Field(max_length=5000)


class DraftIn(BaseModel):
    kind: str = Field(pattern="^(follow_up|thank_you|outreach)$")


class SavedSearchIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    query: str = Field(min_length=1, max_length=200)
    location: str = ""
    remote: bool | None = None
