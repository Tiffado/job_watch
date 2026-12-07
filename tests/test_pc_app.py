"""Tests de l'appli PC : modèle, synchronisation GitHub, interface Streamlit.

Lancer : python -m unittest discover -s tests
Les tests d'interface demandent Streamlit (environnement .venv) ; sans lui, ils
sont ignorés.
"""

import base64
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pc_app"))

import model  # noqa: E402
import store  # noqa: E402

TODAY = date(2026, 12, 2)
FEED = [
    {"id": "a", "company": "Valiuz", "title": "Data engineer F/H", "url": "https://a", "first_seen": "2026-12-01", "status": "new"},
    {"id": "b", "company": "JEMS", "title": "Data Engineer (100% télétravail)", "url": "https://b", "first_seen": "2026-12-01", "status": "new"},
    {"id": "c", "company": "Acme", "title": "Data Engineer", "url": "https://c", "first_seen": "2026-11-30", "status": "new"},
    {"id": "d", "company": "Neuf", "title": "Data Engineer", "url": "https://d", "first_seen": "2026-12-02", "status": "new"},
    {"id": "e", "company": "Sopra", "title": "Consultant Data", "url": "https://e", "first_seen": "2026-11-20", "status": "applied"},
    {"id": "f", "company": "Sii", "title": "Data Engineer", "url": "https://f", "first_seen": "2026-11-29", "status": "new"},
    {"id": "g", "company": "Noveo", "title": "Data Engineer", "url": "https://g", "first_seen": "2026-11-28", "status": "new"},
]
MATCHES = {"updated": "2026-12-01", "matches": {
    "a": {"level": "fort", "analysis": "Lille, CDI", "tags": {"city": "Lille", "work_mode": "hybrid", "esn": False, "english": False}},
    "b": {"level": "moyen", "analysis": "100 % télétravail", "tags": {"city": None, "work_mode": "remote", "esn": True, "english": False}},
    "c": {"level": "faible", "analysis": "Paris", "tags": {"city": "Paris", "work_mode": "hybrid", "esn": False, "english": True}},
    "f": {"level": "moyen", "analysis": "Lille, CDI 38 à 45 k€", "tags": {"city": "Lille", "contracts": ["cdi"], "salary_k": [38, 45]}},
    "g": {"level": "moyen", "analysis": "Lille, TJM 430-450 €", "tags": {"city": "Lille", "contracts": ["freelance", "cdi"],
                                                                         "salary_k": [45, 45], "tjm": [430, 450]}},
}}
SUIVI = {"e": {"stage": "postulé", "applied_on": "2026-11-20", "notes": "relancer Paul"}}


def rows():
    return model.build_offers(FEED, MATCHES, SUIVI)


class ModelTest(unittest.TestCase):
    def ids(self, **filters):
        return [r["id"] for r in model.apply_filters(rows(), **filters)]

    def test_to_sort_view_hides_dismissed_and_sorts_by_level(self):
        self.assertEqual(self.ids(view="À trier"), ["a", "b", "f", "g", "d"])  # c (faible) masquée ; d pas encore analysée

    def test_dismissed_view(self):
        self.assertEqual(self.ids(view="Écartées par le verdict"), ["c"])

    def test_filters(self):
        self.assertEqual(self.ids(view="À trier", modes=["remote"]), ["b"])
        self.assertEqual(self.ids(view="À trier", esn="Hors ESN"), ["a", "f", "g", "d"])
        self.assertEqual(self.ids(view="À trier", cities=["Lille"]), ["a", "f", "g"])
        self.assertEqual(self.ids(view="Toutes", text="paul"), ["e"])  # recherche aussi dans les notes

    def test_pay_minimums(self):
        # f : CDI 38-45 k€ sous 47 k€ -> masquée ; g : CDI 45 k€ mais TJM 430-450 € >= 400 -> gardée ;
        # a, b, d : rémunération non indiquée -> gardées.
        self.assertEqual(self.ids(view="À trier", pay_minimums=(47, 400)), ["a", "b", "g", "d"])
        self.assertEqual(self.ids(view="À trier", pay_minimums=(47, 500)), ["a", "b", "d"])
        self.assertEqual(self.ids(view="À trier", pay_known_only=True), ["f", "g"])

    def test_open_ended_pay_range(self):
        self.assertTrue(model.reaches([44, None], 47))   # "à partir de 44 k€"
        self.assertFalse(model.reaches([None, 45], 47))  # "jusqu'à 45 k€"
        self.assertTrue(model.reaches([45, 50], 47))
        self.assertEqual(model.pay_label({"salary_k": [44, None], "tjm": [430, 450]}), "dès 44 k€ · TJM 430–450 €")

    def test_priority_employer_shown_first_whatever_the_level(self):
        matches = {"matches": {**MATCHES["matches"], "c": {**MATCHES["matches"]["c"], "tags": {"priority": True}}}}
        rows_ = model.build_offers(FEED, matches, SUIVI)
        self.assertEqual([r["id"] for r in model.apply_filters(rows_, view="À trier")][0], "c")  # faible mais prioritaire
        self.assertEqual(model.level_label(next(r for r in rows_ if r["id"] == "c")), "⭐ ●○○ Faible")

    def test_follow_up_due_ten_days_after_application(self):
        offer = next(r for r in rows() if r["id"] == "e")
        self.assertEqual(model.follow_up_date(offer), "2026-11-30")
        self.assertTrue(model.needs_follow_up(offer, TODAY))
        self.assertEqual(model.counters(rows(), TODAY)["À relancer"], 1)

    def test_set_follow_up_dates_application_and_clears_empty_record(self):
        suivi = {}
        model.set_follow_up("a", {"stage": "postulé", "notes": ""}, TODAY)(suivi)
        self.assertEqual(suivi["a"]["applied_on"], "2026-12-02")
        model.set_follow_up("a", {"stage": "", "notes": "", "contact": ""}, TODAY)(suivi)
        self.assertNotIn("a", suivi)

    def test_stage_puts_offer_in_android_applied_tab(self):
        self.assertEqual(model.status_for_stage("entretien", "saved"), "applied")
        self.assertEqual(model.status_for_stage("", "saved"), "saved")


