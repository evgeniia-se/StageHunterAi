"""Deterministic, side-effect-free ranking over saved job records."""
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from app.config import Search
from app.matching.profile import Profile
from app.matching.signals import degree_finding, language_findings, pay_finding, role_family, skill_mentions
from app.processing.filters import contains, local_location, screen, INTERNSHIP, APPRENTICESHIP, PERMANENT

RULE_VERSION = "0.0.7"


@dataclass(frozen=True)
class Ranked:
    id: int
    title: str
    company: str
    location: str
    url: str
    provider: str
    source_status: str
    published_at: str | None
    last_seen_at: str | None
    view: str
    role: str | None
    score: int
    components: dict[str, int]
    reasons: list[str]
    matched_skills: list[str]
    learning_skills: list[str]
    undocumented_skills: list[str]
    education: dict
    languages: list[dict]
    pay: dict
    description_complete: bool
    impact: str
    internship_signal: bool
    date_kind: str
    rule_version: str = RULE_VERSION

    def to_dict(self):
        return asdict(self)


def age_days(value: str | None, now: datetime) -> float | None:
    try:
        dt = datetime.fromisoformat(value) if value else None
        if dt is None or dt.tzinfo is None or dt > now:
            return None
        return (now - dt).total_seconds() / 86400
    except (ValueError, TypeError):
        return None


def internship_signal(job: dict) -> bool:
    return contains(job["title"], INTERNSHIP) or contains(job.get("contract_hint", ""), INTERNSHIP)


