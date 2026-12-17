"""Choose integration adapters from validated local configuration."""
import os

from app.collectors.adzuna import Adzuna
from app.collectors.base import JsonClient, Source
from app.collectors.greenhouse import Greenhouse
from app.collectors.lever import Lever
from app.config import Settings


def sources(settings: Settings, http: JsonClient, only: str | None = None) -> list[Source]:
    result: list[Source] = []
    for board in settings.boards:
        if only is not None and board.provider != only:
            continue
        adapter = Greenhouse if board.provider == "greenhouse" else Lever
        result.append(adapter(board, http))
    if settings.adzuna.enabled and only in (None, "adzuna"):
        result.append(Adzuna(settings.adzuna, http, os.getenv("ADZUNA_APP_ID", ""), os.getenv("ADZUNA_APP_KEY", "")))
    return result
