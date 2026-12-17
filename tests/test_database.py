import tempfile
import unittest
from pathlib import Path

from app.models import Collection, Posting
from app.repositories.database import collection_lock, connection
from app.repositories.jobs import Jobs


def posting(id="1", *, provider="greenhouse", scope="demo", url=None, title="Stage Data"):
    return Posting(provider=provider, scope=scope, external_id=id, title=title,
                   company="Example", location="Paris", url=url or f"https://job-boards.greenhouse.io/demo/jobs/{id}")


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "test.db"
        self.context = connection(self.path)
        self.conn = self.context.__enter__()
        self.addCleanup(self.context.__exit__, None, None, None)
        self.repo = Jobs(self.conn)

    def run_feed(self, *postings, complete=True, error=None, provider="greenhouse", scope="demo"):
        result = Collection(complete=complete)
        for p in postings:
            result.add(p)
        if error:
            result.fail(error)
        return self.repo.finish_run(self.repo.start_run(provider, scope), result)

    def test_idempotent_source_upsert(self):
        first = self.run_feed(posting())
        second = self.run_feed(posting(title="Stage Data Updated"))
        self.assertEqual(first["new_jobs"], 1)
        self.assertEqual(second["refreshed"], 1)
        self.assertEqual(second["new_jobs"], 0)
        self.assertEqual(len(self.repo.list_jobs()), 1)
        self.assertEqual(self.repo.list_jobs()[0]["title"], "Stage Data Updated")

    def test_distinct_source_identity_and_same_title_remain_separate(self):
        self.run_feed(posting("1"), posting("2"))
        self.assertEqual(len(self.repo.list_jobs()), 2)

    def test_cross_source_canonical_url_and_provenance(self):
        self.run_feed(posting())
        run = self.run_feed(posting("aggregation", provider="adzuna", scope="fr:Paris:stage",
                                    url="https://boards.greenhouse.io/demo/jobs/1?utm_campaign=x"),
                            complete=False, provider="adzuna", scope="fr:Paris:stage")
        self.assertEqual(run["merged"], 1)
        self.assertEqual(len(self.repo.list_jobs()), 1)
        self.assertEqual(self.repo.list_jobs()[0]["source_count"], 2)

    def test_two_complete_misses_close_then_reappearance_reopens(self):
        self.run_feed(posting())
        self.run_feed()
        self.assertEqual(self.repo.list_jobs()[0]["status"], "unknown")
        self.run_feed()
        self.assertEqual(self.repo.list_jobs()[0]["status"], "closed")
        self.run_feed(posting())
        self.assertEqual(self.repo.list_jobs()[0]["status"], "active")

    def test_failure_does_not_close_or_change_last_checked(self):
        self.run_feed(posting())
        before = self.repo.list_jobs()[0]["last_checked_at"]
        self.run_feed(complete=False, error="HTTP 503")
        self.run_feed(complete=False, error="Invalid JSON")
        row = self.repo.list_jobs()[0]
        self.assertEqual(row["status"], "active")
        self.assertEqual(row["last_checked_at"], before)

    def test_partial_success_does_not_close_missing(self):
        self.run_feed(posting("1"), posting("2"))
        self.run_feed(posting("1"), complete=False, error="Partial page")
        self.run_feed(posting("1"), complete=False, error="Partial page")
        self.assertTrue(all(j["status"] == "active" for j in self.repo.list_jobs()))

    def test_aggregator_cannot_override_employer_closure(self):
        self.run_feed(posting())
        self.run_feed()
        self.run_feed()
        self.run_feed(posting("aggregator", provider="adzuna", scope="search",
                              url="https://job-boards.greenhouse.io/demo/jobs/1"),
                      complete=False, provider="adzuna", scope="search")
        self.assertEqual(self.repo.list_jobs()[0]["status"], "closed")

    def test_aggregator_absence_never_closes(self):
        self.run_feed(posting("adz", provider="adzuna", scope="search", url="https://example.invalid/adz"),
                      complete=False, provider="adzuna", scope="search")
        self.run_feed(complete=False, provider="adzuna", scope="search")
        self.assertEqual(self.repo.list_jobs()[0]["status"], "unknown")

    def test_board_identity_scopes_do_not_close_other_boards(self):
        self.run_feed(posting())
        self.run_feed(posting("2", scope="other"), scope="other")
        self.run_feed(scope="other")
        self.run_feed(scope="other")
        status = {j["external_id"]: j["status"] for j in self.repo.list_jobs()}
        self.assertEqual(status, {"1": "active", "2": "closed"})

    def test_conflicting_links_not_silently_merged(self):
        self.run_feed(posting("1"), posting("2"))
        run = self.run_feed(posting("1", url="https://job-boards.greenhouse.io/demo/jobs/2"), posting("2"))
        self.assertEqual(run["conflicts"], 1)
        self.assertEqual(len(self.repo.list_jobs()), 2)

    def test_data_survives_reopen(self):
        self.run_feed(posting())
        with connection(self.path) as other:
            self.assertEqual(len(Jobs(other).list_jobs()), 1)
            self.assertEqual(Jobs(other).list_runs()[0]["status"], "success")

    def test_rapid_concurrent_collection_rejected(self):
        with collection_lock(self.path):
            with self.assertRaisesRegex(RuntimeError, "already running"):
                with collection_lock(self.path):
                    self.fail("Expected lock rejection")
