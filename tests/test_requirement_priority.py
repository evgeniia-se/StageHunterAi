"""Exercise how AI labels are grounded, including old cached responses."""
from unittest import TestCase
from pathlib import Path

from app.matching.profile import load_profile
from app.matching.requirements import Extraction, Requirement, details, priority_for, summary


def claimed(kind, term, quote):
    return Requirement(kind=kind, term=term, quote=quote, priority="required")


class PriorityTests(TestCase):
    def test_company_description_is_not_a_candidate_requirement(self):
        rows = [
            claimed("skill", "Python", "Our stack varies between teams and includes Python and Java."),
            claimed("skill", "GitHub", "See the project on GitHub."),
            claimed("experience", "experience", "Build better tools to improve the coding experience."),
            claimed("language", "English", "Translate our software from English to other languages."),
            claimed("skill", "React", "Notre équipe développe des applications en React."),
        ]
        for row in rows:
            with self.subTest(term=row.term):
                self.assertEqual(priority_for(row), "unclear")
        profile = load_profile(Path("config/matching.example.json"))
        result = Extraction(requirements=rows)
        self.assertNotIn("Обязательные требования", details(result, profile))
        self.assertIn("обязательных для проверки 0", summary(result, profile))
        self.assertTrue(all(item.priority == "required" for item in rows))

    def test_required_is_preserved_when_supported(self):
        for kind, term, quote in [
            ("skill", "SQL", "Maîtrise de SQL pour les analyses."),
            ("skill", "Python", "You must know Python."),
            ("skill", "Git", "Git obligatoire ; React est un plus."),
            ("language", "English", "English C1 required."),
            ("experience", "experience", "Previous experience is mandatory."),
            ("education", "Master", "Profil recherché : étudiant en Master 2 ou équivalent."),
            ("agreement", "convention de stage", "Une convention de stage est indispensable."),
        ]:
            with self.subTest(quote=quote):
                self.assertEqual(priority_for(claimed(kind, term, quote)), "required")

    def test_negated_and_optional_wording_never_creates_a_hard_requirement(self):
        for quote in ("Python is not required.", "No prior Python knowledge required.",
                      "Python non obligatoire.", "Python n’est pas requis.",
                      "Python is a bonus.", "Python est un plus.",
                      "SQL is required. Our data team uses Python.",
                      "SQL obligatoire, Python est apprécié."):
            with self.subTest(quote=quote):
                self.assertNotEqual(priority_for(claimed("skill", "Python", quote)), "required")

    def test_preference_also_needs_evidence(self):
        for quote, expected in [("Our tooling includes SQL.", "unclear"),
                                ("SQL est un plus.", "preferred"),
                                ("SQL preferred.", "preferred")]:
            item = Requirement(kind="skill", term="SQL", quote=quote, priority="preferred")
            self.assertEqual(priority_for(item), expected)
