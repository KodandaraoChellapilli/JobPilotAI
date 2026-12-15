"""Bundled offline sample listings so the full workflow runs without network access or API keys."""
from __future__ import annotations

from .base import RawJob

_JOBS = [
    ("s1", "Senior Data Engineer", "Northwind Analytics", "Remote, US", "remote", 140000, 175000,
     "Build and own batch and streaming data pipelines.\n\nRequirements:\n- 5+ years of data engineering experience\n- Strong Python and SQL\n- Experience with Airflow and Snowflake\n- AWS (S3, Glue)\n\nNice to have:\n- Kafka\n- dbt\n- Terraform"),
    ("s2", "Data Engineer", "Contoso Retail", "Chicago, IL", "hybrid", 110000, 140000,
     "Join our platform team.\n\nWhat you'll need:\n- 3+ years experience with ETL and data modeling\n- Python, SQL, Spark\n- Azure or AWS\n\nBonus:\n- Databricks\n- Power BI\nHybrid - 3 days in office."),
    ("s3", "Machine Learning Engineer (LLMs)", "Lumen AI", "San Francisco, CA", "hybrid", 170000, 220000,
     "Ship LLM-powered products.\n\nRequirements:\n- 4+ years Python\n- LLMs, RAG, prompt engineering\n- PyTorch\n- Docker and Kubernetes\n\nPreferred:\n- LangChain\n- AWS\nMust be authorized to work in the US; no sponsorship available."),
    ("s4", "Backend Software Engineer", "Brightpath", "Remote", "remote", 120000, 155000,
     "Requirements:\n- 3+ years building REST APIs\n- Python (FastAPI or Django) or Java\n- PostgreSQL, Redis\n- Docker, CI/CD\n\nNice to have:\n- Kubernetes\n- GraphQL"),
    ("s5", "Business Analyst", "Harbor Health", "Boston, MA", "onsite", 85000, 105000,
     "Requirements:\n- 2+ years business analysis and requirements gathering\n- SQL and Excel\n- Tableau or Power BI\n- Agile / Scrum, Jira\n\nPreferred:\n- Python"),
    ("s6", "Analytics Engineer", "Northwind Analytics", "Remote, US", "remote", 115000, 145000,
     "Requirements:\n- SQL, dbt, Snowflake\n- Data modeling\n- Git\n\nNice to have:\n- Python\n- Airflow\n- Tableau"),
    ("s7", "Full Stack Developer", "Pixelforge", "Austin, TX", "hybrid", 105000, 135000,
     "Requirements:\n- 3+ years JavaScript and TypeScript\n- React and Node.js\n- PostgreSQL\n- REST APIs\n\nNice to have:\n- AWS\n- Docker"),
    ("s8", "Cloud DevOps Engineer", "Stratus Systems", "Remote, US", "remote", 130000, 165000,
     "Requirements:\n- 4+ years with AWS\n- Terraform, Kubernetes, Docker\n- CI/CD pipelines\n- Linux, Python scripting\n\nNice to have:\n- Azure"),
    ("s9", "Junior Data Analyst", "Greenleaf Foods", "Denver, CO", "onsite", 62000, 78000,
     "Requirements:\n- SQL and Excel\n- Tableau\n- Statistics\n\nNice to have:\n- Python, Pandas"),
    ("s10", "Staff Data Engineer", "Quanta Labs", "Remote", "remote", 190000, 240000,
     "Requirements:\n- 8+ years in data engineering\n- Spark, Kafka, Airflow\n- Python or Scala\n- System design\n- Active TS/SCI security clearance\n\nNice to have:\n- Kubernetes"),
]


class SampleSource:
    name = "sample"

    def search(self, query: str, location: str = "", remote: bool | None = None, limit: int = 25) -> list[RawJob]:
        terms = [t for t in query.lower().split() if t not in {"engineer", "developer", "and", "or"}] or query.lower().split()
        out = []
        for ext, title, company, loc, mode, lo, hi, desc in _JOBS:
            hay = f"{title} {desc}".lower()
            if terms and not any(t in hay for t in terms):
                continue
            if location and location.lower() not in loc.lower() and mode != "remote":
                continue
            if remote is True and mode != "remote":
                continue
            out.append(RawJob("sample", ext, title, company, desc, loc, f"https://example.com/jobs/{ext}", mode, lo, hi, "full-time"))
        # A second board re-listing the same role exercises de-duplication.
        if any(o.external_id == "s1" for o in out):
            out.append(RawJob("sample", "s1-dup", "Sr. Data Engineer", "Northwind Analytics, Inc.", _JOBS[0][7], "Remote, US", "https://example.com/jobs/s1-dup", "remote", 140000, 175000))
        return out[:limit]
