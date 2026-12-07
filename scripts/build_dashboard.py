#!/usr/bin/env python3
"""Baut die fertige Dashboard-Datei aus Vorlage und Garmin-Rohdaten.

Eingabe:  template/training-os.html  Dein Dashboard (Design und Rechenlogik)
          data/raw_activities.json   von scripts/fetch_garmin.py
          data/shoes.json            manuelle Schuhliste (optional)
          data/health.json           von scripts/fetch_health.py (optional)
Ausgabe:  training-os.html           Daten eingebettet, laeuft offline

Die Vorlage wird nie veraendert. Das Skript ersetzt nur vier Stellen in der Kopie:
  1. SEED       Aktivitaeten ab dem Tag der Vorlage (der Mechanismus, den das
                Dashboard schon kennt: Duplikaterkennung, Last, Fitness usw.
                rechnet das Dashboard beim Oeffnen selbst)
  2. D          nur rad.shoes, der Schuh-Hinweis unter ins sowie stand
  3. Fusszeile  zeigt "Garmin-Daten bis <Datum>"
  4. HJ         Gesundheitsdaten fuer den Tab "Erholung" (data/health.json)

Rekorde, Prognosen, Zonen und Rad-Auswertung bleiben auf dem Stand der Vorlage.
"""
import datetime as dt
import json
import os
import re
import sys

TEMPLATE = os.environ.get("TEMPLATE", os.path.join("template", "training-os.html"))
OUTPUT = os.environ.get("OUTPUT", "training-os.html")
RAW_FILE = os.environ.get("RAW_FILE", os.path.join("data", "raw_activities.json"))
SHOES_FILE = os.environ.get("SHOES_FILE", os.path.join("data", "shoes.json"))
HEALTH_FILE = os.environ.get("HEALTH_FILE", os.path.join("data", "health.json"))

# Garmin-Feld fuer die Zeit: "duration" (Timerzeit, wie "Zeit" im CSV-Export)
# oder "movingDuration" (ohne Pausen).
DAUER_FELD = "movingDuration"
SCHUH_SICHTBAR_TAGE = 90
K4_TAGE = 28

SPORT_MAP = {
    "running": "Lauf", "treadmill_running": "Lauf", "track_running": "Lauf",
    "trail_running": "Trail",
    "cycling": "Rad", "indoor_cycling": "Rad", "road_biking": "Rad",
    "mountain_biking": "Rad", "gravel_cycling": "Rad", "virtual_ride": "Rad",
    "hiking": "Wandern", "walking": "Wandern", "mountaineering": "Wandern",
    "strength_training": "Kraft",
    "skate_skiing_ws": "Sonstiges", "cross_country_skiing_ws": "Sonstiges",
    "open_water_swimming": "Sonstiges", "bouldering": "Sonstiges",
}
# Wie im Dashboard: Ski Alpin wird nicht gezaehlt.
AUSGESCHLOSSEN = {"resort_skiing", "resort_snowboarding", "alpine_skiing"}

D_RE = re.compile(r'(<script type="application/json" id="D">)(.*?)(</script>)', re.S)
HJ_RE = re.compile(r'(<script type="application/json" id="HJ">)(.*?)(</script>)', re.S)
FOOTER_ALT = "+' · Deine Trainingsdaten liegen in dieser Datei"
FOOTER_NEU = ("+(D.stand?' · Garmin-Daten bis '+D.stand:'')"
              "+' · Deine Trainingsdaten liegen in dieser Datei")


def fail(msg):
    print("FEHLER: " + msg)
    sys.exit(1)


def de(x, n=1):
    return f"{x:.{n}f}".replace(".", ",")


def js(obj, **kw):
    """JSON fuer die Einbettung in ein <script>-Element."""
    return json.dumps(obj, ensure_ascii=False, **kw).replace("</", "<\\/")


def to_record(a):
    start = a.get("startTimeLocal")
    if not isinstance(start, str) or len(start) < 16:
        return None
    typ = (a.get("activityType") or {}).get("typeKey") or "unbekannt"
    if typ in AUSGESCHLOSSEN:
        return None
    sek = a.get(DAUER_FELD) or 0
    if sek <= 0:
        return None
    sport = SPORT_MAP.get(typ, "Sonstiges")
    hr = a.get("averageHR")
    return {
        "id": str(a.get("activityId")), "typ": typ, "bekannt": typ in SPORT_MAP,
        "row": [start[:16], a.get("activityName") or typ, sport,
                round((a.get("distance") or 0) / 1000.0, 1), int(round(sek)),
                int(round(hr)) if hr else None,
                int(round(a.get("elevationGain") or 0))],
    }


def minuten(row):
    return int(row[0][11:13]) * 60 + int(row[0][14:16])


