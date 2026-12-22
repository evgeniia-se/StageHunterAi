"""Regression and new feature tests for v0.0.2."""
from pathlib import Path
import tempfile
import unittest

import httpx
from pydantic import ValidationError

from app.collectors.adzuna import Adzuna
from app.collectors.ashby import Ashby
from app.collectors.base import JsonClient
from app.collectors.factory import sources
from app.config import Adzuna as AdzunaConfig, Board, Search, load_settings
from app.models import Collection, Posting
from app.processing.duplicates import duplicate_candidates
from app.processing.filters import education_hint, screen
from app.processing.impact import impact_label
from app.processing.normalizer import job_identity_url
from app.repositories.database import connection
from app.repositories.jobs import Jobs

UUID = "11111111-1111-4111-8111-111111111111"
URL = f"https://jobs.ashbyhq.com/example/{UUID}"


def ashby_row(**values):
    return {"title": "AI Engineer Intern", "isListed": True, "location": "London",
            "secondaryLocations": [{"location": "Paris", "address": {"addressCountry": "France"}}],
            "descriptionPlain": "Fictional example", "employmentType": "Intern",
            "publishedAt": "2026-01-03T10:00:00Z", "jobUrl": URL, **values}


def card(id, **fields):
    return {"id": id, "company": "Example", "title": "Software Engineer Fullstack - Stage Paris",
            "location": "Paris, France", "description": "one two three four five six seven eight nine ten eleven twelve thirteen fourteen",
            "description_complete": True, "status": "active", "url": f"https://example.invalid/{id}", **fields}


class ConfigTests(unittest.TestCase):
    def test_registry_merges_old_local_config_and_preserves_override(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/"old.toml"
            path.write_text('''[search]
locations=["Paris"]
roles=["data", "AI"]
[[boards]]
provider="greenhouse"
slug="dataiku"
company="Dataiku"
[[boards]]
provider="ashby"
slug="doctolib"
company="Doctolib"
enabled=false
''')
            settings = load_settings(path)
            self.assertEqual(len(settings.boards), 19)
            selected = [b for b in settings.boards if b.slug == "doctolib"]
            self.assertEqual(len(selected), 1)
            self.assertFalse(selected[0].enabled)
            with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(404))) as client:
                self.assertEqual(len(sources(settings, JsonClient(client), "ashby")), 7)
                self.assertEqual(len(sources(settings, JsonClient(client), "ashby", "alan")), 1)

    def test_registry_can_be_disabled(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/"old.toml"
            path.write_text('include_registry=false\n[search]\nlocations=["Paris"]\nroles=["data"]\n')
            self.assertEqual(load_settings(path).boards, [])

    def test_default_registry_and_impact(self):
        settings = load_settings(Path("config/search.example.toml"))
        self.assertEqual(len(settings.boards), 23)
        self.assertEqual(impact_label({"provider":"ashby","scope":"doctolib","company":"Doctolib","title":"AI Intern"}, settings),
                         "Healthcare access")
        self.assertIn("Public-interest", impact_label({"provider":"lever","scope":"global:theodo","company":"Theodo","title":"Stage GovTech"}, settings))

    def test_adzuna_page_budget_validation(self):
        with self.assertRaises(ValidationError):
            AdzunaConfig(pages=3, extra_queries=["stage data"], max_pages_per_run=5)


class SourceTests(unittest.TestCase):
    def http(self, handler):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        self.addCleanup(client.close)
        return JsonClient(client, sleep=lambda _: None)

    def ashby(self, rows, version="1"):
        def handler(req):
            self.assertEqual(req.method, "GET")
            self.assertEqual(req.url.path, "/posting-api/job-board/example")
            return httpx.Response(200, json={"apiVersion": version, "jobs": rows})
        return Ashby(Board(provider="ashby", slug="example", company="Example"), self.http(handler)).collect()

    def test_ashby_public_and_hidden(self):
        result = self.ashby([ashby_row(), {"isListed": False}])
        self.assertEqual(result.status, "success")
        self.assertTrue(result.complete)
        self.assertEqual(len(result.postings), 1)
        p = result.postings[0]
        self.assertEqual(p.external_id, UUID)
        self.assertTrue(p.authoritative)
        self.assertIn("Paris", p.location)
        self.assertEqual(p.contract_hint, "Intern")
        self.assertIsNotNone(p.published_at)

    def test_ashby_bad_shape_and_visibility(self):
        for row in [ashby_row(isListed=None), ashby_row(jobUrl="https://example.invalid/id"), ashby_row(jobUrl=URL.replace("/example/", "/other/"))]:
            with self.subTest(row=row):
                result = self.ashby([ashby_row(), row])
                self.assertFalse(result.complete)
                self.assertEqual(result.status, "partial")

    def test_ashby_unknown_version(self):
        self.assertEqual(self.ashby([], version="2").status, "failed")

    def test_ashby_same_id_twice_is_partial(self):
        result = self.ashby([ashby_row(), ashby_row()])
        self.assertFalse(result.complete)
        self.assertEqual(len(result.postings), 1)

    def test_adzuna_overlapping_queries_are_normal(self):
        calls = []
        def handler(req):
            calls.append(req.url.params["what"])
            record = {"id":"42","title":"Stage Data Analyst","company":{"display_name":"Example"},
                      "location":{"display_name":"Paris"},"redirect_url":"https://example.invalid/adz42"}
            return httpx.Response(200, json={"results":[record]})
        adapter = Adzuna(AdzunaConfig(enabled=True, pages=1, extra_queries=["stage data"]), self.http(handler), "id", "key")
        result = adapter.collect()
        self.assertEqual(calls, ["stage", "stage data"])
        self.assertEqual(result.status, "success")
        self.assertFalse(result.complete)
        self.assertEqual(len(result.postings), 1)

    def test_adzuna_stops_on_auth_failure(self):
        calls = []
        def handler(req):
            calls.append(req)
            return httpx.Response(401)
        result = Adzuna(AdzunaConfig(enabled=True, pages=1, extra_queries=["stage data"]), self.http(handler), "id", "SECRET").collect()
        self.assertEqual(len(calls), 1)
        self.assertEqual(result.status, "failed")
        self.assertNotIn("SECRET", " ".join(result.errors))


class MatchingTests(unittest.TestCase):
    search = Search(locations=["Paris"], roles=["software", "data", "AI", "QA", "analyst"])

    def test_communication_ai_is_not_match(self):
        self.assertEqual(screen("Stage Communication – Stratégie de communication innovante (Adopt AI)", "", "Paris", self.search).status, "review")

    def test_apprenticeship_mislabeled_intern_is_excluded(self):
        self.assertEqual(screen("Data Analyst Apprentice", "Intern", "Paris", self.search).status, "exclude")

    def test_full_time_does_not_override_explicit_internship(self):
        self.assertEqual(screen("Software Engineer Intern", "FullTime", "Paris", self.search).status, "match")

    def test_data_analytics_in_marketing_is_still_technical(self):
        self.assertEqual(screen("Marketing Data Analyst Intern", "", "Paris", self.search).status, "match")

    def test_french_alias_works_in_old_config(self):
        self.assertEqual(screen("Stage Analyse de données junior", "", "Paris", self.search).status, "match")

    def test_unclear_title_real_description_review(self):
        self.assertEqual(screen("Stage projet", "", "Paris", self.search, "Work as a data analyst in our team.").status, "review")

    def test_paris_texas_not_local(self):
        self.assertEqual(screen("Stage Data Analyst", "", "Paris, Texas", self.search).status, "review")

    def test_degree_hint_not_rejection(self):
        self.assertIn("École 42", education_hint("Software Engineer - Stage de fin d'études"))
        self.assertIn("confirm", education_hint("Stage Data Analyst", "Profil Bac + 5"))
        self.assertEqual(screen("Stage de fin d'études Data Analyst", "", "Paris", self.search).status, "match")

    def test_ashby_application_url_normalized(self):
        self.assertEqual(job_identity_url(URL + "/application?src=Linkedin&utm_medium=x"), URL)

    def test_duplicate_same_title_and_location(self):
        pairs = duplicate_candidates([card(1), card(2)])
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0].title_similarity, 1)
        self.assertEqual(pairs[0].description_similarity, 1)

    def test_duplicate_different_employers_locations_or_closed(self):
        self.assertEqual(duplicate_candidates([card(1), card(2, company="Other")]), [])
        self.assertEqual(duplicate_candidates([card(1), card(2, location="Nantes, France")]), [])
        self.assertEqual(duplicate_candidates([card(1), card(2, status="closed")]), [])

    def test_near_duplicate_with_complete_descriptions(self):
        a,b = card(1), card(2, title="Software Engineer Fullstack - Stage Paris 2027")
        self.assertEqual(len(duplicate_candidates([a,b])), 1)
        self.assertEqual(duplicate_candidates([a,{**b,"description_complete":False}]), [])


