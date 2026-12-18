"""Choose integration adapters from validated local configuration."""
import os

from app.collectors.adzuna import Adzuna
from app.collectors.ashby import Ashby
from app.collectors.base import JsonClient, Source
from app.collectors.greenhouse import Greenhouse
from app.collectors.lever import Lever
from app.config import Settings


def sources(settings: Settings, http: JsonClient, only: str | None = None, slug: str | None = None) -> list[Source]:
    result: list[Source] = []
    for board in settings.boards:
        if not board.enabled or (only is not None and board.provider != only) or (slug is not None and board.slug != slug):
            continue
        adapter = {"greenhouse": Greenhouse, "lever": Lever, "ashby": Ashby}[board.provider]
        result.append(adapter(board, http))
    if settings.adzuna.enabled and slug is None and only in (None, "adzuna"):
        result.append(Adzuna(settings.adzuna, http, os.getenv("ADZUNA_APP_ID", ""), os.getenv("ADZUNA_APP_KEY", "")))
    return result
