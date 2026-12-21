"""Conservative bilingual signals. Extracted mentions are not verified requirements."""
from dataclasses import dataclass
import re
import unicodedata

from app.processing.filters import contains

# Specific role titles first, so e.g. Business Data Analyst is Data Analysis.
ROLE_TERMS = {
    "data_analysis": ["data analyst", "analyste data", "analyste de données",
                      "analyse de données", "business data analyst", "reporting analyst",
                      "analyste reporting", "data quality", "bi analyst", "analyste bi",
                      "business intelligence", "product analyst", "analytics analyst",
                      "data visualization", "dataviz", "chargé d'études statistiques",
                      "chargé d'études quantitatives", "social listening"],
    "advanced_ml": ["data scientist", "data science", "machine learning", "deep learning",
                    "ml engineer", "research scientist", "research engineer", "computer vision"],
    "ai_automation": ["ai integration", "integration ia", "integration d ia", "ai solutions engineer", "integration de l intelligence artificielle", "agents ia", "ai agents", "agentic ai", "prompt engineering", "automatisation ia", "ai automation", "automation engineer", "agentique", "ai agent",
                      "agent ia", "genai", "generative ai", "ia générative", "llm",
                      "prompt engineer", "ai engineer", "ingénieur ia", "consultant ia",
                      "ai consulting", "automatisation", "intelligence artificielle"],
    "data_engineering": ["data engineer", "data engineering", "analytics engineer",
                         "ingénieur data", "ingénieur données"],
    "qa": ["qa", "quality assurance", "test logiciel", "testeur", "test automation"],
    "software": ["software engineer", "software engineering", "software developer",
                 "backend", "back end", "full stack", "fullstack", "frontend", "front end",
                 "développeur", "développeuse", "developer", "ingénieur logiciel",
                 "product engineer", "développement web", "génie logiciel"],
    "business_analysis": ["business analyst", "business analysis", "analyste métier",
                          "operations analyst", "analyste opérations", "data consultant",
                          "consultant data", "digital transformation", "transformation digitale",
                          "transformation numérique", "product operations"],
    "other_technical": ["consultant it", "consultant informatique", "consultant technique",
                        "it consulting", "technical project manager", "interopérabilité",
                        "product manager", "strategy operations"],
}

# Explicit aliases. Match punctuation faithfully (C is not C++ or C#, SQL is not NoSQL).
SKILLS = {
    "Python": [r"python"], "pandas": [r"pandas"], "Matplotlib": [r"matplotlib"],
    "SQL": [r"sql"], "PostgreSQL": [r"postgresql", r"postgres"], "MySQL": [r"mysql"],
    "SQLite": [r"sqlite"], "NoSQL": [r"nosql"], "Firebase": [r"firebase"],
    "EDA": [r"eda", r"exploratory data analysis", r"analyse exploratoire"],
    "statistics": [r"statistics", r"statistiques?"], "data visualization": [r"data visuali[sz]ation", r"visualisation de donnees", r"dataviz"],
    "C": [r"(?-i:C)(?![+#])"], "C++": [r"c\s*\+\+"], "C#": [r"c\s*#"],
    "TypeScript": [r"typescript"], "JavaScript": [r"javascript"], "Java": [r"java"],
    "HTML": [r"html5?"], "CSS": [r"css3?"], "Fastify": [r"fastify"],
    "REST API": [r"rest(?:ful)?\s+apis?", r"apis?\s+rest(?:ful)?"], "Git": [r"git"],
    "GitHub": [r"github"], "GitLab": [r"gitlab"], "Docker": [r"docker"],
    "Docker Compose": [r"docker[ -]compose"], "Linux": [r"linux"], "Bash": [r"bash"],
    "LLM": [r"llms?", r"large language models?"], "PowerPoint": [r"power\s*point"],
    "Excel": [r"(?-i:Excel|EXCEL|excel)(?!\s+(?:at|in))"], "Next.js": [r"next\.?js"],
    "React": [r"react(?:\.js|js)?"], "Node.js": [r"node\.?js"],
    "Tableau": [r"(?-i:Tableau|TABLEAU)(?:\s+(?:Software|Desktop|Prep|Server|Cloud|Public))?(?!\s+(?:de|des|du|d['’]))", r"tableau\s+software"],
    "Power BI": [r"power\s*bi"], "Looker": [r"looker"],
    "linear regression": [r"linear regression", r"regression lineaire"],
    "logistic regression": [r"logistic regression", r"regression logistique"],
    "Prisma": [r"prisma"], "Kafka": [r"kafka"], "RabbitMQ": [r"rabbitmq"],
    "GCP": [r"gcp", r"google cloud(?: platform)?"], "AWS": [r"aws", r"amazon web services"],
    "Azure": [r"azure"], "Spark": [r"(?:apache\s+)?spark"], "PyTorch": [r"pytorch"],
    "TensorFlow": [r"tensorflow"], "scikit-learn": [r"scikit[- ]learn", r"sklearn"],
    "dbt": [r"dbt"], "Airflow": [r"airflow"], "DAX": [r"dax"], "SAS": [r"(?-i:SAS)"],
    "R": [r"(?-i:R)(?![&])"], "Kubernetes": [r"kubernetes", r"k8s"],
    "Snowflake": [r"snowflake"], "BigQuery": [r"bigquery"],
}


def folded(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(c))


def skill_mentions(text: str, custom: list[str]) -> list[str]:
    catalog = {**SKILLS}
    existing = {s.casefold() for s in catalog}
    for name in custom:
        if name.casefold() not in existing:
            catalog[name] = [re.escape(folded(name))]
    text = folded(text)
    return [name for name, patterns in catalog.items()
            if any(re.search(r"(?<![\w+#])(?:" + pat + r")(?![\w+#])", text, re.I)
                   for pat in patterns)]


