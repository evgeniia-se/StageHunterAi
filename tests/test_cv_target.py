import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.cv_target import signature, tailor


class TargetTests(unittest.TestCase):
    def test_role_changes_and_stale_profile(self):
        text = "Name\nTitle\nIntro\nProjects\nLanguages"
        with TemporaryDirectory() as tmp:
            profile = Path(tmp)/"target.json"
            profile.write_text(json.dumps(dict(source=signature(text), title=1, intro=2, start=3, end=4,
                themes=[dict(patterns=[role], lead=role, name=role, intro="Chez {company} " + role)
                        for role in ["software", "data"]],
                groups=["- SQL", "- Python"], projects=[dict(id=k, default=k, variants=[
                    dict(patterns=[k], text=k+" project")]) for k in ["data", "software"]])))
            job = dict(title="Stage Software", description="Python", company="Example")
            result, _ = tailor(text, job, profile)
            self.assertIn("Chez Example software", result)
            self.assertLess(result.index("software project"), result.index("data"))
            self.assertTrue(result.endswith("Languages\n"))
            self.assertIsNone(tailor(text+"changed", job, profile))
            job.update(title="Stage Data", description="SQL")
            result, _ = tailor(text, job, profile)
            self.assertIn("Chez Example data", result)
            self.assertLess(result.index("data project"), result.index("software"))
            self.assertLess(result.index("- SQL"), result.index("- Python"))
