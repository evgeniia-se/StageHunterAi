import unittest

import httpx

from app.collectors.adzuna import Adzuna
from app.collectors.base import JsonClient, SourceError
from app.collectors.greenhouse import Greenhouse
from app.collectors.lever import Lever
from app.config import Adzuna as AdzunaConfig, Board


def greenhouse_row(id=1):
    return {"id": id, "title": "Stage Data Analyst", "location": {"name": "Paris"},
            "absolute_url": f"https://job-boards.greenhouse.io/example/jobs/{id}",
            "content": "&lt;p&gt;Python &amp; SQL&lt;/p&gt;", "updated_at": "2026-01-03T10:00:00Z"}


def lever_row(id="a"):
    return {"id": id, "text": "Stage QA", "hostedUrl": "https://example.invalid/" + id,
            "categories": {"location": "Paris", "commitment": "Internship", "allLocations": ["Massy"]},
            "descriptionPlain": "Test logiciel", "lists": [{"text": "Skills", "content": "<li>Python</li>"}]}


class CollectorTests(unittest.TestCase):
    def make_http(self, handler):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        self.addCleanup(client.close)
        return JsonClient(client, sleep=lambda _: None)

    def test_greenhouse_normalizes_complete_feed(self):
        def handler(request):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.params["content"], "true")
            return httpx.Response(200, json={"meta": {"total": 1}, "jobs": [greenhouse_row()]})
        result = Greenhouse(Board(provider="greenhouse", slug="example", company="Example"), self.make_http(handler)).collect()
        self.assertTrue(result.complete)
        self.assertEqual(result.status, "success")
        posting = result.postings[0]
        self.assertEqual(posting.description, "Python & SQL")
        self.assertIsNone(posting.published_at)
        self.assertIsNotNone(posting.updated_at)

    def test_greenhouse_malformed_row_makes_feed_partial(self):
        result = Greenhouse(
            Board(provider="greenhouse", slug="example", company="Example"),
            self.make_http(lambda _: httpx.Response(200, json={"meta": {"total": 2}, "jobs": [greenhouse_row(), {}]})),
        ).collect()
        self.assertFalse(result.complete)
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.skipped, 1)

    def test_greenhouse_truncated_feed_partial(self):
        result = Greenhouse(
            Board(provider="greenhouse", slug="example", company="Example"),
            self.make_http(lambda _: httpx.Response(200, json={"meta": {"total": 2}, "jobs": [greenhouse_row()]})),
        ).collect()
        self.assertFalse(result.complete)
        self.assertEqual(result.status, "partial")

    def test_lever_paginates_and_uses_eu_host(self):
        seen = []
        def handler(request):
            self.assertEqual(request.url.host, "api.eu.lever.co")
            skip = int(request.url.params["skip"])
            seen.append(skip)
            return httpx.Response(200, json=[lever_row(str(skip))] if skip < 2 else [])
        source = Lever(Board(provider="lever", slug="example", company="Example", region="eu"),
                       self.make_http(handler), page_size=1)
        result = source.collect()
        self.assertEqual(seen, [0, 1, 2])
        self.assertTrue(result.complete)
        self.assertEqual(len(result.postings), 2)
        self.assertIn("Python", result.postings[0].description)
        self.assertEqual(result.postings[0].location, "Paris; Massy")

    def test_lever_pagination_cap_never_complete(self):
        source = Lever(Board(provider="lever", slug="example", company="Example"),
                       self.make_http(lambda _: httpx.Response(200, json=[lever_row()])), page_size=1, max_pages=1)
        result = source.collect()
        self.assertFalse(result.complete)
        self.assertEqual(result.status, "partial")

    def test_lever_failed_page_preserves_first_page(self):
        def handler(request):
            return httpx.Response(200, json=[lever_row()]) if request.url.params["skip"] == "0" else httpx.Response(503)
        result = Lever(Board(provider="lever", slug="example", company="Example"),
                       self.make_http(handler), page_size=1).collect()
        self.assertEqual(result.status, "partial")
        self.assertFalse(result.complete)
        self.assertEqual(len(result.postings), 1)

    def test_repeated_id_is_partial(self):
        result = Lever(Board(provider="lever", slug="example", company="Example"),
                       self.make_http(lambda _: httpx.Response(200, json=[lever_row()])), page_size=1).collect()
        self.assertFalse(result.complete)
        self.assertEqual(result.skipped, 1)

    def test_adzuna_missing_credentials_no_request(self):
        result = Adzuna(AdzunaConfig(enabled=True), self.make_http(lambda _: self.fail("HTTP not expected")), "", "").collect()
        self.assertEqual(result.status, "failed")

    def test_adzuna_is_partial_coverage_even_after_success(self):
        def handler(request):
            self.assertEqual(request.url.params["app_id"], "test-id")
            self.assertEqual(request.url.path, "/v1/api/jobs/fr/search/1")
            return httpx.Response(200, json={"count": 1, "results": [{
                "id": "test", "title": "Stage Data", "description": "A snippet",
                "company": {"display_name": "Example"}, "location": {"display_name": "Paris"},
                "redirect_url": "https://example.invalid/adzuna",
            }]})
        result = Adzuna(AdzunaConfig(enabled=True), self.make_http(handler), "test-id", "test-key").collect()
        self.assertEqual(result.status, "success")
        self.assertFalse(result.complete)
        self.assertFalse(result.postings[0].description_complete)
        self.assertFalse(result.postings[0].authoritative)

    def test_retry_429_then_success(self):
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(429, headers={"Retry-After": "0"}) if len(calls) == 1 else httpx.Response(200, json={})
        self.assertEqual(self.make_http(handler).get("https://example.invalid", {}), {})
        self.assertEqual(len(calls), 2)

    def test_long_retry_after_defers(self):
        count = []
        def handler(request):
            count.append(request)
            return httpx.Response(429, headers={"Retry-After": "120"})
        with self.assertRaisesRegex(SourceError, "retry deferred"):
            self.make_http(handler).get("https://example.invalid", {})
        self.assertEqual(len(count), 1)

    def test_response_errors_do_not_leak_query_parameters(self):
        with self.assertRaises(SourceError) as ctx:
            self.make_http(lambda _: httpx.Response(401)).get("https://example.invalid", {"app_key": "SECRET"})
        self.assertNotIn("SECRET", str(ctx.exception))
        self.assertEqual(str(ctx.exception), "HTTP 401")

    def test_invalid_json_sanitized(self):
        with self.assertRaisesRegex(SourceError, "Invalid JSON"):
            self.make_http(lambda _: httpx.Response(200, text="invalid")).get("https://example.invalid", {})
