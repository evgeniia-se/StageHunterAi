from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import httpx

from app import cv_ai, cv_documents
from app.telegram import call, handle

OLD = "J’ai développé une application Python pour suivre les dossiers et vérifier les résultats."
NEW = "J’ai conçu en Python une application de suivi des dossiers et de vérification des résultats."


def word():
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("word/document.xml", f'''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
        <w:body><w:p><w:r><w:t>Exemple</w:t></w:r></w:p><w:p><w:r><w:t>{OLD}</w:t></w:r></w:p></w:body></w:document>''')
    return data.getvalue()


class FlowTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name)/"master.md"
        self.source.write_text("Ancienne version")
        self.enterContext(patch("app.cv.SOURCE", self.source))
        self.feed = Mock(live_cv=True, sources={4: {"title": "Stage", "description": "Python"}})
        self.feed.get.return_value = "7"
        self.api = Mock(side_effect=lambda method, **kw: word() if method == "downloadCV" else None)

    def send(self, cmd=None, uid=7, demo=False):
        msg = {"chat": {"type": "private", "id": uid}, "from": {"id": uid}}
        if cmd:
            update = {"callback_query": {"message": msg, "data": cmd, "from": msg["from"], "id": "q"}}
        else:
            msg["document"] = {"file_name": "../../x.docx", "file_id": "id", "file_size": len(word())}
            update = {"message": msg}
        handle(self.feed, update, "", self.api, demo)
        return self.api.call_args.kwargs if self.api.called else {}

    def click(self, reply, index=0):
        return self.send(reply["reply_markup"]["inline_keyboard"][index][0]["callback_data"])

    def test_owner_only(self):
        self.send(uid=8)
        self.api.assert_not_called()
        self.send(demo=True)
        self.assertEqual(self.api.call_count, 1)
        self.assertFalse((self.source.parent/"pending.txt").exists())

    def test_upload_review_choose_pdf(self):
        confirm = self.send()
        self.assertEqual(self.source.read_text(), "Ancienne version")
        self.click(confirm)
        self.assertIn(OLD, self.source.read_text())
        self.assertEqual(next(self.source.parent.glob("previous-*")).read_text(), "Ancienne version")
        with patch("app.cv_ai.suggest", return_value=[[1, NEW]]):
            choice = self.send("cvai:4")
        selected = self.click(choice)
        result = self.click(selected, 1)
        self.assertEqual(result["filename"], "CV-4.pdf")
        text = subprocess.check_output(["pdftotext","-","-"], input=result["content"]).decode()
        self.assertIn("conçu en Python", text)
        self.assertNotIn(NEW, self.source.read_text())
        self.source.write_text("other")
        self.assertIn("изменились", self.click(selected, 1)["text"])

    def test_cancel(self):
        confirm = self.send()
        self.click(confirm, 1)
        self.assertIn("устарел", self.click(confirm)["text"])
        self.assertEqual(self.source.read_text(), "Ancienne version")

    def test_pdf_round_trip(self):
        data = cv_documents.pdf("Exemple\n" + OLD)
        self.assertIn("développé", cv_documents.extract(data, ".pdf"))
        with self.assertRaises(ValueError):
            cv_documents.extract(b"not pdf", ".pdf")

    def test_model_validation(self):
        items = {"1": OLD}
        self.assertEqual(cv_ai.validate(items, {"1": NEW}), [[1, NEW]])
        for extra in (" SQL", " 2024", "\ntexte"):
            self.assertFalse(cv_ai.validate(items, {"1": NEW + extra}))
        self.assertEqual(cv_ai.select("x@example.org " + OLD, "Python"), {})

    def test_local_request(self):
        with patch("app.cv_ai.httpx.Client") as client, patch("app.cv_ai.ollama.enough_memory", return_value=True):
            post = client.return_value.__enter__.return_value.post
            import json
            post.return_value.json.return_value = {"done": True, "message": {"content": json.dumps({"0": NEW})}}
            self.assertEqual(cv_ai.suggest(OLD, "Python"), [[0, NEW]])
            self.assertTrue(post.call_args.args[0].startswith("http://127.0.0.1:"))

    def test_telegram_transfer(self):
        def transport(req):
            if req.url.path.endswith("/getFile"):
                return httpx.Response(200, json={"ok": True, "result": {"file_path": "documents/file_5.docx"}})
            if req.method == "GET":
                self.assertEqual(req.url.path, "/file/bot123:test/documents/file_5.docx")
                return httpx.Response(200, content=word())
            self.assertIn(b'name="document"', req.content)
            self.assertIn(b'CV.pdf', req.content)
            return httpx.Response(200, json={"ok": True, "result": {}})
        with httpx.Client(base_url="https://api.telegram.org/bot123:test/", transport=httpx.MockTransport(transport)) as client:
            self.assertEqual(len(call(client, "downloadCV", file_id="id")), len(word()))
            call(client, "sendDocument", filename="CV.pdf", content=b"%PDF", chat_id=7)

    def test_portrait_roundtrip(self):
        image = subprocess.check_output(["/usr/bin/python3", "-I", "-c",
            "import cairo,sys; s=cairo.ImageSurface(cairo.FORMAT_RGB24,160,200); "
            "c=cairo.Context(s); c.set_source_rgb(.4,.6,.8); c.paint(); s.write_to_png(sys.stdout.buffer)"])
        original = cv_documents.pdf("Exemple\n" + OLD, image)
        self.assertTrue(cv_documents.portrait(original))
        self.assertFalse(cv_documents.portrait(cv_documents.pdf(OLD)))
        self.api.side_effect = lambda method, **kw: original if method == "downloadCV" else None
        msg = {"chat": {"type": "private", "id": 7}, "from": {"id": 7},
               "document": {"file_name": "cv.pdf", "file_id": "id", "file_size": len(original)}}
        handle(self.feed, {"message": msg}, "", self.api)
        self.click(self.api.call_args.kwargs)
        self.assertTrue(cv_documents.portrait(self.send("cvpdf")["content"]))

    def test_no_model_edits_offers_skill_order(self):
        line = "- Back-end · TypeScript, Node.js, SQL, Python."
        self.source.write_text(line)
        result = self.send("cvai:4")
        self.assertIn("без ИИ", result["text"])
        self.assertIn("Back-end · Python, TypeScript, Node.js, SQL.", result["text"])
        self.assertEqual(self.source.read_text(), line)

    def test_reasons(self):
        from collections import Counter
        reasons = Counter()
        for candidate in (OLD, NEW + " 2024", NEW + " SQL"):
            self.assertFalse(cv_ai.validate({"1": OLD}, {"1": candidate}, reasons))
        self.assertEqual(len(reasons), 3)
        self.assertEqual(cv_ai.prioritize_skills("- Back-end · Python, Git, SQL.", "Python"), [])
