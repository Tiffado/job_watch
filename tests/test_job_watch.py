"""Tests des filtres et de la mise à jour du feed (sans réseau).

Lancer : python -m unittest discover -s tests
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import job_watch as jw  # noqa: E402


def job(title, location="", remote=None, **extra):
    return {"title": title, "url": f"https://x/{title}/{location}", "location": location, "remote": remote, **extra}


class TitleFilterTest(unittest.TestCase):
    def test_keeps_data_engineering_roles(self):
        for title in ["Data Engineer", "Ingénieur Data (H/F)", "Senior Data Platform Engineer",
                      "Analytics Engineer - Data", "Consultant Data", "Big Data Engineer"]:
            self.assertTrue(jw.matches_keywords(title), title)

    def test_rejects_other_roles(self):
        for title in ["Senior Data Scientist", "Data Analyst", "Director, Data Partnerships",
                      "Account Executive, Unstructured Data", "Data Center Controls Engineer",
                      "Coordinateur Maintenance en Datacentre", "Data Engineer Intern", "Product Owner Data",
                      "Junior Data Engineer (f/h/n)", "Data Platform Engineering Manager"]:
            self.assertFalse(jw.matches_keywords(title), title)

    def test_all_data_roles_option(self):
        source = {"name": "P", "location": "any", "roles": "all_data"}
        for title in ["Senior Data Analyst - Acquisition", "Senior Data Engineer - Analytics", "Data Product Manager"]:
            self.assertTrue(jw.is_relevant(job(title, "Paris"), source), title)
        for title in ["Analytics Engineer", "Backend Engineer", "Data Analyst Intern"]:
            self.assertFalse(jw.is_relevant(job(title, "Paris"), source), title)


class LocationFilterTest(unittest.TestCase):
    source = {"name": "S", "type": "lever"}

    def test_lille_area_kept_even_without_remote(self):
        self.assertTrue(jw.is_relevant(job("Data Engineer", "Villeneuve-d'Ascq, France", remote=False), self.source))
        self.assertTrue(jw.is_relevant(job("Lead Data Engineer Lille", ""), self.source))

    def test_full_remote_open_from_france_kept(self):
        for location in ["France", "Europe", "EMEA Only", "Anywhere in the World", "Paris, France"]:
            self.assertTrue(jw.is_relevant(job("Data Engineer", location, remote=True), self.source), location)

    def test_remote_elsewhere_rejected(self):
        for location in ["USA Only", "Germany", "UK", "Remote (Atlanta)", ""]:
            self.assertFalse(jw.is_relevant(job("Data Engineer", location, remote=True), self.source), location)

    def test_hybrid_or_onsite_outside_lille_rejected(self):
        self.assertFalse(jw.is_relevant(job("Data Engineer", "Paris, France", remote=False), self.source))
        self.assertFalse(jw.is_relevant(job("Data Engineer", "Paris, France hybride"), self.source))

    def test_remote_detected_in_text_when_unknown(self):
        self.assertTrue(jw.is_relevant(job("Data Engineer", "France", snippet="Poste en full remote"), self.source))

    def test_lille_only_ignores_remote(self):
        esn = {"name": "ESN", "type": "smartrecruiters", "lille_only": True}
        self.assertFalse(jw.is_relevant(job("Data Engineer", "Toulouse, France", remote=True), esn))
        self.assertTrue(jw.is_relevant(job("Data Engineer", "Lille, France", remote=False), esn))


class UpdateFeedTest(unittest.TestCase):
    def run_update(self, feed, online, sources):
        return jw.update_feed(feed, sources, fetch=lambda s: online[s["name"]], today="2026-12-01")

    def test_failed_or_keyless_source_changes_nothing(self):
        feed = [{"id": "a1", "company": "A", "title": "Data Engineer", "url": "a1", "first_seen": "x", "status": "new"}]
        out, new = self.run_update(feed, {"A": None}, [{"name": "A", "type": "lever"}])
        self.assertEqual(out[0]["status"], "new")
        self.assertEqual(new, [])

    def test_board_offer_expires_but_search_offer_does_not(self):
        feed = [
            {"id": "a1", "company": "A", "title": "Data Engineer", "url": "a1", "first_seen": "x", "status": "new"},
            {"id": "z1", "company": "Acme", "source": "Adzuna France", "title": "Data Engineer", "url": "z1",
             "first_seen": "x", "status": "new"},
        ]
        sources = [{"name": "A", "type": "lever"}, {"name": "Adzuna France", "type": "adzuna"}]
        out, _ = self.run_update(feed, {"A": [], "Adzuna France": []}, sources)
        status = {e["id"]: e["status"] for e in out}
        self.assertEqual(status, {"a1": "expired", "z1": "new"})

    def test_same_offer_from_two_sources_kept_once(self):
        offer = job("Data Engineer (H/F)", "France", remote=True, company="Acme")
        same = dict(offer, url="https://other/1", title="Data Engineer")
        sources = [{"name": "Jobicy", "type": "jobicy"}, {"name": "Remotive", "type": "remotive"}]
        _, new = self.run_update([], {"Jobicy": [offer], "Remotive": [same]}, sources)
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0]["company"], "Acme")
        self.assertEqual(new[0]["source"], "Jobicy")

    def test_company_name_variants_are_the_same_offer(self):
        self.assertEqual(jw.dedup_key("Scalian", "Data Engineer (H/F) - Lille"),
                         jw.dedup_key("Scalian SAS", "Data Engineer (H/F) - Lille"))
        self.assertEqual(jw.dedup_key("Decathlon Technology", "Data Engineer Confirmed - Core Data Product(f/m/d)"),
                         jw.dedup_key("Decathlon Digital FR", "Data Engineer Confirmed - Core Data Product (f/m/d)"))
        self.assertEqual(jw.dedup_key("Groupe SII", "Data Engineer (F/H)"), jw.dedup_key("SII Group", "Data Engineer F/H"))
        self.assertNotEqual(jw.dedup_key("Capgemini", "Data Engineer"), jw.dedup_key("Scalian", "Data Engineer"))

    def test_france_version_kept_when_posted_per_country(self):
        offers = [job("Data Engineer", "Europe", remote=True), job("Data Engineer", "France", remote=True)]
        _, new = self.run_update([], {"Jobgether": offers}, [{"name": "Jobgether", "type": "lever"}])
        self.assertEqual([e["url"] for e in new], ["https://x/Data Engineer/France"])


if __name__ == "__main__":
    unittest.main()
