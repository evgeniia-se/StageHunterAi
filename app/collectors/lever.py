"""Lever Postings API (global or EU): exhaust bounded pages before closure checks."""
from app.collectors.base import JsonClient, SourceError
from app.config import Board
from app.models import Collection, Posting
from app.processing.normalizer import plain_text


class Lever:
    provider = "lever"

    def __init__(self, board: Board, http: JsonClient, *, page_size: int = 100, max_pages: int = 10):
        self.board = board
        self.scope = board.scope
        self.http = http
        self.page_size = page_size
        self.max_pages = max_pages

    def collect(self) -> Collection:
        result = Collection(complete=True)
        host = "api.eu.lever.co" if self.board.region == "eu" else "api.lever.co"
        for page in range(self.max_pages):
            try:
                records = self.http.get(
                    f"https://{host}/v0/postings/{self.board.slug}",
                    {"mode": "json", "skip": page * self.page_size, "limit": self.page_size},
                )
                if not isinstance(records, list) or len(records) > self.page_size:
                    raise SourceError("Unexpected Lever response shape or page size")
            except SourceError as exc:
                result.fail(str(exc))
                return result
            for item in records:
                try:
                    if not isinstance(item, dict) or not item.get("id"):
                        raise ValueError("Missing id")
                    categories = item.get("categories") or {}
                    locations = categories.get("allLocations") or []
                    if not isinstance(locations, list):
                        locations = []
                    location = "; ".join(dict.fromkeys([x for x in [categories.get("location"), *locations] if isinstance(x, str) and x]))
                    sections = [
                        item.get("descriptionPlain") or plain_text(item.get("description")),
                        *[(section.get("text", "") + " " + plain_text(section.get("content"))) for section in (item.get("lists") or [])],
                        item.get("additionalPlain") or plain_text(item.get("additional")),
                    ]
                    description = "\n".join(s for s in sections if s)
                    result.add(Posting(
                        provider=self.provider, scope=self.scope, external_id=str(item["id"]),
                        title=plain_text(item["text"]), company=self.board.company,
                        location=location, contract_hint=categories.get("commitment") or "",
                        description=description, description_complete=bool(description),
                        url=item["hostedUrl"], published_at=item.get("createdAt"),
                    ))
                except (ValueError, TypeError, KeyError, AttributeError):
                    result.reject("Invalid Lever record")
            if len(records) < self.page_size:
                return result
            # Repeated pages suggest broken pagination. Never infer closure.
            if result.skipped:
                return result
        result.fail("Lever pagination cap reached")
        return result
