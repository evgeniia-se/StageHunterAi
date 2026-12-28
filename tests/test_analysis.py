from unittest import TestCase
from unittest.mock import patch, Mock
import json
import os

import httpx

from app import daily
from app.matching.requirements import comparisons, details, excerpt, validate
from app.services import analysis
from app.telegram import screen, handle
from tests import test_bot as fixtures


def response(payload=None, status="completed"):
    if payload is None:
        payload = {"requirements": [{"kind": "skill", "priority": "required",
                                     "term": "Python", "quote": "Python et SQL"}]}
    return httpx.Response(200, json={
        "status": status, "usage": {"input_tokens": 400, "output_tokens": 64},
        "output": [{"type": "reasoning"}, {"type": "message",
                    "content": [{"type": "output_text", "text": json.dumps(payload)}]}]})


class AnalysisTests(TestCase):
    setUp = fixtures.BotTests.setUp

    def enable(self):
        self.enterContext(patch.dict(os.environ, OPENAI_API_KEY="test-token",
            STAGEHUNTER_AI_BOARDS="greenhouse/demo-gh", STAGEHUNTER_AI_DAILY="5",
            STAGEHUNTER_AI_MONTHLY="60"))
        self.feed.snapshot()
        self.job = self.feed.sources[1]

    def test_explicit_opt_in_and_source_scope(self):
        self.enable()
        send = Mock()
        for overrides in [{"OPENAI_API_KEY": ""}, {"STAGEHUNTER_AI_BOARDS": "greenhouse/other"},
                          {"STAGEHUNTER_AI_BOARDS": "*"}, {"STAGEHUNTER_AI_DAILY": "0"},
                          {"STAGEHUNTER_AI_MONTHLY": "oops"}]:
            with patch.dict(os.environ, overrides):
                self.assertEqual(analysis.analyze(self.db, self.job, transport=httpx.MockTransport(send)), "disabled")
        for overrides in [{"provider": "adzuna"}, {"status": "closed"}, {"authoritative": 0},
                          {"description": ""}]:
            self.assertEqual(analysis.analyze(self.db, self.job | overrides,
                             transport=httpx.MockTransport(send)), "disabled")
        send.assert_not_called()
        self.assertEqual(tuple(analysis.usage(self.db, analysis.today())), (0, 0))

    def test_request_minimization_cache_and_local_profile_change(self):
        self.enable()
        self.job["description"] += " person@example.org +33 6 55 44 33 22 https://private.test"
        def send(req):
            self.assertEqual(str(req.url), "https://api.openai.com/v1/responses")
            self.assertEqual(req.headers["Authorization"], "Bearer test-token")
            body = json.loads(req.content)
            self.assertEqual(body["text"]["format"]["type"], "json_schema")
            self.assertTrue(body["text"]["format"]["strict"])
            self.assertFalse(body["store"])
            self.assertEqual(body["tools"], [])
            self.assertLessEqual(len(body["input"]), 6000)
            for value in ["example.org", "55 44", "private.test", self.feed.profile.school,
                          self.job["company"], "test-token", "Matplotlib"]:
                self.assertNotIn(value, req.content.decode())
            return response()
        transport = httpx.MockTransport(send)
        self.assertEqual(analysis.analyze(self.db, self.job, transport=transport), "ok")
        self.assertEqual(analysis.analyze(self.db, self.job, transport=transport), "cached")
        result = analysis.cached(self.db, self.job)
        self.assertTrue(comparisons(result, self.feed.profile)[0].matched)
        changed = self.feed.profile.model_copy(update={"skills": ["SQL"], "learning": ["Python"]})
        self.assertIn("Изучаешь", details(result, changed))
        self.assertIsNone(analysis.cached(self.db, self.job | {"description": "changed"}))
        self.assertEqual(tuple(self.db.execute("SELECT state,input_tokens,output_tokens FROM ai_attempts").fetchone()),
                         ("ok", 400, 64))

    def test_unsupported_claims_are_rejected(self):
        self.enable()
        source = excerpt(self.job)
        item = {"kind": "skill", "priority": "required", "term": "Python", "quote": "Python et SQL"}
        for rows in [[item | {"quote": "Python and 4 years experience"}],
                     [item | {"term": "Scala"}], [item, item], [item | {"eligible": True}],
                     [item | {"priority": "probably"}]]:
            with self.assertRaises(ValueError):
                validate(json.dumps({"requirements": rows}), source)

    def test_degree_and_language_never_auto_certified(self):
        self.enable()
        raw = {"requirements": [
            {"kind": "education", "priority": "required", "term": "Bac+5", "quote": "Bac+5 requis"},
            {"kind": "language", "priority": "required", "term": "English", "quote": "English C1"}]}
        result = validate(json.dumps(raw), "Bac+5 requis. English C1.")
        self.assertFalse(any(c.matched for c in comparisons(result, self.feed.profile)))
        text = details(result, self.feed.profile)
        self.assertIn("42", text)
        self.assertIn("разрыв", text)

    def test_invalid_and_incomplete_output_is_not_cached(self):
        self.enable()
        for i, bad in enumerate([response(status="incomplete"), response({"missing": []}),
                                 httpx.Response(200, json={"status": "completed", "output": []}),
                                 httpx.Response(429), httpx.Response(401)]):
            job = self.job | {"description": f"Python et SQL {i}"}
            self.assertEqual(analysis.analyze(self.db, job, transport=httpx.MockTransport(lambda req: bad)), "failed")
            self.assertIsNone(analysis.cached(self.db, job))

    def test_timeouts_count_towards_budget_across_restart(self):
        self.enable()
        os.environ["STAGEHUNTER_AI_MONTHLY"] = "1"
        send = Mock(side_effect=httpx.ReadTimeout("sensitive content"))
        transport = httpx.MockTransport(send)
        self.assertEqual(analysis.analyze(self.db, self.job, transport=transport), "failed")
        from app.repositories.database import connection
        with connection(self.path) as db:
            with patch("app.services.analysis.today", return_value="2030-01-01"):
                with db:
                    db.execute("UPDATE ai_attempts SET day='2030-01-01'")
                self.assertEqual(analysis.analyze(db, self.job, transport=transport), "limited")
            with patch("app.services.analysis.today", return_value="2030-01-02"):
                self.assertEqual(analysis.analyze(db, self.job | {"title": "New"}, transport=transport), "limited")
        send.assert_called_once()

    def test_wrong_owner_and_demo_cannot_trigger_analysis(self):
        self.enable()
        self.feed.put("owner", 11)
        cb = {"id": "test", "from": {"id": 12}, "data": "analyze:1",
              "message": {"chat": {"type": "private", "id": 12}, "message_id": 42}}
        with patch("app.services.analysis.request") as request:
            screen(self.feed, "analyze:1")
            self.feed.live_ai = True
            handle(self.feed, {"callback_query": cb}, "", self.api)
            request.assert_not_called()

    def test_cached_card_and_digest_need_no_key(self):
        self.enable()
        analysis.analyze(self.db, self.job, transport=httpx.MockTransport(lambda _: response()))
        os.environ["OPENAI_API_KEY"] = ""
        text, keys = screen(self.feed, "card:1")
        self.assertIn("ИИ ·", text)
        self.assertIn("explain:1", str(keys))
        self.assertIn("Python et SQL", screen(self.feed, "explain:1")[0])
        daily.init(self.feed)
        self.feed.put("owner", 11)
        daily.deliver(self.feed, "2026-03-10", ({1}, 1, 1), self.api)
        self.assertIn("ИИ ·", self.api.call_args.kwargs["text"])

    def test_morning_analyzes_candidates_and_survives_provider_error(self):
        self.enable()
        result = ({1, 2, 4}, 2, 3)
        with patch("app.daily.refresh", return_value=result), \
                patch("app.services.analysis.request", side_effect=httpx.ReadTimeout("secret")) as request:
            self.assertEqual(daily.prepare(self.path, self.settings, self.feed.profile), result)
            request.assert_called_once()
        self.assertEqual(self.db.execute("SELECT state FROM ai_attempts").fetchone()[0], "failed")
        self.assertIn("Stage", screen(self.feed, "card:1")[0])

    def test_from_collection_to_profile_and_saved_application(self):
        from app.demo import demo_sources, mock_response
        from app.telegram import application_screen

        self.enable()
        self.feed.put("owner", 11)
        transport = httpx.MockTransport(mock_response)
        with httpx.Client(transport=transport) as boards, \
                httpx.Client(transport=httpx.MockTransport(lambda _: response())) as provider:
            extract = analysis.request
            refresh = daily.refresh
            with patch("app.daily.sources", return_value=demo_sources(boards)), \
                    patch("app.daily.refresh", side_effect=lambda p, s: refresh(p, s, transport=transport)), \
                    patch("app.services.analysis.request", side_effect=lambda _, text: extract(provider, text)) as req:
                result = daily.prepare(self.path, self.settings, self.feed.profile)
                req.assert_called_once()
        daily.init(self.feed)
        daily.deliver(self.feed, "2026-04-04", result, self.api)
        payload = self.api.call_args.kwargs
        self.assertIn("ИИ ·", payload["text"])
        self.assertIn("card:1", str(payload["reply_markup"]))
        self.assertIn("Python et SQL", screen(self.feed, "explain:1")[0])
        screen(self.feed, "save:1:card:0")
        screen(self.feed, "apply:1:card:0:0")
        rev = self.feed.marks[1]["revision"]
        application_screen(self.feed, 1, "interview", rev)
        self.assertIn("Собеседование", screen(self.feed, "applications")[0])
        self.assertFalse(daily.candidates(self.feed, {1}))
