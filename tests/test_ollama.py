import json
import os
from unittest import TestCase
from unittest.mock import Mock, patch

import httpx

from app import daily
from app.services import analysis, ollama
from app.telegram import screen
from tests import test_bot as fixtures


def response(req):
    body = json.loads(req.content)
    items = json.loads(body["messages"][1]["content"])
    labels = {key: ("required" if item["term"] == "Python" else "preferred")
              for key, item in items.items()}
    return httpx.Response(200, json={"done": True, "message": {"content": json.dumps(labels)}})


class LocalTests(TestCase):
    def setUp(self):
        fixtures.BotTests.setUp(self)
        self.enterContext(patch.dict(os.environ, STAGEHUNTER_AI_PROVIDER="ollama",
                          OPENAI_API_KEY="should-never-be-sent", STAGEHUNTER_AI_BOARDS="greenhouse/demo-gh"))
        self.enterContext(patch("app.services.ollama.enough_memory", return_value=True))
        self.feed.snapshot()
        self.feed.live_ai = True
        self.job = self.feed.sources[1]

    def test_only_localhost_and_separate_cache(self):
        def send(req):
            self.assertEqual(str(req.url), "http://127.0.0.1:11434/api/chat")
            self.assertNotIn("authorization", req.headers)
            body = json.loads(req.content)
            self.assertEqual(body["model"], "qwen3:0.6b")
            self.assertFalse(body["stream"])
            self.assertFalse(body["think"])
            self.assertEqual(body["keep_alive"], 0)
            for value in ("should-never-be-sent", self.feed.profile.school, self.job["url"]):
                self.assertNotIn(value, req.content.decode())
            return response(req)

        transport = httpx.MockTransport(send)
        self.assertEqual(analysis.analyze(self.db, self.job, transport=transport), "ok")
        self.assertEqual(analysis.analyze(self.db, self.job, transport=transport), "cached")
        result = analysis.cached(self.db, self.job)
        self.assertIn("Python", [x.term for x in result.requirements])
        self.assertEqual(tuple(analysis.usage(self.db, analysis.today())), (0, 0))
        with patch.dict(os.environ, STAGEHUNTER_AI_PROVIDER="openai"):
            self.assertIsNone(analysis.cached(self.db, self.job))

    def test_profile_phrases_precede_company_boilerplate(self):
        text = ("Partners with AWS, Azure, GCP, GitLab, React, Django, Java, GitHub and Docker. "
                "Profil recherché : dernière année d’école. Python et SQL requis. Anglais B2.")
        passages = ollama.passages(text)
        self.assertLessEqual(len(passages), 8)
        self.assertTrue({"Python", "SQL", "Anglais", "dernière année"} <= {x["term"] for x in passages})
        self.assertTrue(all(x["quote"] in text and x["term"] in x["quote"] for x in passages))

    def test_low_memory_and_empty_source_do_not_run_the_model(self):
        send = Mock()
        transport = httpx.MockTransport(send)
        with patch("app.services.ollama.enough_memory", return_value=False):
            self.assertEqual(analysis.analyze(self.db, self.job, transport=transport), "memory")
        job = self.job | {"title": "Stage", "description": "Un projet."}
        self.assertEqual(analysis.analyze(self.db, job, transport=transport), "empty")
        self.assertEqual(analysis.analyze(self.db, job | {"provider": "adzuna"}, transport=transport), "disabled")
        send.assert_not_called()

    def test_reject_invalid_response_or_redirect_and_allow_retry(self):
        for bad in (httpx.Response(302, headers={"Location": "https://example.invalid"}),
                    httpx.Response(200, json={"done": True, "message": {"content": '{"r1":"made up"}'}}),
                    httpx.Response(200, json={"done": False})):
            send = Mock(return_value=bad)
            self.assertEqual(analysis.analyze(self.db, self.job, transport=httpx.MockTransport(send)), "failed")
            send.assert_called_once()
            self.assertIsNone(analysis.cached(self.db, self.job))
        self.assertEqual(analysis.analyze(self.db, self.job, transport=httpx.MockTransport(response)), "ok")

    def test_menu_does_not_infer_until_explicit_click(self):
        daily.init(self.feed)
        self.feed.put("owner", 11)
        daily.deliver(self.feed, "2026-03-10", ({1}, 1, 1), self.api)
        with patch("app.services.analysis.analyze") as analyze:
            text, keys = screen(self.feed, "analysis")
            self.assertIn("Qwen3", text)
            self.assertIn("card:1", str(keys))
            self.assertIn("Разобрать локально", str(screen(self.feed, "card:1")[1]))
            analyze.assert_not_called()
        self.assertEqual(analysis.analyze(self.db, self.job, transport=httpx.MockTransport(response)), "ok")
        self.assertIn("explain:1", str(screen(self.feed, "analysis")[1]))
        # The demo mentions Python and SQL without requiring or preferring either.
        text, _ = screen(self.feed, "explain:1")
        self.assertIn("Важность не указана", text)
        self.assertIn("Python et SQL", text)
        self.assertNotIn("Обязательные требования", text)
        self.assertNotIn("Будет плюсом", text)
        self.assertIn("локально", screen(self.feed, "status")[0])

    def test_no_cloud_fallback_when_ollama_down(self):
        send = Mock(side_effect=httpx.ConnectError("unavailable"))
        with patch("app.services.analysis.request") as external:
            self.assertEqual(analysis.analyze(self.db, self.job, transport=httpx.MockTransport(send)), "offline")
            external.assert_not_called()
        self.assertEqual(send.call_count, 1)

    def test_unrecognized_provider_fails_closed(self):
        with patch.dict(os.environ, STAGEHUNTER_AI_PROVIDER="olama"):
            self.assertFalse(analysis.Policy.from_env().enabled())

    def test_examples_are_not_individually_mandatory_even_for_cached_labels(self):
        from app.matching.requirements import Extraction, Requirement, comparisons, details
        rows = [
            ("SQL", "Maîtrise de SQL indispensable."),
            ("Tableau", "Visualisations (Tableau, PowerBI, ou outil équivalent)."),
            ("PowerBI", "Visualisations (Tableau, PowerBI, ou outil équivalent)."),
            ("Python", "Use a programming language such as Python."),
            ("Docker", "Docker or an equivalent container engine."),
            ("Git", "Git obligatoire ; Python ou équivalent."),
        ]
        result = Extraction(requirements=[
            Requirement(kind="skill", priority="required", quote=quote, term=term)
            for term, quote in rows
        ])
        notes = comparisons(result, self.feed.profile)
        self.assertEqual(len([x for x in notes if x.priority == "example"]), 4)
        self.assertEqual(len([x for x in notes if x.priority == "required"]), 2)
        self.assertIn("взаимозаменяемые", details(result, self.feed.profile))
        self.assertTrue(all(x.priority == "required" for x in result.requirements))

    def test_explicit_bonus_and_unspecified_language_are_distinct(self):
        from app.matching.requirements import Requirement, compare
        for term, quote, level, priority in [
            ("français", "Bon niveau de français", "FR B2", "unclear"),
            ("English", "Professional English is a bonus", "EN B1", "preferred"),
        ]:
            item = Requirement(kind="language", priority="preferred", quote=quote, term=term)
            finding = compare(item, self.feed.profile)
            self.assertEqual(finding.priority, priority)
            self.assertIn(level, finding.note)
