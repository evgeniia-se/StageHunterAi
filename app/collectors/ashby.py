"""Ashby's public, employer-scoped job board API, version 1."""
import re
from urllib.parse import urlsplit

from app.collectors.base import JsonClient, SourceError
from app.config import Board
from app.models import Collection, Posting
from app.processing.normalizer import plain_text

JOB_PATH = re.compile(
    r"/([^/]+)/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})/?"
)


def _address_label(address: object) -> str:
    if not isinstance(address, dict):
        return ""
    address = address.get("postalAddress", address)
    if not isinstance(address, dict):
        return ""
    return ", ".join(v for field in ("addressLocality", "addressRegion", "postalCode", "addressCountry")
                     if isinstance(v := address.get(field), str) and v.strip())


class Ashby:
    provider = "ashby"

    def __init__(self, board: Board, http: JsonClient):
        self.board = board
        self.scope = board.scope
        self.http = http

    def collect(self) -> Collection:
        result = Collection(complete=True)
        try:
            payload = self.http.get(
                f"https://api.ashbyhq.com/posting-api/job-board/{self.board.slug}",
                {},
            )
            if not isinstance(payload, dict) or payload.get("apiVersion") != "1" or not isinstance(payload.get("jobs"), list):
                raise SourceError("Unexpected Ashby response shape or API version")
        except SourceError as exc:
            result.fail(str(exc))
            return result
        for item in payload["jobs"]:
            try:
                if not isinstance(item, dict):
                    raise ValueError("Invalid record")
                # Direct-link-only postings are intentionally not listed or stored.
                if item.get("isListed") is False:
                    continue
                if item.get("isListed") is not True:
                    raise ValueError("Unknown board visibility")
                url = item["jobUrl"]
                parts = urlsplit(url)
                match = JOB_PATH.fullmatch(parts.path)
                if parts.scheme != "https" or parts.hostname != "jobs.ashbyhq.com" or not match or match[1].casefold() != self.board.slug.casefold():
                    raise ValueError("Unrecognized stable Ashby job URL")
                locations = [item.get("location"), _address_label(item.get("address"))]
                others = item.get("secondaryLocations") or []
                if not isinstance(others, list):
                    raise ValueError("Invalid secondary locations")
                for secondary in others:
                    locations.extend([secondary.get("location"), _address_label(secondary.get("address"))])
                location = "; ".join(dict.fromkeys(v.strip() for v in locations if isinstance(v, str) and v.strip()))
                description = item.get("descriptionPlain") or plain_text(item.get("descriptionHtml"))
                result.add(Posting(
                    provider=self.provider, scope=self.scope, external_id=match[2].lower(),
                    title=plain_text(item["title"]), company=self.board.company, location=location,
                    contract_hint=item.get("employmentType") or "", description=description or "",
                    description_complete=bool(description), url=url, published_at=item.get("publishedAt"),
                ))
            except (ValueError, TypeError, KeyError, AttributeError):
                result.reject("Invalid Ashby record")
        return result
