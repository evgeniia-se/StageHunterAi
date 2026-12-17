import unittest

from app.config import Search
from app.processing.filters import screen
from app.processing.normalizer import canonical_url, job_identity_url, plain_text

SEARCH = Search(locations=["Paris", "Île-de-France", "Ivry-sur-Seine"], roles=["data", "AI", "QA", "software"])


class ProcessingTests(unittest.TestCase):
    def test_html_script_stripped(self):
        self.assertEqual(plain_text("<p>Python &amp; SQL</p><script>hidden</script><p>Excel</p>"), "Python & SQL Excel")

    def test_known_trackers_removed_but_job_id_kept(self):
        self.assertEqual(canonical_url("https://example.invalid/jobs?id=1&utm_source=x#apply"), "https://example.invalid/jobs?id=1")

    def test_greenhouse_alias_normalized(self):
        self.assertEqual(job_identity_url("https://boards.greenhouse.io/demo/jobs/123?gh_src=x"),
                         "https://job-boards.greenhouse.io/demo/jobs/123")

    def test_generic_url_is_not_cross_source_key(self):
        self.assertIsNone(job_identity_url("https://example.invalid/careers"))

    def test_internship_postal_code(self):
        self.assertEqual(screen("Stage Data Analyst", "", "Saint-Cloud 92210", SEARCH).status, "match")

    def test_french_accents(self):
        self.assertEqual(screen("Stagiaire QA", "", "Ile-de-France", SEARCH).status, "match")

    def test_alternance_excluded(self):
        self.assertEqual(screen("Alternance Data", "", "Paris", SEARCH).status, "exclude")

    def test_mixed_contract_is_review(self):
        self.assertEqual(screen("Stage ou alternance Data", "", "Paris", SEARCH).status, "review")

    def test_unknown_location_review(self):
        self.assertEqual(screen("Stage Data", "", "", SEARCH).status, "review")

    def test_international_not_internship(self):
        self.assertEqual(screen("International Data Analyst", "", "Paris", SEARCH).status, "review")