def seed_records(recs, base):
    """Aktivitaeten ab dem letzten Tag der Vorlage. Am Ueberlappungstag
    werden solche weggelassen, die schon in der Vorlage stehen."""
    cut = base["today"]
    schon = [x for x in base["log"] if x[0][:10] == cut]
    out = []
    for r in sorted(recs, key=lambda r: r["row"][0]):
        row = r["row"]
        tag = row[0][:10]
        if tag < cut:
            continue
        if tag == cut and any(
            b[2] == row[2] and abs(b[3] - row[3]) < 0.3
            and (row[3] > 0 or abs(minuten(b) - minuten(row)) < 30)
            for b in schon
        ):
            continue
        out.append(r)
    return out


def schuhstand(cfg, neu, heute, vorlage_tag):
    """km je Schuh: Stand aus der Liste plus die neuen Garmin-Aktivitaeten.
    'neu' sind genau die Aktivitaeten, die das Dashboard zusaetzlich zur
    Vorlage bekommt. Liegt 'stand' auf dem Tag der Vorlage, zaehlen alle;
    liegt er spaeter, nur die danach."""
    stand = cfg.get("stand")
    schuhe = cfg.get("schuhe") or []
    if not stand or not schuhe:
        fail("data/shoes.json braucht 'stand' (JJJJ-MM-TT) und eine Liste 'schuhe'.")
    if stand < vorlage_tag:
        print(f"Hinweis: shoes.json 'stand' ({stand}) liegt vor dem Stand der Vorlage "
              f"({vorlage_tag}). Laeufe dazwischen fehlen in der Schuhsumme.")
    manuell = {str(k): v for k, v in (cfg.get("manuell") or {}).items()}
    namen = [s["name"] for s in schuhe]
    for k, v in manuell.items():
        if v not in namen:
            print(f"Hinweis: shoes.json 'manuell': Schuh '{v}' (Aktivitaet {k}) gibt es nicht.")
    tot = {s["name"]: float(s.get("km_stand", 0)) for s in schuhe}
    last = {s["name"]: s.get("zuletzt") or "" for s in schuhe}
    k4 = {n: 0.0 for n in namen}
    unklar = 0

    def sportarten(s):
        v = s.get("sport", "Lauf")
        return [v] if isinstance(v, str) else list(v)

    for r in neu:
        tag, sport, km = r["row"][0][:10], r["row"][2], r["row"][3]
        if km <= 0 or (stand != vorlage_tag and tag <= stand):
            continue
        if r["id"] in manuell:
            name = manuell[r["id"]]
            if name not in tot:
                continue
        else:
            kand = [s for s in schuhe if sport in sportarten(s) and s["von"] <= tag
                    and (not s.get("bis") or tag <= s["bis"])]
            if not kand:
                continue
            treffer = [s for s in kand if s.get("stichwort")
                       and s["stichwort"].lower() in r["row"][1].lower()]
            if not treffer and len(kand) > 1:
                unklar += 1
            name = max(treffer or kand, key=lambda s: s["von"])["name"]
        tot[name] += km
        last[name] = max(last[name], tag)
        if (heute - dt.date.fromisoformat(tag)).days < K4_TAGE:
            k4[name] += km
    if unklar:
        print(f"Hinweis: {unklar} Aktivitaet(en) passten zu mehreren Schuhen; "
              "es zaehlt der mit dem spaetesten 'von'. Mit 'stichwort' oder "
              "'manuell' in shoes.json lenkst du das.")
    out = []
    for s in schuhe:
        bis = s.get("bis")
        if bis and (heute - dt.date.fromisoformat(bis)).days > SCHUH_SICHTBAR_TAGE:
            continue
        n = s["name"]
        out.append({"n": n, "tot": round(tot[n], 1), "last": last[n] or None,
                    "k4": round(k4[n], 1)})
    return out


def schuh_hinweis(ins, shoes):
    """Aktualisiert die Insight-Karte, die auf den Bereich 'material' zeigt."""
    if not shoes:
        return
    karte = next((i for i in ins if i.get("to") == "material"), None)
    if karte is None:
        return
    top = max(shoes, key=lambda s: s["tot"])
    n, km = top["n"], top["tot"]
    if km >= 700:
        karte["t"] = f"{n} hat die 700 km erreicht"
        karte["s"] = f"{n} steht bei {de(km)} km, die Marke 700 km ist überschritten."
        karte["w"] = 1
    elif km >= 600:
        karte["t"] = f"{n} nähert sich 700"
        karte["s"] = f"{n} steht bei {de(km)} km. Bis zur Marke 700 km sind es {de(700 - km)} km."
        karte["w"] = 1
    else:
        karte["t"] = f"{n} hat die meisten Kilometer"
        karte["s"] = f"{n} steht bei {de(km)} km, die Marke 700 km ist noch {de(700 - km)} km entfernt."
        karte["w"] = 0
    karte["v"] = f"{round(km)} km"
    karte["b"] = f"{de(km)} von 800 km · letzte 4 Wochen: {de(top['k4'])} km"
    karte["k"] = "Hinweis"


