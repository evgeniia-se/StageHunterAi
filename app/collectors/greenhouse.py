"""Greenhouse Job Board API: one public employer board at a time."""
from app.collectors.base import JsonClient, SourceError
from app.config import Board
from app.models import Collection, Posting
from app.processing.normalizer import plain_text


class Greenhouse:
    provider = "greenhouse"

    def __init__(self, board: Board, http: JsonClient):
        self.board = board
        self.scope = board.scope
        self.http = http

    def collect(self) -> Collection:
        result = Collection(complete=True)
        try:
            payload = self.http.get(
                f"https://boards-api.greenhouse.io/v1/boards/{self.board.slug}/jobs",
                {"content": "true"},
            )
            if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
                raise SourceError("Unexpected Greenhouse response shape")
            records = payload["jobs"]
            meta = payload.get("meta")
            if not isinstance(meta, dict) or meta.get("total") != len(records):
                result.fail("Board completeness could not be verified")
        except SourceError as exc:
            result.fail(str(exc))
            return result
        for item in records:
            try:
                if not isinstance(item, dict) or item.get("id") is None:
                    raise ValueError("Missing id")
                result.add(Posting(
                    provider=self.provider, scope=self.scope, external_id=str(item["id"]),
                    title=plain_text(item["title"]), company=self.board.company,
                    location=(item.get("location") or {}).get("name") or "",
                    description=plain_text(item.get("content")),
                    description_complete=bool(item.get("content")),
                    url=item["absolute_url"], updated_at=item.get("updated_at"),
                    # updated_at is NOT the date of publication.
                ))
            except (ValueError, TypeError, KeyError, AttributeError):
                result.reject("Invalid Greenhouse record")
        return result
