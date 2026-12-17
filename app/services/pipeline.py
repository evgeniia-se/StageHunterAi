"""Coordinate independent sources without holding a database transaction during HTTP."""
from collections.abc import Iterator

from app.collectors.base import Source
from app.repositories.jobs import Jobs


def collect_sources(repo: Jobs, adapters: list[Source]) -> Iterator[dict]:
    for adapter in adapters:
        run_id = repo.start_run(adapter.provider, adapter.scope)
        result = adapter.collect()
        yield repo.finish_run(run_id, result)
