#!/usr/bin/env python3
"""Holt Tageswerte aus der Garmin Personal API: Schlaf, Ruhepuls, Stress,
Schritte, Intensitaetsminuten, Kalorien, VO2max und die hinterlegten Pulszonen.

- Schluessel aus GARMIN_PERSONAL_API_KEY (in der Action: Secret GARMIN_API).
- Gespeichert werden nur Tageswerte, keine Verlaeufe ueber den Tag oder die Nacht.
- Ausgabe: data/health.json, Tage nach Datum. Neue Werte ersetzen alte desselben Tages.

Optional: START_DATE=JJJJ-MM-TT. Ohne Angabe: 7 Tage vor dem neuesten gespeicherten
Tag, beim ersten Lauf ab 2025-01-01. Abgerufen wird in Fenstern von 14 Tagen.
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_garmin as fg  # noqa: E402

OUT = os.environ.get("HEALTH_OUT", os.path.join("data", "health.json"))
DEFAULT_START = "2025-01-01"
OVERLAP_DAYS = 7
FENSTER_TAGE = 14
PAUSE = float(os.environ.get("HEALTH_PAUSE", "0.3"))

SLEEP = "/sleep-service/sleep/dailySleepSummariesByDate"
SUMMARY = "/usersummary-service/v2/dailysummaries"
VO2 = "/metrics-service/metrics/maxmet/daily/{a}/{b}"
ZONES = "/biometric-service/heartRateZones/v2"


def hole(pfad, token, was, params=None):
    url = fg.BASE + pfad + (("?" + urllib.parse.urlencode(params)) if params else "")
    req = urllib.request.Request(
        url, headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
    body = fg.http_call(req, was)
    time.sleep(PAUSE)
    try:
        return json.loads(body) if body.strip() else None
    except json.JSONDecodeError:
        fg.fail(f"{was}: Antwort ist kein gueltiges JSON.")


def tief(d, *keys):
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def minuten(sek):
    return round(sek / 60) if isinstance(sek, (int, float)) else None


def hhmm(v):
    """Uhrzeit aus Epoch-Millisekunden oder ISO-Text. Format ist nicht bestaetigt."""
    try:
        if isinstance(v, (int, float)):
            return dt.datetime.fromtimestamp(v / 1000, dt.timezone.utc).strftime("%H:%M")
        if isinstance(v, str):
            return dt.datetime.fromisoformat(v.replace("Z", "+00:00")).strftime("%H:%M")
    except (ValueError, OverflowError, OSError):
        pass
    return None


def sauber(d):
    return {k: v for k, v in d.items() if v is not None}


def schlaf(items):
    out = {}
    for s in items if isinstance(items, list) else []:
        tag = s.get("calendarDate") if isinstance(s, dict) else None
        if not tag:
            continue
        out[tag] = sauber({
            "schlaf_min": minuten(s.get("sleepTimeSeconds")),
            "tief_min": minuten(s.get("deepSleepSeconds")),
            "leicht_min": minuten(s.get("lightSleepSeconds")),
            "rem_min": minuten(s.get("remSleepSeconds")),
            "wach_min": minuten(s.get("awakeSleepSeconds")),
            "bett": hhmm(s.get("sleepStartTimestampLocal")),
            "auf": hhmm(s.get("sleepEndTimestampLocal")),
        })
    return out


def tageswerte(antwort):
    items = antwort.get("data") if isinstance(antwort, dict) else None
    out = {}
    for s in items if isinstance(items, list) else []:
        tag = s.get("calendarDate") if isinstance(s, dict) else None
        if not tag:
            continue
        out[tag] = sauber({
            "ruhepuls": tief(s, "heartRate", "restingValue"),
            "stress": tief(s, "stress", "avgLevel"),
            "schritte": tief(s, "movement", "steps"),
            "kcal": tief(s, "calories", "burnedTotal"),
            "int_mod": tief(s, "intensityMinutes", "moderate"),
            "int_vig": tief(s, "intensityMinutes", "vigorous"),
        })
    return out


def vo2max(items):
    out = {}
    for s in items if isinstance(items, list) else []:
        g = s.get("generic") if isinstance(s, dict) else None
        tag = g.get("calendarDate") if isinstance(g, dict) else None
        wert = g.get("vo2MaxPreciseValue") if tag else None
        if tag and isinstance(wert, (int, float)):
            out[tag] = {"vo2max": round(wert, 1)}
    return out


def profil(items):
    out = []
    for z in items if isinstance(items, list) else []:
        if not isinstance(z, dict):
            continue
        out.append(sauber({
            "sport": z.get("sport"), "max": z.get("maxHeartRateUsed"),
            "schwelle": z.get("lactateThresholdHeartRateUsed"),
            "ruhe": z.get("restingHeartRateUsed"),
            "zonen": [z.get(f"zone{i}Floor") for i in range(1, 6)],
        }))
    return out


def lade_vorhandene():
    try:
        with open(OUT, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and isinstance(d.get("tage"), dict) else {"tage": {}}
    except (OSError, json.JSONDecodeError):
        return {"tage": {}}


def startdatum(vorhanden):
    explizit = os.environ.get("START_DATE", "").strip()
    if explizit:
        try:
            return dt.date.fromisoformat(explizit)
        except ValueError:
            fg.fail("START_DATE muss das Format JJJJ-MM-TT haben, z. B. 2025-01-01.")
    if vorhanden["tage"]:
        return dt.date.fromisoformat(max(vorhanden["tage"])) - dt.timedelta(days=OVERLAP_DAYS)
    return dt.date.fromisoformat(DEFAULT_START)


def main():
    key = os.environ.get("GARMIN_PERSONAL_API_KEY", "").strip()
    if not key:
        fg.fail("GARMIN_PERSONAL_API_KEY ist nicht gesetzt.")
    vorhanden = lade_vorhandene()
    start, ende = startdatum(vorhanden), dt.date.today()
    print(f"Zeitraum: {start} bis {ende} (bereits gespeichert: {len(vorhanden['tage'])} Tage)")
    token = fg.get_token(key)

    tage = dict(vorhanden["tage"])
    zonen = vorhanden.get("pulszonen", [])

    def speichern():
        os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump({"tage": dict(sorted(tage.items())), "pulszonen": zonen},
                      f, ensure_ascii=False, indent=0, sort_keys=True)

    t = start
    while t <= ende:
        bis = min(t + dt.timedelta(days=FENSTER_TAGE - 1), ende)
        a, b = t.isoformat(), bis.isoformat()
        p = {"startDate": a, "endDate": b}
        fenster = {}
        for quelle in (schlaf(hole(SLEEP, token, f"Schlaf {a}", p)),
                       tageswerte(hole(SUMMARY, token, f"Tageswerte {a}", p)),
                       vo2max(hole(VO2.format(a=a, b=b), token, f"VO2max {a}"))):
            for tag, werte in quelle.items():
                fenster.setdefault(tag, {}).update(werte)
        for tag, werte in fenster.items():
            if werte:
                tage[tag] = {**tage.get(tag, {}), **werte}
        speichern()          # nach jedem Fenster: bricht ein Lauf ab, geht nichts verloren
        t = bis + dt.timedelta(days=1)
    zonen = profil(hole(ZONES, token, "Pulszonen")) or zonen
    speichern()
    ergebnis = {"tage": tage}

    def anzahl(feld):
        return sum(1 for w in ergebnis["tage"].values() if feld in w)
    print(f"Gespeichert: {len(ergebnis['tage'])} Tage, neuester: {max(ergebnis['tage']) if ergebnis['tage'] else '-'}")
    print("Tage mit: " + ", ".join(f"{k} {anzahl(k)}" for k in
          ("schlaf_min", "ruhepuls", "stress", "schritte", "vo2max")))


if __name__ == "__main__":
    main()