def assess(job: dict, search: Search, profile: Profile, *, now: datetime,
           impact: str = "") -> Ranked:
    if now.tzinfo is None:
        raise ValueError("Ranking clock must be timezone aware")
    title, desc = job["title"], job.get("description", "")
    loc, contract = job.get("location", ""), job.get("contract_hint", "")
    decision = screen(title, contract, loc, search, desc)
    family = role_family(title)
    reasons = [decision.reason]
    view = {"match": "shortlist", "review": "review", "exclude": "excluded"}[decision.status]
    if decision.reason == "No configured role keyword in title" and family:
        view = "review"
        reasons.append("Recognized role; check configured search keywords")
    local = local_location(loc, search)
    # Country names like "Paris, Texas" are handled by local_location. An explicit
    # foreign location isn't automatically a rejection: multi-location jobs exist.
    internship = internship_signal(job)
    explicit_other = contains(title, APPRENTICESHIP + PERMANENT) and not contains(title, INTERNSHIP)
    if explicit_other or job["status"] == "closed":
        view = "excluded"
        reasons.append("Explicit non-internship contract or closed source record")
    if view == "shortlist" and (not family or not local or not internship):
        view = "review"
        reasons.append("Role family, internship or location not sufficiently clear")

    if family in profile.priority_roles:
        role_points = 35
    elif family in profile.secondary_roles:
        role_points = 27
    elif family:
        role_points = 13
    else:
        role_points = 8

    mentions = skill_mentions(desc, profile.skills + profile.learning)
    known = {x.casefold() for x in profile.skills}
    learning = {x.casefold() for x in profile.learning}
    matched = [x for x in mentions if x.casefold() in known]
    partial = [x for x in mentions if x.casefold() in learning]
    gaps = [x for x in mentions if x.casefold() not in known | learning]
    # Unknown skills are not assumed mandatory, and missing job text is not
    # treated as a perfect match. Limit influence of a long technology list.
    skill_points = round(25 * (len(matched) + 0.5*len(partial)) / len(mentions)) if mentions else 10
    if not job.get("description_complete"):
        reasons.append("Description partial/unavailable; skills and eligibility evidence incomplete")
        skill_points = min(skill_points, 15)
    if not mentions:
        reasons.append("No recognized skills mentioned; fit not evidenced")
    if not job.get("description_complete") and view == "shortlist":
        view = "review"
    senior = contains(title, ["senior", "sr", "staff", "principal", "lead", "head of", "director"])
    if senior:
        if not internship:
            view = "excluded"
            reasons.append("Senior role without an internship signal")
        elif view == "shortlist":
            view = "review"
            reasons.append("Seniority conflicts with internship signal")
    if family == "ai_automation" and contains(desc, ["deep learning", "training neural networks",
                                                      "entrainement de modeles", "machine learning research"]):
        reasons.append("Advanced ML wording; check whether this is core work")
        if view == "shortlist":
            view = "review"
    degree = degree_finding(title, desc)
    edu_points = 7 if degree.kind == "not_stated" else 3
    if degree.kind != "not_stated":
        reasons.append("Degree wording needs manual École 42 eligibility check")
    if profile.internship_agreement != "confirmed":
        reasons.append("Internship agreement availability: " + profile.internship_agreement)
        if profile.internship_agreement == "unavailable" and view == "shortlist":
            view = "review"
    if profile.degree_equivalence:
        reasons.append("Profile degree equivalence is user-declared; not automatically interpreted")
    languages = language_findings(desc, profile.languages)
    lang_gap = any(x.kind == "language_gap" for x in languages)
    if lang_gap:
        reasons.append("Language level above documented profile; verify actual mandatory level")
        if view == "shortlist":
            view = "review"
    seen_age = age_days(job.get("last_seen_at"), now)
    published_age = age_days(job.get("published_at"), now)
    date_kind = "created" if job["provider"] == "lever" else "published"
    if published_age is not None and published_age > 90:
        reasons.append("Source date over 90 days old; verify current intake and start date")
    if date_kind == "created":
        published_age = None  # Lever createdAt is not proof of publication.
    active_recent = job["status"] == "active" and seen_age is not None and seen_age <= profile.max_days_since_seen
    if not active_recent:
        reasons.append("Open status not recently confirmed by employer feed")
        if view == "shortlist":
            view = "review"
    freshness_points = (5 if active_recent else 1) + (5 if published_age is not None and published_age <= 3 else 3 if published_age is not None and published_age <= 7 else 0)
    pay = pay_finding(desc, profile.monthly_gross_target_eur, profile.monthly_net_target_eur)
    if pay.status == "below_target":
        reasons.append("Explicit monthly pay below configured target")
        if view == "shortlist":
            view = "reserve"
    elif pay.status in ("unknown", "basis_unknown", "range_crosses_target"):
        reasons.append("Compensation uncertain or not directly comparable")
    if family == "advanced_ml" or (family and family not in profile.priority_roles + profile.secondary_roles):
        reasons.append("Role outside main/secondary priorities")
        if view == "shortlist":
            view = "reserve"
    components = {"role": role_points, "skills": skill_points,
                  "location": 10 if local else 2, "education": edu_points,
                  "language": 2 if lang_gap else 5, "freshness": freshness_points,
                  "pay": 5 if pay.status == "at_target" else 0 if pay.status == "below_target" else 2,
                  "impact": 3 if impact else 0}
    # Maximum 100: 35+25+10+7+5+10+5+3.
    return Ranked(job["id"], title, job["company"], loc, job["url"], job["provider"],
                  job["status"], job.get("published_at"), job.get("last_seen_at"),
                  view, family, sum(components.values()), components, reasons,
                  matched, partial, gaps, asdict(degree), [asdict(x) for x in languages],
                  asdict(pay), bool(job.get("description_complete")), impact, internship, date_kind)


def rank_jobs(jobs: list[dict], search: Search, profile: Profile, *,
              now: datetime | None = None, impact_for=None) -> list[Ranked]:
    now = now or datetime.now(timezone.utc)
    ranked = [assess(j, search, profile, now=now,
                     impact=impact_for(j) if impact_for else "") for j in jobs]
    order = {"shortlist": 0, "review": 1, "reserve": 2, "excluded": 3}
    def sort_key(row: Ranked):
        age = age_days(row.published_at, now)
        return (order[row.view], not row.internship_signal, -row.score,
                age if age is not None else float("inf"), row.id)

    return sorted(ranked, key=sort_key)
