#!/usr/bin/env python3
"""Test fuer scripts/probe_health.py gegen einen lokalen Schein-Server
(keine echte Garmin-Verbindung). Aufruf im Repo-Hauptordner: python tests/test_probe.py"""
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HIER), "scripts"))
import fetch_garmin as fg  # noqa: E402
import probe_health as ph  # noqa: E402

GEHEIM = "GEHEIM123"
AUFRUFE = []


class Schein(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def antwort(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.antwort(200, {"access_token": "tok-" + GEHEIM})

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        AUFRUFE.append(self.path)
        p = u.path
        if p.endswith("dailySleepSummariesByDate"):
            if "startDate" in q and "endDate" in q:
                return self.antwort(200, [{"schlaf": {"dauer": GEHEIM, "score": 80}, "x": None}])
            return self.antwort(400, {"message": "Missing parameter startDate"})
        if p.endswith("sleep/dailySleep"):
            return self.antwort(200, {}) if "calendarDate" in q or "date" in q else self.antwort(404, {})
        if p.endswith("dailyHeartRate"):
            return self.antwort(200, {"restingHeartRate": GEHEIM}) if "calendarDate" in q else self.antwort(400, {})
        if "usersummary/daily" in p:
            return self.antwort(404, {"message": "nicht gefunden"})
        if "stats/stress/daily" in p:
            return self.antwort(200, [{"werte": {"stress": GEHEIM}}, {"werte": {"stress": None}}])
        if "bodyBattery" in p:
            return self.antwort(200, [{"b": GEHEIM}]) if "calendarDate" in q else self.antwort(200, [])
        if "maxmet" in p:
            return self.antwort(403, {"message": "kein Zugriff"})
        if "fitnessage" in p:
            return self.antwort(200, {"fitnessAge": GEHEIM})
        if "weight-service" in p:
            return self.antwort(429, {"message": "zu viele Anfragen"})
        self.antwort(404, {})


class ProbeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Schein)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % cls.srv.server_port
        fg.BASE = base
        fg.TOKEN_URL = base + "/token"
        ph.PAUSE = 0
        cls.out = os.path.join(tempfile.mkdtemp(), "probe.json")
        ph.OUT = cls.out
        os.environ["GARMIN_PERSONAL_API_KEY"] = "key-" + GEHEIM
        buf = io.StringIO()
        with redirect_stdout(buf):
            ph.main()
        cls.log = buf.getvalue()
        cls.res = json.load(open(cls.out, encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_varianten_werden_durchprobiert(self):
        s = self.res["schlaf_tage"]
        self.assertEqual(s["variante"], "/sleep-service/sleep/dailySleepSummariesByDate?startDate={a}&endDate={b}")
        self.assertIn("[].schlaf.dauer", s["felder"])
        self.assertEqual(s["felder"]["[].schlaf.dauer"]["gefuellt"], 1)
        self.assertEqual(s["felder"]["[].x"]["gefuellt"], 0)

    def test_leere_antwort_stoppt_nicht(self):
        self.assertIn("calendarDate", self.res["body_battery"]["variante"])  # erste Variante war leer
        self.assertEqual(self.res["schlaf_detail"]["ergebnis"], "leer")

    def test_fehlercodes(self):
        self.assertEqual(self.res["tageszusammenfassung"]["ergebnis"], "kein Treffer")
        self.assertEqual(self.res["vo2max"]["ergebnis"], "kein Treffer")
        self.assertEqual(self.res["vo2max"]["versuche"][0]["status"], 403)

    def test_abruflimit_bricht_ab(self):
        self.assertIn("_abbruch", self.res)
        self.assertNotIn("pulszonen", self.res)
        self.assertEqual(self.res["gewicht"]["versuche"][0]["status"], 429)

    def test_keine_werte_und_kein_schluessel(self):
        text = open(self.out, encoding="utf-8").read()
        for s in (text, self.log):
            self.assertNotIn(GEHEIM, s)

    def test_datumsplatzhalter_nicht_aufgeloest(self):
        self.assertNotIn("20", self.res["schlaf_tage"]["variante"])
        self.assertTrue(any("startDate=" in a for a in AUFRUFE))


if __name__ == "__main__":
    unittest.main(verbosity=2)
