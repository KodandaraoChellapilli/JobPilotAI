import io
import zipfile

from jobpilot.services import docs
from jobpilot.services.ats import ats_score, keyword_analysis

from .conftest import PROFILE, signup
from .test_workflow import search

LINKEDIN = """Vinny Test
Headline: Data Engineer | Python | SQL
About
I build reliable data pipelines on AWS and Snowflake. I enjoy turning messy sources into trusted analytics for finance teams.
Experience
Data Engineer at Acme Corp
Jan 2020 - Present
- Built Airflow pipelines loading Snowflake from AWS S3
Skills
Python, SQL, Airflow, Snowflake, AWS
"""


def _base(client, h, **kw):
    r = client.post("/api/resumes", json=kw, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_build_base_resume_with_template_and_list(client, user):
    r = _base(client, user, template="modern", label="My base")
    assert r["label"] == "My base" and r["template"] == "modern" and "Vinny Test" in r["text"]
    assert any(x["id"] == r["id"] for x in client.get("/api/resumes", headers=user).json())
    assert client.post("/api/resumes", json={"template": "fancy"}, headers=user).status_code == 400
    assert len(client.get("/api/resume-templates").json()) == 3


def test_tailored_resume_for_job(client, user):
    search(client, user)
    job = client.get("/api/jobs", headers=user).json()[0]
    r = _base(client, user, job_id=job["id"])
    assert r["job_id"] == job["id"] and r["report"]["fact_check"] == "passed"


def test_edit_creates_new_version_and_enforces_truth_guard(client, user):
    base = _base(client, user)
    ok = client.put(f"/api/resumes/{base['id']}", json={"summary": "Data engineer who ships dependable Python and SQL pipelines.", "label": "Tweaked"}, headers=user)
    assert ok.status_code == 200 and ok.json()["id"] != base["id"] and ok.json()["label"] == "Tweaked"
    assert ok.json()["content"]["summary"].startswith("Data engineer who ships")
    assert client.get(f"/api/resumes/{base['id']}", headers=user).json()["text"] == base["text"]          # original untouched
    bad = client.put(f"/api/resumes/{base['id']}", json={"skills": ["Python", "Kubernetes"]}, headers=user)
    assert bad.status_code == 400 and "Kubernetes" in bad.json()["detail"] and "Profile" in bad.json()["detail"]
    lie = client.put(f"/api/resumes/{base['id']}", json={"summary": "Staff engineer with 15+ years of Python."}, headers=user)
    assert lie.status_code == 400 and "experience" in lie.json()["detail"].lower()
    fake = client.put(f"/api/resumes/{base['id']}", json={"experience": [{"title": "CTO", "company": "Google", "start": "2010", "end": "2020"}]}, headers=user)
    assert fake.status_code == 400 and "not in profile" in fake.json()["detail"]


def test_ats_score_is_explained_and_metered(client, user):
    search(client, user)
    job = client.get("/api/jobs", headers=user).json()[0]
    rv = _base(client, user)
    a = client.get(f"/api/resumes/{rv['id']}/ats?job_id={job['id']}", headers=user).json()
    assert 0 <= a["score"] <= 100 and a["job_specific"] and a["breakdown"] and a["suggestions"] is not None
    assert {"matched", "missing_required", "coverage"} <= set(a["keywords"])
    assert sum(p["max"] for p in a["breakdown"]) == 100
    generic = client.get(f"/api/resumes/{rv['id']}/ats", headers=user).json()
    assert generic["job_specific"] is False
    acts = [x["action"] for x in client.get("/api/audit", headers=user).json()]
    assert acts.count("ats_checked") == 2
    assert client.get("/api/me", headers=user).json()["usage"]["used"]["ats_checks"] == 2


def test_ats_limit_enforced_by_plan(client, user):
    rv = _base(client, user)
    codes = [client.get(f"/api/resumes/{rv['id']}/ats", headers=user).status_code for _ in range(6)]
    assert codes == [200] * 5 + [402]


def test_ats_score_logic_rewards_real_improvements():
    weak = {"name": "A", "email": "", "phone": "", "summary": "", "skills": [], "experience": [{"title": "x", "bullets": ["did things", "worked on stuff"]}]}
    strong = {"name": "Ann Lee", "email": "a@b.com", "phone": "555-111-2222", "summary": "Engineer.", "skills": ["Python", "SQL"], "education": ["BSc"],
              "experience": [{"title": "Engineer", "bullets": ["Built pipelines cutting load time by 40%", "Led a team of 5 engineers", "Reduced cloud cost $20k per month"]}]}
    t = lambda c: " ".join(c.get("skills", []) + [b for e in c["experience"] for b in e["bullets"]])
    assert ats_score(strong, t(strong))["score"] > ats_score(weak, t(weak))["score"] + 30
    assert any("email" in s.lower() for s in ats_score(weak, t(weak))["suggestions"])
    job = {"required_skills": ["Python", "Kafka"], "preferred_skills": [], "description": "Kafka streaming kafka platform streaming"}
    kw = keyword_analysis(strong, t(strong), job)
    assert kw["matched"] == ["Python"] and kw["missing_required"] == ["Kafka"] and kw["coverage"] == 50
    assert "streaming" in kw["other_terms"]


def test_pdf_export_is_valid_and_text_selectable(client, user):
    rv = _base(client, user)
    r = client.get(f"/api/resumes/{rv['id']}/export?format=pdf", headers=user)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF-1.4") and r.content.rstrip().endswith(b"%%EOF")
    text = docs.pdf_to_text(r.content)                                  # round trip through a real PDF parser
    assert "Vinny Test" in text and "Python" in text and "Acme Corp" in text


def test_docx_export_round_trip(client, user):
    rv = _base(client, user)
    r = client.get(f"/api/resumes/{rv['id']}/export?format=docx", headers=user)
    assert r.status_code == 200 and "wordprocessingml" in r.headers["content-type"]
    assert zipfile.ZipFile(io.BytesIO(r.content)).testzip() is None
    text = docs.docx_to_text(r.content)
    assert "Vinny Test" in text and "Built Airflow pipelines" in text and "EXPERIENCE" in text


def test_long_resume_paginates_pdf():
    content = {"name": "N", "experience": [{"title": "T", "company": "C", "start": "2020", "end": "2021", "bullets": [f"Bullet number {i} " * 6 for i in range(120)]}]}
    pdf = docs.to_pdf(content)
    assert pdf.count(b"/Type /Page ") >= 2 and "Bullet number 119" in docs.pdf_to_text(pdf)


def test_other_export_formats_and_templates(client, user):
    rv = _base(client, user, template="compact")
    html = client.get(f"/api/resumes/{rv['id']}/export?format=html", headers=user).text
    assert "<h1>Vinny Test</h1>" in html and "font:12px" in html
    html2 = client.get(f"/api/resumes/{rv['id']}/export?format=html&template=modern", headers=user).text
    assert "#10B981" in html2
    assert client.get(f"/api/resumes/{rv['id']}/export?format=md", headers=user).text.startswith("# Vinny Test")
    assert client.get(f"/api/resumes/{rv['id']}/export?format=exe", headers=user).status_code == 400


def test_exports_are_metered_and_audited(client, user):
    rv = _base(client, user)
    codes = [client.get(f"/api/resumes/{rv['id']}/export?format=txt", headers=user).status_code for _ in range(6)]
    assert codes == [200] * 5 + [402]
    assert [a["action"] for a in client.get("/api/audit", headers=user).json()].count("resume_exported") == 5


def test_import_docx_pdf_and_text(client, auth):
    content = {"name": "Jane Doe", "email": "jane@x.com", "phone": "555-222-3333", "skills": ["Python", "SQL"],
               "experience": [{"title": "Data Engineer", "company": "Acme", "start": "2020-01", "end": "Present", "bullets": ["Built Python and SQL pipelines"]}]}
    for name, data in (("cv.docx", docs.to_docx(content)), ("cv.pdf", docs.to_pdf(content)), ("cv.txt", docs.render_html("") and b"Jane Doe\njane@x.com\nSkills\nPython, SQL\nExperience\nData Engineer - Acme, 2020-01 - Present\n- Built pipelines")):
        r = client.post("/api/profile/parse-resume-file", files={"file": (name, data)}, headers=auth)
        assert r.status_code == 200, (name, r.text)
        d = r.json()
        assert d["email"] == "jane@x.com" and "Python" in d["skills"] and d["experience"] and d["experience"][0]["title"] == "Data Engineer", name
    assert client.post("/api/profile/parse-resume-file", files={"file": ("cv.exe", b"MZ")}, headers=auth).status_code == 415
    assert client.post("/api/profile/parse-resume-file", files={"file": ("cv.docx", b"not a zip")}, headers=auth).status_code == 422
    assert client.post("/api/profile/parse-resume-file", files={"file": ("cv.pdf", b"%PDF-1.4 garbage")}, headers=auth).status_code == 422
    assert client.post("/api/profile/parse-resume-file", files={"file": ("big.txt", b"x" * 5_000_100)}, headers=auth).status_code == 413


def test_structured_version_comparison(client, user):
    a = _base(client, user, label="A")
    b = client.put(f"/api/resumes/{a['id']}", json={"skills": ["Python"], "summary": "Short pitch about Python."}, headers=user).json()
    c = client.get(f"/api/resumes/{a['id']}/compare-detail/{b['id']}", headers=user).json()
    assert "SQL" in c["skills_removed"] and c["summary_changed"] is True and {"ats", "label"} <= set(c["a"]) and "diff" in c


def test_resume_isolation(client, user):
    rv = _base(client, user)
    other = signup(client, "z@x.com")
    for url in (f"/api/resumes/{rv['id']}/ats", f"/api/resumes/{rv['id']}/export?format=pdf"):
        assert client.get(url, headers=other).status_code == 404
    assert client.put(f"/api/resumes/{rv['id']}", json={"summary": "x"}, headers=other).status_code == 404
    assert client.post("/api/resumes", json={"job_id": 9999}, headers=user).status_code == 404


def test_linkedin_analysis_uses_real_data_and_is_truthful(client, user):
    search(client, user)
    r = client.post("/api/linkedin/analyze", json={"text": LINKEDIN}, headers=user).json()
    assert 0 <= r["score"] <= 100 and r["findings"] and r["about_draft"]
    assert r["headline_options"] and all("Kubernetes" not in h for h in r["headline_options"])
    from jobpilot.services.skills import extract_skills
    assert {s.lower() for s in extract_skills(r["about_draft"])} <= {s.lower() for s in PROFILE["skills"]}   # no invented skills
    assert r["market_basis"].startswith("Based on")
    assert client.post("/api/linkedin/analyze", json={}, headers=user).status_code == 200                      # analyses the profile itself


def test_linkedin_to_profile_is_a_draft_only(client, auth):
    d = client.post("/api/linkedin/to-profile", json={"text": LINKEDIN}, headers=auth).json()
    assert d["full_name"] == "Vinny Test" and "Python" in d["skills"] and d["experience"][0]["company"] == "Acme Corp"
    assert d["warnings"][0].startswith("Converted from LinkedIn")
    assert client.get("/api/profile", headers=auth).json() is None                                           # nothing saved
    assert client.post("/api/linkedin/to-profile", json={"text": "hi"}, headers=auth).status_code == 400


def test_linkedin_tools_limit(client, user):
    codes = [client.post("/api/linkedin/analyze", json={}, headers=user).status_code for _ in range(3)]
    assert codes == [200, 200, 402]
