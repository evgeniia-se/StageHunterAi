"""Configured mission-area preferences, not proof of actual role impact."""
from app.config import Settings
from app.processing.filters import contains


def impact_label(job: dict, settings: Settings) -> str:
    for board in settings.boards:
        if (board.provider, board.scope) == (job["provider"], job["scope"]) and board.impact:
            return board.impact
    # Theodo advertises multiple business lines; tag only explicit project-sector signals.
    if job["company"].casefold() == "theodo":
        if contains(job["title"], ["GovTech", "secteur public"]):
            return "Public-interest technology (title)"
        if contains(job["title"], ["HealthTech", "santé"]):
            return "Healthcare technology (title)"
    return ""
