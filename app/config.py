"""Load and validate settings; private configuration is never required in demo."""
from pathlib import Path
import tomllib
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Board(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["greenhouse", "lever", "ashby"]
    slug: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    company: str = Field(min_length=1)
    career_url: str = ""
    region: Literal["global", "eu"] = "global"
    enabled: bool = True
    impact: str = ""

    @property
    def scope(self) -> str:
        return f"{self.region}:{self.slug}" if self.provider == "lever" else self.slug


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid")
    locations: list[str] = Field(min_length=1)
    roles: list[str] = Field(min_length=1)


class Adzuna(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    where: str = Field(default="Île-de-France", min_length=1)
    what: str = Field(default="stage", min_length=1)
    pages: int = Field(default=2, ge=1, le=10)
    results_per_page: int = Field(default=50, ge=1, le=50)
    extra_queries: list[str] = Field(default_factory=list, max_length=9)
    max_pages_per_run: int = Field(default=10, ge=1, le=30)

    @property
    def queries(self) -> list[str]:
        return list(dict.fromkeys(q.strip() for q in [self.what, *self.extra_queries]))

    @model_validator(mode="after")
    def bounded_queries(self):
        if any(not q for q in self.queries) or not self.where.strip():
            raise ValueError("Blank Adzuna query or location")
        if len(self.queries) * self.pages > self.max_pages_per_run:
            raise ValueError("Adzuna queries times pages exceed max_pages_per_run")
        return self


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    database_path: Path = Path("data/stagehunter.db")
    search: Search
    boards: list[Board] = Field(default_factory=list)
    adzuna: Adzuna = Field(default_factory=Adzuna)
    # A default registry is merged with the user's existing search.local.toml.
    include_registry: bool = True

    @model_validator(mode="after")
    def unique_boards(self):
        identities = [(b.provider, b.scope) for b in self.boards]
        if len(identities) != len(set(identities)):
            raise ValueError("Duplicate employer board in config")
        if any(not t.strip() for t in self.search.roles + self.search.locations):
            raise ValueError("Blank search terms are not supported")
        return self


def load_settings(path: Path) -> Settings:
    with path.open("rb") as file:
        settings = Settings.model_validate(tomllib.load(file))
    # Keep the five original employer boards and user overrides intact.
    registry_path = Path("config/employers.toml")
    if settings.include_registry:
        with registry_path.open("rb") as file:
            registry_data = tomllib.load(file)
        registry = [Board.model_validate(row) for row in registry_data["boards"]]
        keys = [(b.provider, b.scope) for b in registry]
        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate employer board in registry")
        by_key = {(b.provider, b.scope): b for b in registry}
        # Explicit local board configuration, including disabled boards, wins.
        by_key.update({(b.provider, b.scope): b for b in settings.boards})
        # Keep original configured ordering, then append newly registered boards.
        settings.boards = [by_key.pop((b.provider, b.scope)) for b in settings.boards] + list(by_key.values())
    return settings
