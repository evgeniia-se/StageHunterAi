"""Load and validate settings; private configuration is never required in demo."""
from pathlib import Path
import tomllib
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Board(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["greenhouse", "lever"]
    slug: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    company: str = Field(min_length=1)
    career_url: str = ""
    region: Literal["global", "eu"] = "global"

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


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    database_path: Path = Path("data/stagehunter.db")
    search: Search
    boards: list[Board] = Field(default_factory=list)
    adzuna: Adzuna = Field(default_factory=Adzuna)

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
        return Settings.model_validate(tomllib.load(file))
