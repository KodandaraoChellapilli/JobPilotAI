from jobpilot.agents.profile import parse_resume_text
from jobpilot.services.dedupe import fingerprint
from jobpilot.services.experience import total_years
from jobpilot.services.job_analysis import analyze_description, parse_salary
from jobpilot.services.matching import score_match
from jobpilot.services.security import hash_password, make_token, read_token, verify_password
from jobpilot.services.skills import extract_skills
from jobpilot.services.truth_guard import check_resume_facts, unsupported_skills, validate_generated

from .conftest import PROFILE


def test_extract_skills_handles_punctuation_and_aliases():
    s = extract_skills("We use C++, Node.js, Postgres and k8s. Not javascripty or pythonic.")
    assert {"C++", "Node.js", "PostgreSQL", "Kubernetes"} <= set(s)
    assert "JavaScript" not in s and "Python" not in s


def test_job_description_required_vs_preferred_and_unusual_formatting():
    a = analyze_description("REQUIREMENTS\nPython, SQL\nNICE TO HAVE:\nKafka\n\n\n5+ years experience. Remote. Salary $100k-$130k")
    assert a["required_skills"] == ["Python", "SQL"] and a["preferred_skills"] == ["Kafka"]
    assert a["min_years"] == 5 and a["work_mode"] == "remote" and a["salary"] == (100000, 130000)


def test_bad_or_missing_salary_is_not_guessed():
    assert parse_salary("great pay!") is None
    assert parse_salary("$5 - $7 per hour") is None
    assert analyze_description("")["required_skills"] == []


def test_dedupe_fingerprint():
    assert fingerprint("Senior Data Engineer", "Acme, Inc.", "Remote, US") == fingerprint("Sr. Data Engineer", "ACME Inc", "Remote")
    assert fingerprint("Senior Data Engineer", "Acme") != fingerprint("Junior Data Engineer", "Acme")


def test_experience_overlap_not_double_counted():
    assert total_years([{"start": "2020-01", "end": "2022-01"}, {"start": "2021-01", "end": "2022-01"}]) == 2.0
    assert total_years([{"title": "x"}]) == 0.0  # missing dates


def test_match_scoring_explains_gaps_and_flags():
    job = {"title": "Data Engineer", "required_skills": ["Python", "Kafka"], "preferred_skills": ["dbt"], "min_years": 15,
           "work_mode": "remote", "location": "Remote", "flags": []}
    m = score_match(PROFILE, job)
    assert m["matched_required"] == ["Python"] and m["missing_required"] == ["Kafka"]
    assert any("possible disqualifier" in f for f in m["flags"])
    assert 0 < m["score"] < 100 and "estimate" in m["explanation"]


def test_match_with_no_data_is_low_confidence():
    m = score_match({"skills": []}, {"title": "x", "required_skills": [], "preferred_skills": []})
    assert m["confidence"] == "low"


def test_truth_guard_catches_invented_skills_and_years():
    assert unsupported_skills("I know Kubernetes and Python", PROFILE) == ["Kubernetes"]
    assert validate_generated("10 years of Python", PROFILE, 6.0)
    assert not validate_generated("Python and SQL for 5 years", PROFILE, 6.0)


def test_resume_fact_check_detects_fabrication():
    fake = {"experience": [{"title": "CTO", "company": "Acme Corp", "start": "2020-01", "end": "Present", "bullets": []}], "skills": ["Rust"]}
    problems = check_resume_facts(fake, PROFILE)
    assert len(problems) == 2


def test_parse_resume_text():
    text = """Jane Doe
jane@x.com | 555-222-3333

Summary
Data person.

Skills
Python, SQL, Airflow

Experience
Data Engineer - Acme Corp, 2019-2022
- Built pipelines with Airflow
Analyst at Beta | Jan 2017 - Dec 2018
- Made reports

Education
BSc Math
"""
    p = parse_resume_text(text)
    assert p["full_name"] == "Jane Doe" and p["email"] == "jane@x.com"
    assert "Airflow" in p["skills"]
    assert [e["title"] for e in p["experience"]] == ["Data Engineer", "Analyst"]
    assert p["experience"][1]["start"] == "2017-01" and p["experience"][0]["bullets"] == ["Built pipelines with Airflow"]
    assert p["education"] == ["BSc Math"]


def test_parse_incomplete_resume_warns():
    p = parse_resume_text("Just some words about python")
    assert p["warnings"] and "Python" in p["skills"]


def test_passwords_and_tokens():
    h = hash_password("secret123")
    assert verify_password("secret123", h) and not verify_password("nope", h)
    t = make_token(7, "k", 60)
    assert read_token(t, "k") == 7 and read_token(t, "other") is None and read_token(t + "x", "k") is None
    assert read_token(make_token(7, "k", -1), "k") is None  # expired


def test_dev_secret_is_persisted_between_restarts(tmp_path):
    from jobpilot.config import _persisted_dev_secret
    f = str(tmp_path / "secret")
    first = _persisted_dev_secret("a" * 40, f)
    assert first == "a" * 40 and _persisted_dev_secret("b" * 40, f) == first   # second start reuses the saved key
