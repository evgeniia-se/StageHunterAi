"""Cheap, explainable screening. Not an education/eligibility decision."""
import re
from dataclasses import dataclass
from typing import Literal

from app.config import Search
from app.processing.normalizer import normalized_words


@dataclass(frozen=True)
class Decision:
    status: Literal["match", "review", "exclude"]
    reason: str


def contains(text: str, terms: list[str]) -> bool:
    padded = f" {normalized_words(text)} "
    return any(f" {normalized_words(term)} " in padded for term in terms)


def screen(title: str, contract_hint: str, location: str, search: Search) -> Decision:
    contract = f"{title} {contract_hint}"
    internship = contains(contract, ["stage", "stagiaire", "intern", "internship", "trainee", "placement", "praktikum", "stages"])
    incompatible = contains(contract, ["alternance", "alternant", "apprenticeship", "apprentice", "contrat d apprentissage", "CDI", "CDD", "permanent"])
    if incompatible and not internship:
        return Decision("exclude", "Different contract type")
    if not contains(title, search.roles):
        return Decision("exclude", "No configured role keyword in title")
    local = contains(location, search.locations) or bool(re.search(r"\b(?:75|77|78|91|92|93|94|95)\d{3}\b", location))
    if not internship:
        return Decision("review", "Internship not confirmed by title or contract field")
    if incompatible:
        return Decision("review", "Mixed contract signals")
    if not local:
        return Decision("review", "Location outside or not recognized in configured area")
    return Decision("match", "Internship, target role and location matched")
