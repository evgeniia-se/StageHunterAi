"""Extract only grounded requirements. Compare with the private profile locally."""
from dataclasses import dataclass
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.matching.signals import folded, language_findings, skill_mentions


class Requirement(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    kind: Literal["skill", "education", "language", "agreement", "experience", "availability", "other"]
    priority: Literal["required", "preferred", "unclear"]
    term: str = Field(min_length=1, max_length=65)
    quote: str = Field(min_length=1, max_length=180)


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    requirements: list[Requirement] = Field(max_length=8)


def excerpt(job):
    """Bound the submitted text and strip common contact details and control codes."""
    raw = job["title"][:200] + "\n" + job["description"][:8000]
    raw = re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", raw)
    raw = re.sub(r"(?i)https?://\S+|www\.\S+|\S+@\S+", " [contact] ", raw)
    raw = re.sub(r"(?<!\d)(?:\+?\d[\s().-]*){9,15}(?!\d)", " [contact] ", raw)
    return " ".join(raw.split())[:6000]


def validate(raw, source):
    result = Extraction.model_validate_json(raw)
    seen = set()
    for item in result.requirements:
        if (item.quote not in source or item.term not in item.quote
                or "[contact]" in item.quote or item.term.casefold() in seen):
            raise ValueError("Invalid or duplicate requirement evidence")
        seen.add(item.term.casefold())
    return result


@dataclass(frozen=True)
class Comparison:
    quote: str
    priority: str
    note: str
    matched: bool = False


EXAMPLE = re.compile(
    r"\b(?:typiquement|par exemple|tels? que|telles? que|for example|such as|typically)\b|\be\.g\.",
    re.I,
)
EQUIVALENT = re.compile(
    r"\b(?:ou|or)\s+(?:(?:un|une|an?|another|tout|autre|outil|logiciel|technologie|"
    r"tout autre|tout outil)\s+){0,4}(?:equivalents?|equivalentes?|similar|similaire|comparable)\b",
    re.I,
)


CLAUSE_BREAK = re.compile(r"[;!?]|\.\s|,\s|\b(?:but|mais|whereas|tandis que)\b", re.I)
MANDATORY = re.compile(
    r"\b(?:must|required|mandatory|essential|prerequisites?|requirements?|"
    r"obligatoires?|indispensables?|requis(?:es?)?|exige(?:e|es|s)?|imperati(?:f|ve)s?|"
    r"prerequis|vous devez|tu dois)\b", re.I,
)
NEGATED = re.compile(r"\b(?:not|no|never|without|optional|non|pas|sans|aucune?|optionnel\w*)\b", re.I)
BONUS = re.compile(
    r"\b(?:un plus|atout|souhaite\w*|apprecie\w*|idealement|bonus|asset|"
    r"preferred|preferably|nice to have|advantage|desirable)\b", re.I,
)


def priority_for(item):
    """Treat the model's priority as a suggestion, including for cached quotes."""
    before, _, after = item.quote.partition(item.term)
    if item.kind == "skill":
        prefix = folded(before).rsplit(";", 1)[-1]
        suffix = re.split(r"[;)]|\.\s|\b(?:bac|master|bachelor|degree)\b", folded(after),
                          maxsplit=1, flags=re.I)[0]
        if EXAMPLE.search(prefix) or EQUIVALENT.search(suffix):
            return "example"

    # A requirement in a neighboring clause may refer to a different skill.
    left = CLAUSE_BREAK.split(folded(before))[-1]
    right = CLAUSE_BREAK.split(folded(after), maxsplit=1)[0]
    clause = left + folded(item.term) + right
    if item.priority == "preferred" and (NEGATED.search(clause) or not BONUS.search(clause)):
        return "unclear"
    if item.priority != "required":
        return item.priority
    if NEGATED.search(clause):
        return "unclear"
    if BONUS.search(clause):
        return "preferred"
    if MANDATORY.search(clause):
        return "required"
    if item.kind == "skill" and re.search(r"\b(?:maitrise (?:de|du|des)|proficiency in)\s+$", left, re.I):
        return "required"
    if item.kind == "education" and re.search(r"\bprofil recherche\b.*\betudiant", clause, re.I):
        return "required"
    return "unclear"


def compare(item, profile):
    def finding(note, matched=False):
        return Comparison(item.quote, priority_for(item), note, matched)

    if item.kind == "skill":
        names = profile.skills + profile.learning
        skills = skill_mentions(item.term, names)
        in_quote = skill_mentions(item.quote, names)
        if len(skills) == 1 and skills[0] in in_quote:
            skill = skills[0]
            key = skill.casefold()
            if key in {s.casefold() for s in profile.skills}:
                return finding(f"В профиле · {skill}", True)
            if key in {s.casefold() for s in profile.learning}:
                return finding(f"Изучаешь · {skill}")
        return finding("В профиле не подтверждено · " + item.term)
    if item.kind == "education":
        return finding("Уточни, подходит ли " + (profile.school[:60] or "твоё образование"))
    if item.kind == "agreement":
        return finding({"confirmed": "В профиле подтверждена convention de stage",
                        "unavailable": "По профилю нет convention de stage",
                        "to_confirm": "Уточни возможность convention de stage"}[profile.internship_agreement],
                       profile.internship_agreement == "confirmed")
    if item.kind == "language":
        term = folded(item.term).casefold()
        language = {"english": "en", "anglais": "en", "francais": "fr", "french": "fr"}.get(term)
        relevant = {k: v for k, v in profile.languages.items() if not language or k == language}
        found = language_findings(item.quote, relevant)
        levels = ", ".join(f"{k.upper()} {v}" for k, v in relevant.items())
        if any(f.kind == "language_gap" for f in found):
            return finding("Возможен разрыв в уровне языка · в профиле " + (levels or "нет данных"))
        return finding("Сверь язык с профилем · " + (levels or "нет данных"))
    if item.kind == "experience":
        return finding("Уточни, нужен ли опыт работы")
    if item.kind == "availability":
        return finding("Сверь даты и длительность")
    return finding("Уточни условие · " + item.term)


def comparisons(result, profile):
    order = {"required": 0, "unclear": 1, "preferred": 2, "example": 3}
    return sorted((compare(r, profile) for r in result.requirements),
                  key=lambda r: (order[r.priority], r.matched))


def summary(result, profile):
    items = comparisons(result, profile)
    if not items:
        return "ИИ · явных требований не выделено"
    checks = sum(i.priority == "required" and not i.matched for i in items)
    matched = sum(i.matched for i in items)
    return f"ИИ · совпадений {matched} из {len(items)} · обязательных для проверки {checks}"


def details(result, profile):
    labels = {"required": "Обязательные требования", "preferred": "Будет плюсом",
              "unclear": "Важность не указана", "example": "Примеры или взаимозаменяемые инструменты"}
    lines = [summary(result, profile), "По фрагменту вакансии. Сверь с оригиналом."]
    previous = None
    for item in comparisons(result, profile):
        if previous != item.priority:
            lines.append("\n" + labels[item.priority])
            previous = item.priority
        marker = "✓" if item.matched else "?"
        lines.append(f"{marker} {item.note}\n«{item.quote}»")
    return "\n".join(lines)