def main():
    try:
        with open(TEMPLATE, encoding="utf-8", newline="") as f:
            html = f.read()
    except OSError:
        fail(f"Vorlage {TEMPLATE} nicht gefunden.")
    m = D_RE.search(html)
    if not m:
        fail("In der Vorlage fehlt <script type=\"application/json\" id=\"D\">.")
    D = json.loads(m.group(2))

    if not os.path.exists(RAW_FILE):
        fail(f"{RAW_FILE} fehlt. Zuerst scripts/fetch_garmin.py ausfuehren.")
    with open(RAW_FILE, encoding="utf-8") as f:
        raw = json.load(f)
    recs = [r for r in (to_record(a) for a in raw if isinstance(a, dict)) if r]
    if not recs:
        fail("Keine verwertbaren Aktivitaeten in raw_activities.json.")

    neu = seed_records(recs, D)
    seed = [r["row"] for r in neu]
    i = html.find("var SEED=[")
    j = html.find("];", i)
    if i < 0 or j < 0 or "</script>" in html[i:j]:
        fail("SEED-Zeile in der Vorlage nicht gefunden.")
    html = html[:i] + "var SEED=" + js(seed, separators=(",", ":")) + ";" + html[j + 2:]

    neueste = max(r["row"][0][:10] for r in recs)
    D["stand"] = f"{neueste[8:10]}.{neueste[5:7]}.{neueste[:4]}"
    if os.path.exists(SHOES_FILE):
        try:
            with open(SHOES_FILE, encoding="utf-8") as f:
                cfg = json.load(f)
        except json.JSONDecodeError as e:
            fail(f"{SHOES_FILE} ist kein gueltiges JSON ({e}).")
        D["rad"]["shoes"] = schuhstand(cfg, neu, dt.date.fromisoformat(neueste), D["today"])
        schuh_hinweis(D.get("ins") or [], D["rad"]["shoes"])
    else:
        print(f"Hinweis: {SHOES_FILE} fehlt, Schuhe bleiben auf dem Stand der Vorlage.")
    html = D_RE.sub(lambda mm: mm.group(1) + js(D) + mm.group(3), html, count=1)

    health_info = "Gesundheitsdaten: keine (data/health.json fehlt)"
    if os.path.exists(HEALTH_FILE):
        try:
            with open(HEALTH_FILE, encoding="utf-8") as f:
                health = json.load(f)
        except json.JSONDecodeError as e:
            health = None
            print(f"Hinweis: {HEALTH_FILE} ist kein gueltiges JSON ({e}), Tab Erholung bleibt leer.")
        if health is not None:
            tage = health.get("tage") if isinstance(health, dict) else None
            if not isinstance(tage, dict) or not tage:
                print("Hinweis: health.json enthaelt keine Tage, Tab Erholung bleibt leer.")
            elif not HJ_RE.search(html):
                print("Hinweis: In der Vorlage fehlt <script id=\"HJ\">. Tab Erholung bleibt leer.")
            else:
                html = HJ_RE.sub(lambda mm: mm.group(1) + js(health, separators=(",", ":")) + mm.group(3),
                                 html, count=1)
                health_info = f"Gesundheitsdaten: {len(tage)} Tage, neuester {max(tage)}"
    else:
        print(f"Hinweis: {HEALTH_FILE} fehlt, Tab Erholung bleibt leer.")

    if html.count(FOOTER_ALT) != 1:
        print("Hinweis: Fusszeile in der Vorlage nicht gefunden, 'Garmin-Daten bis' fehlt.")
    else:
        html = html.replace(FOOTER_ALT, FOOTER_NEU)

    os.makedirs(os.path.dirname(OUTPUT) or ".", exist_ok=True)
    with open(OUTPUT, "w", encoding="utf-8", newline="") as f:
        f.write(html)

    zaehl = {}
    for row in seed:
        zaehl[row[2]] = zaehl.get(row[2], 0) + 1
    ausg = sum(1 for a in raw if isinstance(a, dict)
               and (a.get("activityType") or {}).get("typeKey") in AUSGESCHLOSSEN)
    unbek = sorted({r["typ"] for r in recs if not r["bekannt"]})
    print(f"Garmin-Aktivitaeten gelesen: {len(raw)}, davon Ski Alpin ausgelassen: {ausg}")
    print(f"Neu im Dashboard (ab {D['today']}): {len(seed)} " + json.dumps(zaehl, ensure_ascii=False))
    if unbek:
        print("Hinweis: nicht zugeordnete Sporttypen (zaehlen als Sonstiges): " + ", ".join(unbek))
    print(health_info)
    print(f"Garmin-Daten bis {D['stand']} -> {OUTPUT} ({os.path.getsize(OUTPUT) // 1024} KB)")


if __name__ == "__main__":
    main()
