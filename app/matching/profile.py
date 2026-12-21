"""Local, validated candidate settings; no personal identifiers or remote calls."""
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Role = Literal["data_analysis", "software", "ai_automation", "business_analysis",
               "qa", "data_engineering", "advanced_ml", "other_technical"]
Level = Literal["A1", "A2", "B1", "B2", "C1", "C2"]


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    school: str = "École 42 Paris"
    common_core_completed: bool = True
    degree_equivalence: str | None = None
    internship_agreement: Literal["confirmed", "to_confirm", "unavailable"] = "to_confirm"
    skills: list[str] = Field(min_length=1)
    learning: list[str] = Field(default_factory=list)
    languages: dict[Literal["fr", "en"], Level]
    priority_roles: list[Role] = Field(min_length=1)
    secondary_roles: list[Role] = Field(default_factory=list)
    monthly_gross_target_eur: int = Field(default=1800, ge=0)
    monthly_net_target_eur: int = Field(default=1400, ge=0)
    max_days_since_seen: int = Field(default=7, ge=1, le=90)

    @model_validator(mode="after")
    def check_uniqueness(self):
        names = [s.casefold().strip() for s in self.skills + self.learning]
        if any(not s for s in names) or len(names) != len(set(names)):
            raise ValueError("Skill names must be nonempty and unique across skills and learning")
        roles = self.priority_roles + self.secondary_roles
        if len(roles) != len(set(roles)):
            raise ValueError("Role priorities must be unique")
        return self


def load_profile(path: Path | None = None) -> Profile:
    if path is None:
        local = Path("config/candidate.local.json")
        path = local if local.exists() else Path("config/matching.example.json")
    return Profile.model_validate(json.loads(path.read_text(encoding="utf-8")))
