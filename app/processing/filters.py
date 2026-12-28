"""Explainable bilingual screening; deliberately leaves ambiguous cases for review."""
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from app.config import Search
from app.processing.normalizer import normalized_words


@dataclass(frozen=True)
class Decision:
    status: Literal["match", "review", "exclude"]
    reason: str


INTERNSHIP = ["stage", "stagiaire", "intern", "internship", "trainee", "placement", "praktikum", "stages"]
APPRENTICESHIP = ["alternance", "alternant", "alternante", "apprenticeship", "apprentice", "contrat d apprentissage", "apprentissage"]
PERMANENT = ["CDI", "CDD", "permanent", "fixed term contract", "graduate program"]
# These phrases describe a role, unlike isolated technology buzzwords.
STRONG_ROLES = [
    "ai integration", "integration ia", "integration d ia", "ai solutions engineer", "agents ia", "ai agents", "agentic ai",
    "software engineer", "software engineering", "software developer", "backend", "back end",
    "full stack", "fullstack", "frontend", "front end", "développeur", "développeuse", "developer",
    "ingénieur logiciel", "product engineer", "data analyst", "analyste data", "analyste de données", "analyse de données", "science des données", "data scientist",
    "data engineer", "data engineering", "data consultant", "consultant data", "business data analyst",
    "business analyst", "business analysis", "analyste métier", "business intelligence", "bi analyst",
    "analyste bi", "analytics engineer", "analytics analyst", "ai engineer", "ingénieur ia",
    "ingénieure ia", "machine learning", "ai automation", "automatisation", "automation engineer",
    "consultant ia", "consultant ai", "ai advisory", "consultant informatique", "consultant it",
    "it consulting", "consultant technique", "consultant interopérabilité", "quality assurance",
    "qa", "test logiciel", "testeur", "test automation", "technical project manager",
    "product manager", "product operations", "strategy operations analyst", "operations analyst",
    "strategy operations", "analyste opérations", "business scientist", "data science",
    "prompt engineer", "prompt engineering", "ai agent", "agentique", "llm engineer",
    "reporting analyst", "analyste reporting", "data quality", "product analyst", "dataviz",
    "chargé d’études quantitatives", "chargé d’études statistiques", "social listening",
    "digital transformation", "transformation digitale", "transformation numérique", "genai", "ia générative",
]
# A technical keyword in a nontechnical job is not enough for a positive match.
NONTECH_FUNCTIONS = [
    "communication", "marketing", "seo", "social media", "community manager", "événementiel",
    "events", "sales", "business development", "commercial", "recrutement", "talent acquisition",
    "human resources", "ressources humaines", "juriste", "legal", "finance", "financial analyst",
    "comptabilité", "contrôle de gestion", "customer success", "service client", "brand", "pr",
]


@lru_cache(maxsize=512)
def _term(value: str) -> str:
    return normalized_words(value)


def contains(text: str, terms: list[str]) -> bool:
    padded = f" {normalized_words(text)} "
    return any(f" {phrase} " in padded for term in terms if (phrase := _term(term)))


def local_location(location: str, search: Search) -> bool:
    # Paris is not always France. Remove clear foreign Paris labels, preserving any other locations.
    location = re.sub(r"\bparis\s*[,]?\s*(?:texas|tx|ontario|ky|kentucky)\b", "", location, flags=re.I)
    return contains(location, search.locations) or bool(re.search(r"\b(?:75|77|78|91|92|93|94|95)\d{3}\b", location))


def screen(title: str, contract_hint: str, location: str, search: Search, description: str = "") -> Decision:
    title_intern = contains(title, INTERNSHIP)
    title_other = contains(title, APPRENTICESHIP + PERMANENT)
    hint_intern = contains(contract_hint, INTERNSHIP)
    hint_other = contains(contract_hint, APPRENTICESHIP + PERMANENT)
    # Providers sometimes categorize apprenticeships as Intern. The explicit title wins.
    if title_other and not title_intern:
        return Decision("exclude", "Title specifies a different contract type")
    if hint_other and not title_intern and not hint_intern:
        return Decision("exclude", "Different contract type")
    if title_other or (hint_other and (title_intern or hint_intern)):
        return Decision("review", "Mixed contract signals")
    internship = title_intern or hint_intern
    # Preserve user-customized v0.0.1 keyword lists while supporting common bilingual variants.
    terms = list(search.roles)
    configured_terms = {_term(term) for term in search.roles}
    for base, aliases in {
        "data": ["données", "analyse de données"],
        "software": ["logiciel", "génie logiciel"],
        "ai": ["intelligence artificielle", "ia"],
        "ia": ["intelligence artificielle", "ai"],
    }.items():
        if base in configured_terms:
            terms.extend(aliases)
    configured_role = contains(title, terms)
    strong = contains(title, STRONG_ROLES)
    # Explicit nontechnical functions can contain AI/data merely as a department or tool.
    if contains(title, NONTECH_FUNCTIONS) and not strong:
        return Decision("review" if internship and configured_role else "exclude",
                        "Nontechnical function; technology keyword alone is insufficient")
    if not configured_role:
        if internship and contains(description, STRONG_ROLES):
            return Decision("review", "Technical signals appear in description, not title")
        return Decision("exclude", "No configured role keyword in title")
    if not internship:
        return Decision("review", "Internship not confirmed by title or contract field")
    if not local_location(location, search):
        return Decision("review", "Location outside or not recognized in configured area")
    if not strong:
        return Decision("review", "Broad role keyword; actual responsibilities need review")
    return Decision("match", "Internship, specific target role and location matched")


def education_hint(title: str, description: str = "") -> str | None:
    """Surface evidence only; never infer degree equivalence or reject a candidate."""
    if contains(title, ["stage de fin d études", "stage de fin d étude", "end of studies internship", "final year internship"]):
        return "End-of-studies internship: check École 42 acceptance"
    # Mention must not be interpreted as a hard requirement without semantic analysis.
    if re.search(r"\bbac\s*\+\s*[345]\b|\bmaster\s*(?:[12]|’s|'s|degree)\b|\bfinal[- ]year\b", description, re.I):
        return "Degree/final-year wording appears in description: confirm eligibility"
    return None
