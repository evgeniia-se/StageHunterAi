import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from app.config import Search
from app.main import main
from app.matching.profile import load_profile, Profile
from app.matching.ranking import assess, rank_jobs
from app.matching.signals import skill_mentions, pay_finding, role_family
from pydantic import ValidationError

NOW = datetime(2026, 12, 21, tzinfo=timezone.utc)
SEARCH = Search(locations=["Paris", "Île-de-France", "Ivry-sur-Seine"],
                roles=["data", "software", "analyst", "developer", "AI", "QA", "reporting", "dataviz"])


def job(**kwargs):
    return dict(id=1, title="Stage Data Analyst", company="Example", location="Paris",
                url="https://example.invalid/job", provider="greenhouse", status="active",
                contract_hint="", description="Python, SQL", description_complete=True,
                published_at=NOW.isoformat(), last_seen_at=NOW.isoformat()) | kwargs


class MatchingTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile(Path("config/matching.example.json"))

    def assess(self, **kw):
        return assess(job(**kw), SEARCH, self.profile, now=NOW)

    def test_strong_fit(self):
        r = self.assess()
        self.assertEqual(r.view, "shortlist")
        self.assertEqual(r.matched_skills, ["Python", "SQL"])
        self.assertEqual(r.score, sum(r.components.values()))
        self.assertLessEqual(r.score, 100)

    def test_closed_never_resurrected(self):
        r = self.assess(status="closed", description="Gratification 1200 € brut/mois")
        self.assertEqual(r.view, "excluded")

    def test_apprenticeship_not_internship(self):
        self.assertEqual(self.assess(title="Alternance Data Analyst", contract_hint="Intern").view, "excluded")

    def test_mixed_contract(self):
        self.assertEqual(self.assess(title="Stage ou alternance Data Analyst").view, "review")

    def test_degree_risk_not_hard_rejection(self):
        r = self.assess(description="Vous préparez un Bac+5 en école de commerce. SQL.")
        self.assertEqual(r.view, "shortlist")
        self.assertEqual(r.education["kind"], "check_42")

    def test_final_year(self):
        self.assertEqual(self.assess(title="Stage de fin d’études Data Analyst").view, "shortlist")

    def test_english_gap(self):
        r = self.assess(description="English B2 required. Python.")
        self.assertEqual(r.view, "review")
        self.assertEqual(r.languages[0]["kind"], "language_gap")

    def test_unknown_language_not_inferred(self):
        self.assertEqual(self.assess(description="Python SQL").languages, [])

    def test_partial_description_review(self):
        r = self.assess(description_complete=False)
        self.assertEqual(r.view, "review")
        self.assertLessEqual(r.components["skills"], 15)

    def test_stale_status(self):
        self.assertEqual(self.assess(last_seen_at=(NOW-timedelta(days=8)).isoformat()).view, "review")

    def test_unknown_status(self):
        self.assertEqual(self.assess(status="unknown").view, "review")

    def test_invalid_future_last_seen(self):
        self.assertEqual(self.assess(last_seen_at=(NOW+timedelta(days=1)).isoformat()).view, "review")

    def test_unknown_publication_not_fresh(self):
        self.assertEqual(self.assess(published_at=None).components["freshness"], 5)

    def test_foreign_paris(self):
        self.assertEqual(self.assess(location="Paris, Texas").view, "review")

    def test_reporting_role(self):
        self.assertEqual(self.assess(title="Stage Reporting Analyst").role, "data_analysis")
        self.assertEqual(self.assess(title="Stage Reporting Analyst").view, "shortlist")

    def test_advanced_ml_reserve(self):
        self.assertEqual(self.assess(title="Stage Data Scientist").view, "reserve")

    def test_learning_and_gaps(self):
        r = self.assess(description="SQL, Next.js, Power BI, PostgreSQL, Tableau Software")
        self.assertEqual(r.matched_skills, ["SQL"])
        self.assertCountEqual(r.learning_skills, ["Next.js", "Tableau"])
        self.assertCountEqual(r.undocumented_skills, ["Power BI", "PostgreSQL"])

    def test_exact_skill_names(self):
        self.assertCountEqual(skill_mentions("C++ C# NoSQL JavaScript Tableau de bord", []),
                              ["C++", "C#", "NoSQL", "JavaScript"])

    def test_no_skill_evidence_is_neutral(self):
        r = self.assess(description="")
        self.assertEqual(r.components["skills"], 10)

    def test_pay_below_reserve(self):
        r = self.assess(description="Gratification : 1 400 € brut par mois.")
        self.assertEqual(r.view, "reserve")
        self.assertEqual(r.pay["status"], "below_target")

    def test_pay_above(self):
        self.assertEqual(self.assess(description="Rémunération : 2 000 € brut/mois").pay["status"], "at_target")

    def test_pay_net_and_gross_not_converted(self):
        self.assertEqual(pay_finding("Salary: 1500 € net/month", 1800, 1400).status, "at_target")
        self.assertEqual(pay_finding("Salary: 1500 €/month", 1800, 1400).status, "basis_unknown")

    def test_pay_range_and_non_salary(self):
        self.assertEqual(pay_finding("Salaire 1500 à 2000 € brut/mois", 1800, 1400).status, "range_crosses_target")
        self.assertEqual(pay_finding("Budget 2000 € brut/mois", 1800, 1400).status, "unknown")
        self.assertEqual(pay_finding("Gratification 25 000 € brut/an", 1800, 1400).status, "unknown")

    def test_multiple_amounts_unknown(self):
        self.assertEqual(pay_finding("Salaire 1500 € brut/mois. Prime 200 € brut/mois.", 1800, 1400).status, "unknown")

    def test_roles(self):
        self.assertEqual(role_family("Stage Business Data Analyst"), "data_analysis")
        self.assertEqual(role_family("Stage Data Engineer"), "data_engineering")
        self.assertEqual(role_family("Stage Développeur agentique"), "ai_automation")

    def test_order_and_no_mutation(self):
        rows = [job(id=2, status="closed"), job(id=1), job(id=3, description="SQL, Power BI")]
        before = json.dumps(rows)
        ranked = rank_jobs(rows, SEARCH, self.profile, now=NOW)
        self.assertEqual([x.id for x in ranked], [1, 3, 2])
        self.assertEqual(json.dumps(rows), before)

    def test_invalid_profile(self):
        with self.assertRaises(ValidationError):
            Profile.model_validate(self.profile.model_dump() | {"skills": ["SQL"], "learning": ["sql"]})

    def test_cli_end_to_end_and_database_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp)/"demo.db"
            with patch("app.main.DEMO_DB", db), redirect_stdout(StringIO()):
                self.assertEqual(main(["demo"]), 0)
            import sqlite3
            with sqlite3.connect(db) as conn:
                before = list(conn.iterdump())
            out = StringIO()
            with patch("app.main.DEMO_DB", db), redirect_stdout(out):
                self.assertEqual(main(["rank", "--demo", "--json", "--view", "all"]), 0)
            result = json.loads(out.getvalue())
            self.assertTrue(result["demo"])
            self.assertEqual(sum(result["counts"].values()), 7)
            self.assertEqual(len(result["results"]), 7)
            with sqlite3.connect(db) as conn:
                self.assertEqual(list(conn.iterdump()), before)

    def test_senior_examples(self):
        for title in ["Senior Lead Data Analyst", "Staff Software Engineer",
                      "Senior Product Engineer", "Senior Machine Learning Engineer"]:
            with self.subTest(title=title):
                self.assertEqual(self.assess(title=title).view, "excluded")

    def test_theodo(self):
        r = self.assess(title="Software Engineer Fullstack - Stage de fin d'études Paris",
                        provider="lever", published_at="2024-11-28T10:32:28+00:00")
        self.assertEqual((r.view, r.date_kind), ("shortlist", "created"))
        self.assertEqual(r.education["kind"], "check_42")
        self.assertTrue(any("90 days" in reason for reason in r.reasons))

    def test_doctolib_reserve(self):
        r = self.assess(title="Software Engineering Intern - Fullstack",
                        description="Final year. Compensation: 1500€ gross per month")
        self.assertEqual(r.view, "reserve")

    def test_missing_contract_ml(self):
        self.assertEqual(self.assess(title="Data Scientist").view, "review")

    def test_conflicting_title(self):
        self.assertEqual(self.assess(title="Senior Data Analyst Intern").view, "review")

    def test_education_does_not_override_gap(self):
        self.assertEqual(self.assess(description="M2 English C1").view, "review")

    def test_review_order(self):
        rows = rank_jobs([job(title="Data Analyst"), job(id=2, description="", location="")],
                         SEARCH, self.profile, now=NOW)
        self.assertEqual([r.id for r in rows], [2, 1])

    def test_lever_creation_no_publication_bonus(self):
        self.assertEqual(self.assess(provider="lever").components["freshness"], 5)
