"""Coordinate independent sources without holding a database transaction during HTTP."""
from collections.abc import Iterator

from app.collectors.base import Source
from app.repositories.jobs import Jobs
from app.models import Collection


def collect_sources(repo: Jobs, adapters: list[Source]) -> Iterator[dict]:
    for adapter in adapters:
        run_id = repo.start_run(adapter.provider, adapter.scope)
        try:
            result = adapter.collect()
        except Exception:
            # One malformed provider response must not stop other boards.
            # Do not log the exception: it may include credentials or job text.
            result = Collection()
            result.fail("Unexpected source error")
        yield repo.finish_run(run_id, result)
