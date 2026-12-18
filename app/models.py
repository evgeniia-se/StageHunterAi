"""A provider-independent representation of a job and its collection result."""
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

Provider = Literal["greenhouse", "lever", "ashby", "adzuna"]
Freshness = Literal["active", "unknown", "closed"]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Posting(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    provider: Provider
    scope: str = Field(min_length=1)
    external_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    company: str = Field(min_length=1)
    location: str = ""
    contract_hint: str = ""
    description: str = ""
    description_complete: bool = False
    url: str
    published_at: datetime | None = None
    updated_at: datetime | None = None

    @field_validator("url")
    @classmethod
    def valid_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("https", "http") or not parts.hostname or parts.username or parts.password:
            raise ValueError("Invalid public job URL")
        return value

    @field_validator("published_at", "updated_at")
    @classmethod
    def aware_timestamp(cls, value: datetime | None) -> datetime | None:
        if value is not None:
            if value.tzinfo is None:
                raise ValueError("Timestamp must include a timezone")
            return value.astimezone(timezone.utc)
        return value

    @property
    def authoritative(self) -> bool:
        return self.provider in ("greenhouse", "lever", "ashby")


class Collection:
    """A partial result is safe to store but never evidence that jobs disappeared."""

    def __init__(self, complete: bool = False):
        self.postings: list[Posting] = []
        self.complete = complete
        self.errors: list[str] = []
        self.skipped = 0
        self._seen: set[str] = set()

    def add(self, posting: Posting) -> None:
        if posting.external_id in self._seen:
            self.reject("Duplicate ID within feed")
            return
        self._seen.add(posting.external_id)
        self.postings.append(posting)

    def reject(self, reason: str) -> None:
        self.skipped += 1
        self.complete = False
        if reason not in self.errors:
            self.errors.append(reason)

    def fail(self, reason: str) -> None:
        self.complete = False
        if reason not in self.errors:
            self.errors.append(reason)

    @property
    def status(self) -> str:
        if not self.errors:
            return "success"
        return "partial" if self.postings else "failed"