def role_family(title: str) -> str | None:
    return next((family for family, terms in ROLE_TERMS.items() if contains(title, terms)), None)


@dataclass(frozen=True)
class Finding:
    kind: str
    evidence: str


DEGREE = re.compile(r"\bbac\s*\+\s*[2-8](?:\s*(?:a|à|ou|[-–])\s*(?:bac\s*\+\s*)?[2-8])?\b|\b(?:master(?:'s|’s)?(?:\s+(?:[12]|degree))?|m[12]|bachelor(?:'s|’s)?(?:\s+degree)?|licence|final[- ]year|derniere annee|fin d['’ ]etudes|ecole (?:d['’ ]ingenieurs?|de commerce))\b", re.I)


def degree_finding(title: str, desc: str) -> Finding:
    text = folded(title + ". " + desc)
    hits = list(dict.fromkeys(m.group() for m in DEGREE.finditer(text)))
    if not hits:
        return Finding("not_stated", "No recognized degree wording; eligibility not confirmed")
    return Finding("check_42", "; ".join(hits[:8]))


LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]
LANG = {"fr": r"(?:francais|french)", "en": r"(?:anglais|english)"}


def language_findings(desc: str, languages: dict) -> list[Finding]:
    text = folded(desc)
    results = []
    for key, pattern in LANG.items():
        # Restrict to nearby phrases, not isolated English/French mentions or long cross-sentence windows.
        levels = re.findall(r"\b" + pattern + r"\b[\s:()/-]*(?:(?:niveau|level|min(?:imum)?|required)\s*[: ]?\s*){0,3}([ABC][12])\b", text, re.I)
        levels += re.findall(r"\b([ABC][12])\s+(?:in\s+|en\s+)?" + pattern + r"\b", text, re.I)
        if levels:
            level = max((x.upper() for x in levels), key=LEVELS.index)
            current = languages.get(key)
            kind = "language_gap" if current and LEVELS.index(current) < LEVELS.index(level) else "language_check"
            results.append(Finding(kind, f"{key.upper()} {level} mentioned; profile {current or 'unknown'}; verify requirement"))
        elif re.search(r"\b" + pattern + r"\b[\s:()/-]*(?:courant|fluent|bilingue|native|professionnel|professional)\b|\b(?:fluent|native|bilingual)\s+(?:in\s+)?" + pattern + r"\b", text, re.I):
            results.append(Finding("language_check", f"{key.upper()}: fluency wording; confirm level"))
    return results


@dataclass(frozen=True)
class Pay:
    status: str
    evidence: str = ""


# Require an explicit EUR currency and month unit. Never convert net to gross.
AMOUNT = r"(?:\d{1,2}(?:[ .]\d{3})|\d{3,5})(?:[,.]\d{1,2})?"
MONTH = r"(?:/\s*mois|par mois|mensuel(?:le)?s?|/\s*month|per month|monthly)"
CURRENCY = r"(?:€|eur(?:os?)?)"
PAY_RE = re.compile(r"(?<![\w\d.,])(?P<lo>" + AMOUNT + r")(?:\s*" + CURRENCY +
                    r")?\s*(?:(?:a|à|[-–])\s*(?P<hi>" + AMOUNT + r")\s*)?(?P<currency>" + CURRENCY +
                    r")\s*(?P<basis>brut(?:s)?|net(?:s)?|gross)?\s*" + MONTH +
                    r"(?:\s*(?P<after>brut(?:s)?|net(?:s)?|gross))?\b", re.I)


def amount(value: str) -> float:
    v = value.replace(" ", "")
    if "." in v and len(v.rsplit(".", 1)[1]) == 3:
        v = v.replace(".", "")
    return float(v.replace(",", "."))


def pay_finding(desc: str, gross: int, net: int) -> Pay:
    text = folded(desc)
    matches = list(PAY_RE.finditer(text))
    if not matches:
        return Pay("unknown", "No explicit EUR/month amount detected")
    # Multiple amounts can represent different years/benefits. Never pick the highest.
    if len(matches) != 1:
        return Pay("unknown", "Multiple monthly amounts; inspect original description")
    m = matches[0]
    nearby = text[max(0, m.start()-65):m.start()]
    if re.search(r"\b(?:prime|bonus|ticket restaurant|transport|loyer|housing|budget|chiffre d.affaires)\b[^.!?;]{0,40}$", nearby, re.I):
        return Pay("unknown", "Monthly amount might describe benefits or budget, not pay")
    if not re.search(r"\b(?:gratification|remuneration|salaire|salary|compensation|stipend|paid|pay)\b[^.!?;]{0,45}$", nearby, re.I):
        return Pay("unknown", "Monthly amount without explicit compensation context")
    basis = (m.group("basis") or m.group("after") or "").lower()
    if m.group("basis") and m.group("after") and m.group("basis").lower() != m.group("after").lower():
        return Pay("unknown", m.group())
    if not basis:
        return Pay("basis_unknown", m.group())
    lo, hi = amount(m.group("lo")), amount(m.group("hi") or m.group("lo"))
    if hi < lo or lo < 100 or hi > 10000:
        return Pay("unknown", m.group())
    target = net if basis.startswith("net") else gross
    if hi < target:
        return Pay("below_target", m.group())
    if lo < target:
        return Pay("range_crosses_target", m.group())
    return Pay("at_target", m.group())
