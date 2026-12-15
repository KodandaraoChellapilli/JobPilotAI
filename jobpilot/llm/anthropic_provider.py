"""Anthropic Claude provider. Requires `pip install anthropic` and ANTHROPIC_API_KEY."""
from __future__ import annotations

import json

from .base import LLMError, LLMResult

SYSTEM = (
    "You write job-application material for a real candidate. Use ONLY the facts in the JSON provided. "
    "Never invent employers, titles, degrees, certifications, skills, dates, metrics or years of experience. "
    "If information is missing, write a clearly marked placeholder like [needs your input] instead of guessing. "
    "Return only the requested text."
)

TASK_PROMPTS = {
    "summary": "Write a 2-sentence professional resume summary tailored to the target job.",
    "cover_letter": "Write a concise, professional cover letter (max 250 words) for this job.",
    "short_message": "Write a 2-sentence application message to a recruiter.",
    "why_company": "Draft a short answer to 'Why do you want to work here?'. Mark anything company-specific you do not know as a placeholder.",
    "follow_up_email": "Write a short, polite follow-up email (with a Subject line) for a job application submitted a while ago.",
    "thank_you_email": "Write a short thank-you email (with a Subject line) after an interview. Leave a [placeholder] for any specific conversation detail you were not given.",
    "outreach_message": "Write a 2-3 sentence message to a recruiter or hiring manager at the company. Use [name] as a placeholder for the recipient.",
    "interview_questions": "Write 12 likely interview questions, one per line, formatted 'category|question' where category is one of technical, behavioral, gap, company, ask.",
}


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, model: str):
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover
            raise LLMError("The 'anthropic' package is not installed") from exc
        self._client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def generate(self, task: str, facts: dict, instructions: str = "") -> LLMResult:
        prompt = f"{TASK_PROMPTS[task]}\n{instructions}\n\nFACTS:\n{json.dumps(facts, indent=2, default=str)}"
        try:
            r = self._client.messages.create(
                model=self.model, max_tokens=1200, system=SYSTEM,
                messages=[{"role": "user", "content": prompt}],
            )
        except Exception as exc:
            raise LLMError(f"Anthropic request failed: {exc}") from exc
        text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip()
        return LLMResult(text=text, model=self.model, tokens_in=r.usage.input_tokens, tokens_out=r.usage.output_tokens)