class FakeResponse:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeGitHub:
    """Contents API en mémoire ; on peut simuler une écriture concurrente."""

    def __init__(self, data):
        self.version, self.data, self.headers = 1, data, {}
        self.before_next_put = None

    def get(self, url, params=None, timeout=None):
        content = base64.b64encode(json.dumps(self.data).encode()).decode()
        return FakeResponse(200, {"content": content, "sha": f"v{self.version}"})

    def put(self, url, json=None, timeout=None):
        if self.before_next_put:
            self.before_next_put(), setattr(self, "before_next_put", None)
        if json.get("sha") != f"v{self.version}":
            return FakeResponse(409)
        self.data = __import__("json").loads(base64.b64decode(json["content"]))
        self.version += 1
        return FakeResponse(200, {"content": {"sha": f"v{self.version}"}})


class SyncTest(unittest.TestCase):
    def test_update_retries_on_conflict_without_losing_the_other_write(self):
        github = FakeGitHub([{"id": "a", "status": "new"}, {"id": "b", "status": "new"}])
        feed = store.GitHubJsonFile("job_watch", "jobs_feed.json", "token", session=github)

        def phone_writes_meanwhile():  # le téléphone supprime b pendant l'écriture du PC
            github.data[1]["status"] = "deleted"
            github.version += 1
        github.before_next_put = phone_writes_meanwhile

        feed.update(model.set_status("a", "saved"), "test")
        self.assertEqual([e["status"] for e in github.data], ["saved", "deleted"])

    def test_missing_file_gives_default(self):
        class NotFound(FakeGitHub):
            def get(self, url, params=None, timeout=None):
                return FakeResponse(404)
        suivi = store.GitHubJsonFile("job_watch_data", "suivi.json", "token", session=NotFound({}))
        self.assertEqual(suivi.load(default={}), ({}, None))


try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None


@unittest.skipIf(AppTest is None, "Streamlit absent : lancer avec .venv")
class InterfaceTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        base = Path(self.dir.name)
        for name, data in (("jobs_feed.json", FEED), ("matches.json", MATCHES), ("suivi.json", SUIVI)):
            (base / name).write_text(json.dumps(data), encoding="utf-8")
        os.environ["JOB_WATCH_LOCAL_DIR"] = self.dir.name
        self.app = AppTest.from_file(str(ROOT / "pc_app" / "app.py"), default_timeout=30)
        self.app.run()

    def tearDown(self):
        os.environ.pop("JOB_WATCH_LOCAL_DIR", None)
        self.dir.cleanup()

    def test_starts_on_to_sort_view_with_counters(self):
        self.assertFalse(self.app.exception)
        metrics = {m.label: m.value for m in self.app.metric}
        self.assertEqual(metrics["À trier"], "5")
        self.assertEqual(metrics["À relancer"], "1")
        self.assertEqual(len(self.app.dataframe[0].value), 4)  # f masquée par le minimum de 47 k€

    def test_filters_and_views(self):
        self.app.sidebar.radio[1].set_value("Hors ESN").run()  # radio 0 = vue, 1 = ESN
        self.assertEqual(list(self.app.dataframe[0].value["Société"]), ["Valiuz", "Noveo", "Neuf"])
        self.app.sidebar.radio[0].set_value("Candidatures").run()
        self.assertEqual(list(self.app.dataframe[0].value["Étape"]), ["postulé"])
