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
    # --- more engineering
    "Swift": ["swift"], "iOS": ["ios"], "Android": ["android"], "Flutter": ["flutter"], "React Native": ["react native"],
    "Ruby": ["ruby"], "Rails": ["rails", "ruby on rails"], "PHP": ["php"], "Laravel": ["laravel"], ".NET": [".net", "dotnet", "asp.net"],
    "Elasticsearch": ["elasticsearch", "opensearch"], "Prometheus": ["prometheus"], "Grafana": ["grafana"], "Ansible": ["ansible"],
    "Jenkins": ["jenkins"], "GitHub Actions": ["github actions"], "API Testing": ["api testing", "postman"], "Cypress": ["cypress"],
    "Observability": ["observability", "monitoring and alerting"], "SRE": ["sre", "site reliability"],
    # --- AI / ML depth
    "MLOps": ["mlops", "mlflow", "kubeflow"], "Hugging Face": ["hugging face", "huggingface"], "Computer Vision": ["computer vision"],
    "Vector Databases": ["vector database", "vector databases", "pinecone", "pgvector", "faiss", "weaviate"], "AI Agents": ["ai agents", "agentic"],
    "Fine-tuning": ["fine-tuning", "fine tuning", "finetuning"], "OpenAI API": ["openai api", "openai"], "Claude API": ["claude api", "anthropic api"],
    # --- security
    "Cybersecurity": ["cybersecurity", "information security", "infosec"], "SIEM": ["siem", "splunk"], "Incident Response": ["incident response"],
    "Network Security": ["network security", "firewalls"], "Penetration Testing": ["penetration testing", "pentesting", "pen testing"],
    "IAM": ["iam", "identity and access management"], "Compliance": ["compliance", "soc 2", "iso 27001", "gdpr"], "Risk Management": ["risk management", "risk assessment"],
    # --- product / design
    "Product Management": ["product management", "product manager"], "Roadmapping": ["roadmapping", "product roadmap"],
    "Figma": ["figma"], "UX Research": ["ux research", "user research"], "Wireframing": ["wireframing", "wireframes", "prototyping"],
    "User Stories": ["user stories"], "OKRs": ["okrs"],
    # --- marketing / sales / ops
    "SEO": ["seo", "search engine optimization"], "Content Marketing": ["content marketing", "content strategy"],
    "Google Analytics": ["google analytics", "ga4"], "HubSpot": ["hubspot"], "Salesforce": ["salesforce"], "CRM": ["crm"],
    "Email Marketing": ["email marketing", "email campaigns"], "Paid Media": ["google ads", "paid media", "ppc", "paid search"],
    "Project Management": ["project management", "pmp"], "Six Sigma": ["six sigma", "lean six sigma"], "Supply Chain": ["supply chain", "logistics"],
    "Financial Modeling": ["financial modeling", "financial modelling"], "Accounting": ["accounting", "gaap"], "SAP": ["sap"], "QuickBooks": ["quickbooks"],
    # --- people skills that hiring managers screen for
    "Team Leadership": ["team leadership", "people management", "managing a team", "mentoring"], "Public Speaking": ["public speaking", "presentations"],
    # --- healthcare
    "HIPAA": ["hipaa"], "EHR": ["ehr", "electronic health records", "epic systems"], "Patient Care": ["patient care", "clinical care"],
    "Test Automation": ["test automation", "unit testing", "pytest", "jest"], "Selenium": ["selenium"], "Playwright": ["playwright"],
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
