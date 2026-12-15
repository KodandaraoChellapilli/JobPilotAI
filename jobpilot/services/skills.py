"""Skill vocabulary + extraction. Canonical name -> aliases. Extend freely."""
from __future__ import annotations

import re

VOCAB: dict[str, list[str]] = {
    "Python": ["python"], "Java": ["java"], "JavaScript": ["javascript", "js"], "TypeScript": ["typescript"],
    "Go": ["golang"], "Rust": ["rust"], "C++": ["c++"], "C#": ["c#"], "Scala": ["scala"], "Kotlin": ["kotlin"],
    "SQL": ["sql"], "PostgreSQL": ["postgresql", "postgres"], "MySQL": ["mysql"], "MongoDB": ["mongodb", "mongo"],
    "Redis": ["redis"], "Snowflake": ["snowflake"], "BigQuery": ["bigquery"], "Redshift": ["redshift"],
    "Spark": ["spark", "pyspark"], "Hadoop": ["hadoop"], "Kafka": ["kafka"], "Airflow": ["airflow"], "dbt": ["dbt"],
    "ETL": ["etl", "elt"], "Data Modeling": ["data modeling", "data modelling"], "Databricks": ["databricks"],
    "AWS": ["aws", "amazon web services"], "Azure": ["azure"], "GCP": ["gcp", "google cloud"],
    "Docker": ["docker"], "Kubernetes": ["kubernetes", "k8s"], "Terraform": ["terraform"], "CI/CD": ["ci/cd", "cicd"],
    "Git": ["git", "github", "gitlab"], "Linux": ["linux"],
    "React": ["react", "react.js", "reactjs"], "Node.js": ["node.js", "nodejs", "node"], "Angular": ["angular"],
    "Vue": ["vue", "vue.js"], "HTML/CSS": ["html", "css"], "FastAPI": ["fastapi"], "Django": ["django"],
    "Flask": ["flask"], "Spring Boot": ["spring boot", "spring"], "REST APIs": ["rest", "restful", "rest api", "rest apis"],
    "GraphQL": ["graphql"], "Microservices": ["microservices"],
    "Machine Learning": ["machine learning", "ml"], "Deep Learning": ["deep learning"], "NLP": ["nlp", "natural language processing"],
    "LLMs": ["llm", "llms", "large language models", "generative ai", "genai"], "RAG": ["rag", "retrieval augmented generation", "retrieval-augmented generation"],
    "PyTorch": ["pytorch"], "TensorFlow": ["tensorflow"], "scikit-learn": ["scikit-learn", "sklearn"],
    "Pandas": ["pandas"], "NumPy": ["numpy"], "LangChain": ["langchain"], "Prompt Engineering": ["prompt engineering"],
    "Tableau": ["tableau"], "Power BI": ["power bi", "powerbi"], "Excel": ["excel"], "Statistics": ["statistics", "statistical analysis"],
    "A/B Testing": ["a/b testing", "ab testing"], "Data Analysis": ["data analysis", "data analytics"],
    "Agile": ["agile", "scrum"], "Jira": ["jira"], "Stakeholder Management": ["stakeholder management"],
    "Business Analysis": ["business analysis", "requirements gathering"], "System Design": ["system design"],
    "Testing": ["unit testing", "pytest", "test automation"], "Selenium": ["selenium"], "Playwright": ["playwright"],
}

_PATTERNS: list[tuple[str, re.Pattern[str]]] = []
for canon, aliases in VOCAB.items():
    alt = "|".join(re.escape(a) for a in sorted(set(aliases + [canon.lower()]), key=len, reverse=True))
    _PATTERNS.append((canon, re.compile(rf"(?<![a-z0-9+#.])(?:{alt})(?![a-z0-9+#]|\.[a-z0-9])", re.I)))


def extract_skills(text: str) -> list[str]:
    """Return canonical skills mentioned in text, in vocabulary order."""
    return [canon for canon, pat in _PATTERNS if pat.search(text or "")]


def canonical(skill: str) -> str:
    """Map a user-typed skill to its canonical name when known, else keep it as typed."""
    found = extract_skills(skill)
    return found[0] if len(found) == 1 and len(skill.split()) <= 3 else skill.strip()
