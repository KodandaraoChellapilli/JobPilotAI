from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class Credentials(BaseModel):
    email: str = Field(min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=200)


class ExperienceIn(BaseModel):
    """One job. Validated so a hand-edited/imported entry can never crash resume rendering later."""
    title: str = Field(min_length=1, max_length=200)
    company: str = Field(default="", max_length=200)
    start: str = Field(default="", max_length=20)
    end: str = Field(default="", max_length=20)
    bullets: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("bullets")
    @classmethod
    def _bullet_len(cls, v: list[str]) -> list[str]:
        if any(len(b) > 600 for b in v):
            raise ValueError("each bullet must be 600 characters or fewer")
        return [b.strip() for b in v if b.strip()]


class ProfileIn(BaseModel):
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    headline: str | None = None
    summary: str | None = None
    skills: list[str] | None = Field(default=None, max_length=200)
    experience: list[ExperienceIn] | None = Field(default=None, max_length=30)
    education: list[str] | None = Field(default=None, max_length=30)
    certifications: list[str] | None = Field(default=None, max_length=50)
    projects: list[str] | None = Field(default=None, max_length=30)
    target_titles: list[str] | None = Field(default=None, max_length=20)
    locations: list[str] | None = Field(default=None, max_length=20)
    remote_preference: str | None = Field(default=None, pattern="^(remote|hybrid|onsite|any)$")
    salary_min: int | None = Field(default=None, ge=0)
    work_authorization: str | None = None
    requires_sponsorship: bool | None = None
    answers: dict[str, str] | None = Field(default=None, max_length=60)

    @field_validator("answers")
    @classmethod
    def _answer_len(cls, v):
        if v and any(len(x) > 4000 for x in v.values()):
            raise ValueError("answers must be 4000 characters or fewer")
        return v


class ResumeText(BaseModel):
    text: str = Field(min_length=20, max_length=100_000)


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    location: str = ""
    remote: bool | None = None
    sources: list[str] | None = None


class ImportJob(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    company: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=20, max_length=60_000)
    location: str = Field(default="", max_length=200)
    url: str = Field(default="", max_length=500)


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


class CheckoutIn(BaseModel):
    plan: str = Field(max_length=20)


class AutomationIn(BaseModel):
    modes: dict[str, str]
    acknowledge_terms: bool = False


class ApplyPrefsIn(BaseModel):
    min_score: int | None = Field(default=None, ge=0, le=100)
    daily_limit: int | None = Field(default=None, ge=0, le=100)
    max_per_run: int | None = Field(default=None, ge=1, le=20)
    auto_prepare: bool | None = None


class ResumeCreateIn(BaseModel):
    job_id: int | None = None
    template: str = Field(default="classic", max_length=20)
    label: str = Field(default="", max_length=200)


class ResumeEditIn(BaseModel):
    label: str = Field(default="", max_length=200)
    template: str | None = Field(default=None, max_length=20)
    headline: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=2000)
    skills: list[str] | None = Field(default=None, max_length=60)
    experience: list[ExperienceIn] | None = Field(default=None, max_length=30)


class TextIn(BaseModel):
    text: str = Field(default="", max_length=30000)


class InterviewStartIn(BaseModel):
    kind: str = Field(default="mixed", max_length=20)
    job_id: int | None = None
    count: int = Field(default=6, ge=1, le=15)


class AnswerIn(BaseModel):
    index: int = Field(ge=0, le=50)
    answer: str = Field(max_length=6000)


class StarIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    notes: str = Field(default="", max_length=6000)


class BuddyIn(BaseModel):
    question: str = Field(max_length=500)
    partial: str = Field(default="", max_length=6000)
    seconds: float = Field(default=0, ge=0, le=3600)


class EventIn(BaseModel):
    application_id: int | None = None
    starts_at: str = Field(min_length=10, max_length=40)
    kind: str = Field(default="interview", max_length=30)
    location: str = Field(default="", max_length=300)
    notes: str = Field(default="", max_length=2000)
