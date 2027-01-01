"""Compose a vacancy-specific French CV from a private set of project descriptions."""
import hashlib
import json
import re

from app.matching.signals import folded, skill_mentions


def signature(text):
    return hashlib.sha256(text.encode()).hexdigest()


def clean(value):
    return re.sub(r"\s+", " ", re.sub(r"[^\w +&/.,'’()-]", " ", value)).strip()


def tailor(text, job, profile):
    if not profile.is_file():
        return None
    data = json.loads(profile.read_text())
    if data["source"] != signature(text):
        return None
    title = clean(job["title"])
    company = clean(job["company"])
    if not title or not company or len(company) > 60:
        return None
    body = folded(job.get("description") or "").lower()
    # Ignore company boilerplate before the first responsibilities section.
    start = re.search(r"en tant que stagiaire|tes missions|vos missions|what you.ll do|your role", body)
    if start:
        body = body[start.start():]
    body = body[:6500]
    role = folded(title).lower()
    skills = set(skill_mentions(title + " " + body, []))

    def score(entry):
        return sum(8 * bool(re.search(pattern, role)) + bool(re.search(pattern, body))
                   for pattern in entry["patterns"])

    def relevance(theme):
        return score(theme) + 20 * any(re.search(p, role) for p in theme.get("specialty", []))

    focus = max(data["themes"], key=relevance)
    if not score(focus):
        return None
    label = re.split(r"\s+[-–|·]\s+(?:Paris|H/F|F/H|France)", title, flags=re.I)[0]
    if not re.search(r"\b(stage|internship|intern)\b", label, re.I):
        label = "Stage · " + label
    lines = text.splitlines()
    lines[data["title"]] = "**" + label[:95] + " · " + company + "**"
    intro = focus["intro"]
    for variant in focus.get("contexts", []):
        if re.search(variant["when"], body):
            intro = variant["intro"]
            break
    lines[data["intro"]] = intro.replace("{company}", company)
    projects = []
    for project in data["projects"]:
        variant = max(project["variants"], key=score)
        content = variant["text"] if score(variant) else project["default"]
        overlap = skills.intersection(skill_mentions(content, []))
        weight = len(overlap) + 4 * (project["id"] == focus["lead"])
        projects.append((weight, content))
    projects.sort(key=lambda pair: -pair[0])
    groups = data["groups"]
    ranked = sorted(groups, key=lambda group: -len(skills.intersection(skill_mentions(group, []))))
    sections = ["## PROJETS", *(p[1] for p in projects), "## COMPÉTENCES", "\n".join(ranked)]
    lines[data["start"]:data["end"]] = ["\n\n".join(sections), ""]
    return "\n".join(lines) + "\n", focus["name"]
