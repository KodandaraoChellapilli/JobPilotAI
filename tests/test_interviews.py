from datetime import datetime, timedelta, timezone

from .conftest import PROFILE, signup
from .test_workflow import search

GOOD = ("When our nightly pipeline kept failing, I was responsible for fixing reliability. I rebuilt the Airflow DAGs in Python, "
        "added retries and alerting, and as a result runtime dropped 40% and failures fell from 12 a month to 1. I documented it for the team.")


def iso(hours):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="minutes")


def start(client, h, **kw):
    r = client.post("/api/interviews", json=kw, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_generic_and_job_specific_sessions(client, user):
    s = start(client, user, kind="mixed", count=5)
    assert s["total"] == 5 and s["answered"] == 0 and {t["category"] for t in s["turns"]} >= {"technical", "behavioral"}
    t = start(client, user, kind="technical", count=4)
    assert {x["category"] for x in t["turns"]} <= {"technical", "gap"}
    b = start(client, user, kind="behavioral", count=3)
    assert all(x["category"] in ("behavioral", "company") for x in b["turns"])
    search(client, user)
    job = client.get("/api/jobs", headers=user).json()[0]
    j = start(client, user, kind="mixed", job_id=job["id"], count=6)
    assert j["job_id"] == job["id"] and job["title"] in j["title"]
    assert client.post("/api/interviews", json={"kind": "weird"}, headers=user).status_code == 400
    assert client.post("/api/interviews", json={"job_id": 9999}, headers=user).status_code == 404


def test_answering_grades_persists_and_completes_session(client, user):
    s = start(client, user, kind="behavioral", count=2)
    r1 = client.post(f"/api/interviews/{s['id']}/answer", json={"index": 0, "answer": GOOD}, headers=user).json()
    assert r1["feedback"]["score"] >= 60 and r1["session"]["answered"] == 1 and r1["session"]["status"] == "in_progress"
    r2 = client.post(f"/api/interviews/{s['id']}/answer", json={"index": 1, "answer": "um i guess we did stuff"}, headers=user).json()
    assert r2["feedback"]["score"] < r1["feedback"]["score"] and r2["session"]["status"] == "completed"
    saved = client.get(f"/api/interviews/{s['id']}", headers=user).json()
    assert saved["average"] == round((r1["feedback"]["score"] + r2["feedback"]["score"]) / 2, 1) and saved["turns"][0]["answer"] == GOOD
    acts = [a["action"] for a in client.get("/api/audit", headers=user).json()]
    assert acts.count("interview_answer_evaluated") == 2 and "interview_session_completed" in acts
    assert client.post(f"/api/interviews/{s['id']}/answer", json={"index": 5, "answer": "x"}, headers=user).status_code == 400
    assert client.post(f"/api/interviews/{s['id']}/answer", json={"index": 0, "answer": "  "}, headers=user).status_code == 400


def test_invented_skills_are_flagged_in_session_feedback(client, user):
    s = start(client, user, kind="technical", count=1)
    fb = client.post(f"/api/interviews/{s['id']}/answer", json={"index": 0, "answer": GOOD + " I also ran Kubernetes and Kafka clusters daily."}, headers=user).json()["feedback"]
    assert any("Kubernetes" in w for w in fb["warnings"])


def test_interview_answers_are_metered_by_plan(client, user):
    s = start(client, user, kind="mixed", count=6)
    codes = [client.post(f"/api/interviews/{s['id']}/answer", json={"index": i % 6, "answer": GOOD}, headers=user).status_code for i in range(6)]
    assert codes == [200] * 5 + [402]


def test_analytics_from_real_sessions(client, user):
    assert client.get("/api/interviews/analytics", headers=user).json()["answers"] == 0
    a = start(client, user, kind="behavioral", count=2)
    client.post(f"/api/interviews/{a['id']}/answer", json={"index": 0, "answer": "I don't know"}, headers=user)
    b = start(client, user, kind="behavioral", count=2)
    client.post(f"/api/interviews/{b['id']}/answer", json={"index": 0, "answer": GOOD}, headers=user)
    an = client.get("/api/interviews/analytics", headers=user).json()
    assert an["sessions"] == 2 and an["answers"] == 2 and len(an["trend"]) == 2 and an["improvement"] > 0
    assert an["weakest_area"] in an["by_category"] and an["common_improvements"] and set(an["star_coverage"]) == {"situation", "task", "action", "result"}
    other = signup(client, "o@x.com")
    assert client.get("/api/interviews/analytics", headers=other).json()["answers"] == 0
    assert client.get(f"/api/interviews/{a['id']}", headers=other).status_code == 404
    assert client.post(f"/api/interviews/{a['id']}/answer", json={"index": 0, "answer": GOOD}, headers=other).status_code == 404


def test_star_assist_uses_only_your_own_experience(client, user):
    r = client.post("/api/interviews/star-assist", json={"question": "Tell me about a time you improved a pipeline.", "notes": "Our nightly job failed. I added retries."}, headers=user).json()
    assert any("Airflow" in m["bullet"] or "Python" in m["bullet"] for m in r["your_material"])
    covered = {p["part"]: p["covered"] for p in r["star"]}
    assert covered["Action"] is True and covered["Result"] is False
    profile_bullets = {b for e in PROFILE["experience"] for b in e["bullets"]}
    assert all(m["bullet"] in profile_bullets for m in r["your_material"])


def test_buddy_gives_live_hints(client, user):
    q = "Tell me about a time you disagreed with a teammate. (use STAR)"
    empty = client.post("/api/interviews/buddy", json={"question": q, "partial": ""}, headers=user).json()
    assert empty["hints"][0]["level"] == "info" and empty["words"] == 0
    weak = client.post("/api/interviews/buddy", json={"question": q, "partial": "um we basically talked and like, you know, sort of agreed on using Kubernetes " * 3, "seconds": 20}, headers=user).json()
    texts = " ".join(h["text"] for h in weak["hints"])
    assert "filler" in texts and "Kubernetes" in texts and "STAR" in texts and weak["on_track"] is False
    good = client.post("/api/interviews/buddy", json={"question": q, "partial": GOOD}, headers=user).json()
    assert good["on_track"] is True
    usage = client.get("/api/me", headers=user).json()["usage"]["used"]
    assert usage["mock_interviews"] == 0 and usage["llm_calls"] == 0          # live hints cost nothing


def test_schedule_reminders_ics_and_status_sync(client, user):
    search(client, user, "a")
    job = client.get("/api/jobs", headers=user).json()[0]
    app = client.post(f"/api/jobs/{job['id']}/prepare", headers=user).json()
    client.post(f"/api/applications/{app['id']}/approve", headers=user)
    client.post(f"/api/applications/{app['id']}/confirm", json={"reference": "X"}, headers=user)
    assert client.get(f"/api/applications/{app['id']}", headers=user).json()["status"] == "submitted"
    soon = client.post("/api/interviews/events", json={"application_id": app["id"], "starts_at": iso(5), "kind": "phone screen", "location": "Zoom", "notes": "Ask about team"}, headers=user)
    assert soon.status_code == 201 and soon.json()["job"]["title"] == job["title"] and 4 <= soon.json()["in_hours"] <= 5.1
    assert client.get(f"/api/applications/{app['id']}", headers=user).json()["status"] == "interview"
    client.post("/api/interviews/events", json={"starts_at": iso(24 * 20), "kind": "onsite"}, headers=user)
    evs = client.get("/api/interviews/events", headers=user).json()
    assert [e["kind"] for e in evs] == ["phone screen", "onsite"]
    notes = client.get("/api/notifications", headers=user).json()["items"]
    first = [n for n in notes if n["kind"] == "interview_reminder"]
    assert len(first) == 1 and "starts in" in first[0]["message"] and first[0]["message"].count(job["title"]) == 1
    client.get("/api/notifications", headers=user)
    reminders = [n for n in client.get("/api/notifications", headers=user).json()["items"] if n["kind"] == "interview_reminder"]
    assert len(reminders) == 1                                              # idempotent: one reminder per interview
    ics = client.get(f"/api/interviews/events/{soon.json()['id']}.ics", headers=user)
    assert ics.headers["content-type"].startswith("text/calendar") and "BEGIN:VEVENT" in ics.text and "SUMMARY:Phone Screen" in ics.text and "TRIGGER:-PT30M" in ics.text
    assert client.delete(f"/api/interviews/events/{soon.json()['id']}", headers=user).status_code == 204
    assert len(client.get("/api/interviews/events", headers=user).json()) == 1


def test_schedule_validation_and_isolation(client, user):
    assert client.post("/api/interviews/events", json={"starts_at": "next tuesday ish"}, headers=user).status_code == 400
    assert client.post("/api/interviews/events", json={"starts_at": iso(3), "application_id": 999}, headers=user).status_code == 404
    ev = client.post("/api/interviews/events", json={"starts_at": iso(3)}, headers=user).json()
    other = signup(client, "o@x.com")
    assert client.get("/api/interviews/events", headers=other).json() == []
    assert client.delete(f"/api/interviews/events/{ev['id']}", headers=other).status_code == 404
    assert client.get(f"/api/interviews/events/{ev['id']}.ics", headers=other).status_code == 404
