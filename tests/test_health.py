#!/usr/bin/env python3
"""Test fuer scripts/fetch_health.py gegen einen lokalen Schein-Server
(keine echte Garmin-Verbindung). Aufruf im Repo-Hauptordner: python tests/test_health.py"""
import datetime as dt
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
import fetch_health as fh  # noqa: E402

AUFRUFE = []
MODE = {"fehler": None, "offset": 0}


def tage(a, b):
    d, e = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
    while d <= e:
        yield d
        d += dt.timedelta(days=1)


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
        self.antwort(200, {"access_token": "tok"})

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        AUFRUFE.append(u.path + "?" + u.query)
        if MODE["fehler"] and "sleep" in u.path:
            return self.antwort(MODE["fehler"], {"message": "nein"})
        o = MODE["offset"]
        if u.path.endswith("dailySleepSummariesByDate"):
            out = [{"calendarDate": d.isoformat(), "sleepTimeSeconds": 25200 + d.toordinal() % 5 * 600 + o,
                    "deepSleepSeconds": 3600, "lightSleepSeconds": 14400, "remSleepSeconds": 5400,
                    "awakeSleepSeconds": 600, "sleepStartTimestampLocal": 1764547200000 + 82800000,
                    "sleepEndTimestampLocal": "2026-12-02T06:45:00.0"}
                   for d in tage(q["startDate"], q["endDate"])]
            out.append({"sleepTimeSeconds": 1})          # ohne calendarDate: ignorieren
            return self.antwort(200, out)
        if u.path.endswith("v2/dailysummaries"):
            return self.antwort(200, {"data": [
                {"calendarDate": d.isoformat(), "heartRate": {"restingValue": 44 + d.toordinal() % 3},
                 "stress": {"avgLevel": 30}, "movement": {"steps": 9000, "floorsAscended": 5},
                 "calories": {"burnedTotal": 2800}, "intensityMinutes": {"moderate": 20, "vigorous": None}}
                for d in tage(q["startDate"], q["endDate"])]})
        if "maxmet" in u.path:
            a, b = u.path.split("/")[-2:]
            return self.antwort(200, [{"generic": {"calendarDate": d.isoformat(), "vo2MaxPreciseValue": 55.123},
                                       "cycling": None} for d in tage(a, b) if d.toordinal() % 3 == 0])
        if "heartRateZones" in u.path:
            return self.antwort(200, [{"sport": "RUNNING", "maxHeartRateUsed": 190,
                                       "lactateThresholdHeartRateUsed": 164, "restingHeartRateUsed": 43,
                                       "zone1Floor": 114, "zone2Floor": 133, "zone3Floor": 152,
                                       "zone4Floor": 171, "zone5Floor": 190}])
        self.antwort(404, {})


class HealthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Schein)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % cls.srv.server_port
        fg.BASE, fg.TOKEN_URL = base, base + "/token"
        fh.PAUSE = 0
        os.environ["GARMIN_PERSONAL_API_KEY"] = "key"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def lauf(self, start=None):
        fh.OUT = self.out
        os.environ.pop("START_DATE", None)
        if start:
            os.environ["START_DATE"] = start
        AUFRUFE.clear()
        buf = io.StringIO()
        with redirect_stdout(buf):
            fh.main()
        with open(self.out, encoding="utf-8") as f:
            return json.load(f), buf.getvalue()

    def setUp(self):
        self.out = os.path.join(tempfile.mkdtemp(), "health.json")
        MODE.update(fehler=None, offset=0)

    def test_erster_lauf_fenster_und_werte(self):
        heute = dt.date.today()
        start = (heute - dt.timedelta(days=20)).isoformat()
        d, log = self.lauf(start)
        fenster = [c for c in AUFRUFE if "dailySleepSummariesByDate" in c]
        self.assertEqual(len(fenster), 2)                       # 21 Tage = 14 + 7
        self.assertIn(f"startDate={start}", fenster[0])
        self.assertEqual(len(d["tage"]), 21)
        t = d["tage"][heute.isoformat()]
        self.assertEqual(t["ruhepuls"] in (44, 45, 46), True)
        self.assertEqual(t["stress"], 30)
        self.assertEqual(t["schritte"], 9000)
        self.assertNotIn("int_vig", t)                          # None wird weggelassen
        self.assertEqual(t["tief_min"], 60)
        self.assertEqual(t["auf"], "06:45")
        self.assertRegex(t["bett"], r"^\d\d:\d\d$")
        self.assertEqual(d["pulszonen"][0]["zonen"], [114, 133, 152, 171, 190])
        self.assertEqual(sum(1 for w in d["tage"].values() if "vo2max" in w), 7)

    def test_folgelauf_holt_nur_ueberlappung(self):
        heute = dt.date.today()
        self.lauf((heute - dt.timedelta(days=30)).isoformat())
        d, _ = self.lauf()
        fenster = [c for c in AUFRUFE if "dailySleepSummariesByDate" in c]
        self.assertEqual(len(fenster), 1)
        self.assertIn(f"startDate={(heute - dt.timedelta(days=7)).isoformat()}", fenster[0])
        self.assertEqual(len(d["tage"]), 31)

    def test_wiederholbar_und_ersetzen(self):
        start = (dt.date.today() - dt.timedelta(days=5)).isoformat()
        self.lauf(start)
        a = open(self.out, encoding="utf-8").read()
        self.lauf(start)
        self.assertEqual(a, open(self.out, encoding="utf-8").read())
        MODE["offset"] = 600
        d, _ = self.lauf(start)
        heute = dt.date.today().isoformat()
        self.assertGreater(d["tage"][heute]["schlaf_min"], json.loads(a)["tage"][heute]["schlaf_min"])

    def test_fehler_401(self):
        MODE["fehler"] = 401
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()) as buf:
            self.lauf((dt.date.today() - dt.timedelta(days=2)).isoformat())
        self.assertFalse(os.path.exists(self.out))

    def test_hhmm(self):
        self.assertEqual(fh.hhmm(1764547200000 + 82800000), "23:00")
        self.assertEqual(fh.hhmm("2026-12-02T06:45:00.0"), "06:45")
        self.assertIsNone(fh.hhmm("kein Datum"))
        self.assertIsNone(fh.hhmm(None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
