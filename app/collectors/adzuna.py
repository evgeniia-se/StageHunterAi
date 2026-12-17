"""Optional Adzuna adapter; search results are always partial market coverage."""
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
        self.scope = f"fr:{config.where}:{config.what}"

    def collect(self) -> Collection:
        result = Collection(complete=False)
        if not self.app_id or not self.app_key:
            result.fail("Adzuna enabled but credentials are missing")
            return result
        for page in range(1, self.config.pages + 1):
            try:
                payload = self.http.get(
                    f"https://api.adzuna.com/v1/api/jobs/fr/search/{page}",
                    {"app_id": self.app_id, "app_key": self.app_key, "what": self.config.what,
                     "where": self.config.where, "results_per_page": self.config.results_per_page,
                     "content-type": "application/json"},
                )
                if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
                    raise SourceError("Unexpected Adzuna response shape")
            except SourceError as exc:
                result.fail(str(exc))
                return result
            records = payload["results"]
            for item in records:
                try:
                    if not isinstance(item, dict) or item.get("id") is None:
                        raise ValueError("Missing id")
                    result.add(Posting(
                        provider=self.provider, scope=self.scope, external_id=str(item["id"]),
                        title=plain_text(item["title"]),
                        company=(item.get("company") or {}).get("display_name") or "Unknown employer",
                        location=(item.get("location") or {}).get("display_name") or "",
                        description=plain_text(item.get("description")),
                        description_complete=False,
                        url=item["redirect_url"], published_at=item.get("created"),
                        # Aggregator contract_type may be generic. Use the actual title for screening.
                    ))
                except (ValueError, TypeError, KeyError, AttributeError):
                    result.reject("Invalid Adzuna record")
            if len(records) < self.config.results_per_page:
                break
        return result
