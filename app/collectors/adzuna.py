"""Opt-in Adzuna adapter with bounded searches and overlapping-query deduplication."""
from app.collectors.base import JsonClient, SourceError
from app.config import Adzuna as AdzunaConfig
from app.models import Collection, Posting
from app.processing.normalizer import plain_text


class Adzuna:
    provider = "adzuna"

    def __init__(self, config: AdzunaConfig, http: JsonClient, app_id: str, app_key: str):
        self.config = config
        self.http = http
        self.app_id = app_id
        self.app_key = app_key
        # Retain v0.0.1 scope for the original configured search.
        self.scope = f"fr:{config.where}:{config.what}"

    def collect(self) -> Collection:
        result = Collection(complete=False)
        if not self.app_id or not self.app_key:
            result.fail("Adzuna enabled but credentials are missing")
            return result
        seen_all: set[str] = set()
        for query in self.config.queries:
            seen_query: set[str] = set()
            for page in range(1, self.config.pages + 1):
                try:
                    payload = self.http.get(
                        f"https://api.adzuna.com/v1/api/jobs/fr/search/{page}",
                        {"app_id": self.app_id, "app_key": self.app_key, "what": query,
                         "where": self.config.where, "results_per_page": self.config.results_per_page,
                         "content-type": "application/json"},
                    )
                    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
                        raise SourceError("Unexpected Adzuna response shape")
                except SourceError as exc:
                    # Stop after a source failure, especially auth/quota failures. Keep previous valid rows.
                    result.fail(str(exc))
                    return result
                records = payload["results"]
                repeated_page = False
                for item in records:
                    try:
                        if not isinstance(item, dict) or item.get("id") is None:
                            raise ValueError("Missing id")
                        external_id = str(item["id"]).strip()
                        if not external_id:
                            raise ValueError("Empty id")
                        if external_id in seen_query:
                            result.fail("Repeated Adzuna ID within a query")
                            repeated_page = True
                            continue
                        seen_query.add(external_id)
                        if external_id in seen_all:
                            continue  # Expected overlap between different queries.
                        posting = Posting(
                            provider=self.provider, scope=self.scope, external_id=external_id,
                            title=plain_text(item["title"]),
                            company=(item.get("company") or {}).get("display_name") or "Unknown employer",
                            location=(item.get("location") or {}).get("display_name") or "",
                            description=plain_text(item.get("description")), description_complete=False,
                            url=item["redirect_url"], published_at=item.get("created"),
                        )
                        result.add(posting)
                        seen_all.add(external_id)
                    except (ValueError, TypeError, KeyError, AttributeError):
                        result.reject("Invalid Adzuna record")
                if repeated_page or len(records) < self.config.results_per_page:
                    break
        return result
