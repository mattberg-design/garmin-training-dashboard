#!/usr/bin/env python3
"""Test fuer scripts/build_dashboard.py mit erfundenen Garmin-Daten.
Aufruf im Repo-Hauptordner: python tests/test_build.py"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HIER = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HIER)


def akt(i, start, typ, km, sek, hr=None, hm=0, name="Test"):
    return {"activityId": i, "startTimeLocal": start + ":00", "activityName": name,
            "activityType": {"typeKey": typ}, "distance": km * 1000.0, "duration": float(sek),
            "averageHR": hr, "elevationGain": hm}


RAW = [
    akt(1, "2026-11-10 12:00", "running", 8.0, 2400, 150, 10, "vor Vorlage"),      # vor dem Stichtag: ignoriert
    akt(2, "2026-11-14 14:44", "running", 11.1, 2800, 167, 26, "Seuil"),            # steht schon in der Vorlage
    akt(3, "2026-11-14 19:00", "running", 5.0, 1500, 140, 5, "Abendlauf"),          # neu am Ueberlappungstag
    akt(4, "2026-11-17 16:40", "running", 6.7, 2128, 154, 26, "Endurance"),
    akt(5, "2026-11-21 14:48", "cycling", 43.3, 5019, 170, 217, "Ludwigshöhe"),
    akt(6, "2026-11-22 11:43", "trail_running", 17.4, 5040, None, 700, "Trail </script> Test"),
    akt(7, "2026-12-01 14:45", "strength_training", 0, 3600, None, 0, None),
    akt(8, "2026-12-02 10:00", "resort_skiing", 30.0, 9000, 120, 50, "Ski"),        # ausgeschlossen
    akt(9, "2026-12-03 10:00", "paddling", 5.0, 3000, 100, 0, "SUP"),               # unbekannter Typ
    akt(10, "2026-12-04 14:39", "running", 8.8, 2706, None, 24, "Endurance"),
    akt(11, "2026-12-05 09:20", "running", 20.1, 6079, 160, 44, "Sortie longue"),
    akt(12, "2026-12-05 12:00", "indoor_cycling", 20.0, 3000, 130, 0, "Rolle"),
    akt(13, "2026-12-05 13:00", "running", 0, 0, 100, 0, "ohne Zeit"),              # Dauer 0: ignoriert
]


class BuildTest(unittest.TestCase):
    def lauf(self, raw, schuhe=True):
        tmp = tempfile.mkdtemp()
        rf, out = os.path.join(tmp, "raw.json"), os.path.join(tmp, "out.html")
        json.dump(raw, open(rf, "w", encoding="utf-8"))
        env = dict(os.environ, TEMPLATE=os.path.join(REPO, "template", "training-os.html"),
                   OUTPUT=out, RAW_FILE=rf,
                   SHOES_FILE=os.path.join(REPO, "data", "shoes.json") if schuhe else os.path.join(tmp, "fehlt.json"))
        p = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "build_dashboard.py")],
                           capture_output=True, text=True, env=env, cwd=REPO)
        return p, out

    def test_seed_und_daten(self):
        p, out = self.lauf(RAW)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        html = open(out, encoding="utf-8").read()
        seed = json.loads(re.search(r"var SEED=(\[.*?\]);", html).group(1).replace("<\\/", "</"))
        ids = [r[1] for r in seed]
        self.assertNotIn("vor Vorlage", ids)
        self.assertNotIn("Seuil", ids)               # Duplikat vom Ueberlappungstag
        self.assertIn("Abendlauf", ids)
        self.assertNotIn("Ski", ids)
        self.assertNotIn("ohne Zeit", ids)
        self.assertEqual(len(seed), 9, ids)
        self.assertTrue(all(len(r) == 7 for r in seed))
        sport = {r[1]: r[2] for r in seed}
        self.assertEqual(sport["Endurance"], "Lauf")
        self.assertEqual(sport["Ludwigshöhe"], "Rad")
        self.assertEqual(sport["Rolle"], "Rad")
        self.assertEqual(sport["SUP"], "Sonstiges")
        self.assertEqual(sport["strength_training"], "Kraft")   # Name fehlt: Typ als Name
        self.assertEqual(next(r for r in seed if r[1].startswith("Trail"))[2], "Trail")
        self.assertIn("paddling", p.stdout)
        self.assertEqual(html.count("</script>"), open(os.path.join(REPO, "template", "training-os.html"),
                         encoding="utf-8").read().count("</script>"))
        D = json.loads(re.search(r'id="D">(.*?)</script>', html, re.S).group(1).replace("<\\/", "</"))
        self.assertEqual(D["stand"], "05.12.2026")
        self.assertIn("Garmin-Daten bis", html)

    def test_schuhe(self):
        p, out = self.lauf(RAW)
        html = open(out, encoding="utf-8").read()
        D = json.loads(re.search(r'id="D">(.*?)</script>', html, re.S).group(1).replace("<\\/", "</"))
        s = {x["n"]: x for x in D["rad"]["shoes"]}
        self.assertNotIn("Salomon ultra glide", s)            # laenger als 90 Tage ausgemustert
        # neue Laeufe (Abendlauf am Stichtag mitgezaehlt, ohne Seuil und Rolle):
        # 5,0 + 6,7 + 8,8 + 20,1 = 40,6 -> alle auf Adidas (spaetestes 'von')
        self.assertAlmostEqual(s["Adidas evo sl atr"]["tot"], 289.7 + 40.6, places=1)
        self.assertAlmostEqual(s["Nike Zoom"]["tot"], 684.7, places=1)
        self.assertAlmostEqual(s["La Sportiva Prodigio"]["tot"], 143.1 + 17.4, places=1)
        self.assertIn("mehreren Schuhen", p.stdout)
        karte = next(i for i in D["ins"] if i["to"] == "material")
        self.assertIn("Nike Zoom", karte["t"])
        self.assertEqual(karte["v"], "685 km")

    def test_wiederholbar(self):
        _, a = self.lauf(RAW)
        _, b = self.lauf(RAW)
        self.assertEqual(open(a, encoding="utf-8").read(), open(b, encoding="utf-8").read())

    def test_fehlerfaelle(self):
        p, _ = self.lauf([])
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("FEHLER", p.stdout)
        p, _ = self.lauf(RAW, schuhe=False)
        self.assertEqual(p.returncode, 0)
        self.assertIn("fehlt.json fehlt", p.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