class PersistenceTests(unittest.TestCase):
    def test_new_provider_closure_and_legacy_ids(self):
        with tempfile.TemporaryDirectory() as td, connection(Path(td)/"db") as conn:
            repo = Jobs(conn)
            def persist(provider, scope, posting=None, complete=True, error=None):
                collection = Collection(complete=complete)
                if posting:
                    collection.add(posting)
                if error:
                    collection.fail(error)
                return repo.finish_run(repo.start_run(provider, scope), collection)
            posting = Posting(provider="greenhouse", scope="legacy", external_id="1", title="Stage Data Analyst", company="Old",
                              location="Paris", url="https://job-boards.greenhouse.io/legacy/jobs/1")
            persist("greenhouse", "legacy", posting)
            legacy_id = repo.list_jobs()[0]["id"]
            ashby = Posting(provider="ashby", scope="example", external_id=UUID, title="AI Intern", company="New",
                            location="Paris", url=URL)
            self.assertEqual(persist("ashby", "example", ashby)["new_jobs"], 1)
            persist("ashby", "example", complete=False, error="HTTP 503")
            persist("ashby", "example")
            self.assertEqual(next(j["status"] for j in repo.list_jobs() if j["provider"]=="ashby"), "unknown")
            persist("ashby", "example")
            self.assertEqual(next(j["status"] for j in repo.list_jobs() if j["provider"]=="ashby"), "closed")
            self.assertEqual(next(j["id"] for j in repo.list_jobs() if j["provider"]=="greenhouse"), legacy_id)
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1)

    def test_adzuna_id_grouped_across_query_scopes(self):
        with tempfile.TemporaryDirectory() as td, connection(Path(td)/"db") as conn:
            repo = Jobs(conn)
            for scope in ("fr:Paris:stage", "fr:Île-de-France:stage data"):
                c = Collection()
                c.add(Posting(provider="adzuna", scope=scope, external_id="42", title="Stage Data Analyst", company="Example",
                              location="Paris", url="https://example.invalid/adz42"))
                repo.finish_run(repo.start_run("adzuna", scope), c)
            self.assertEqual(len(repo.list_jobs()), 1)
            self.assertEqual(repo.list_jobs()[0]["source_count"], 2)
