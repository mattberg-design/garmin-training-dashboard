#!/usr/bin/env python3
"""Probe: Welche Gesundheits-Endpunkte der Garmin Personal API antworten, und
welche Felder liefern sie? Es werden KEINE Werte gespeichert oder ausgegeben,
nur Statuscodes, Feldnamen, Typen und wie oft ein Feld gefuellt ist.

Fuer Endpunkte, deren Parameter ich nicht kenne, werden bis zu vier plausible
Schreibweisen probiert. Platzhalter: {d} = gestern, {a} = vor 7 Tagen, {b} = gestern.
Ausgabe: data/health_probe.json
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_garmin as fg  # noqa: E402

OUT = os.environ.get("PROBE_OUT", os.path.join("data", "health_probe.json"))
PAUSE = float(os.environ.get("PROBE_PAUSE", "0.4"))
MAX_PFADE = 400

ENDPOINTS = {
    "schlaf_tage": [
        "/sleep-service/sleep/dailySleepSummariesByDate?startDate={a}&endDate={b}",
        "/sleep-service/sleep/dailySleepSummariesByDate?fromDate={a}&toDate={b}",
        "/sleep-service/sleep/dailySleepSummariesByDate?calendarDate={d}",
        "/sleep-service/sleep/dailySleepSummariesByDate?date={d}",
    ],
    "schlaf_detail": [
        "/sleep-service/sleep/dailySleep?calendarDate={d}",
        "/sleep-service/sleep/dailySleep?date={d}",
        "/sleep-service/sleep/dailySleep?startDate={a}&endDate={b}",
    ],
    "herzfrequenz_tag": [
        "/wellness-service/wellness/dailyHeartRate?calendarDate={d}",
        "/wellness-service/wellness/dailyHeartRate?date={d}",
        "/wellness-service/wellness/dailyHeartRate?startDate={a}&endDate={b}",
    ],
    "tageszusammenfassung": [
        "/usersummary-service/usersummary/daily?calendarDate={d}",
        "/usersummary-service/usersummary/daily?date={d}",
        "/usersummary-service/usersummary/daily?startDate={a}&endDate={b}",
    ],
    "tageszusammenfassungen_v2": [
        "/usersummary-service/v2/dailysummaries?startDate={a}&endDate={b}",
        "/usersummary-service/v2/dailysummaries?fromDate={a}&toDate={b}",
        "/usersummary-service/v2/dailysummaries?calendarDate={d}",
    ],
    "stress": ["/usersummary-service/stats/stress/daily/{a}/{b}"],
    "schritte": ["/usersummary-service/stats/steps/daily/{a}/{b}"],
    "body_battery": [
        "/wellness-service/wellness/bodyBattery/reports/daily?startDate={a}&endDate={b}",
        "/wellness-service/wellness/bodyBattery/reports/daily?calendarDate={d}",
        "/wellness-service/wellness/bodyBattery/reports/daily?date={d}",
    ],
    "vo2max": ["/metrics-service/metrics/maxmet/daily/{a}/{b}"],
    "fitnessalter": ["/fitnessage-service/fitnessage/v2/{d}"],
    "gewicht": ["/weight-service/weight/range/{a}/{b}"],
    "pulszonen": ["/biometric-service/heartRateZones/v2"],
}


def aufruf(url, token):
    req = urllib.request.Request(
        url, headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:300]
    except urllib.error.URLError as e:
        return 0, str(e.reason)


def leer(obj):
    return obj is None or obj == [] or obj == {} or obj == ""


def felder(obj, acc=None, prefix="", tiefe=0):
    """Sammelt Pfad -> {gefuellt, typen}. Keine Werte."""
    acc = {} if acc is None else acc
    if tiefe > 3 or len(acc) > MAX_PFADE:
        return acc
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = prefix + k
            e = acc.setdefault(p, {"gefuellt": 0, "typen": set()})
            e["typen"].add(type(v).__name__)
            if not leer(v):
                e["gefuellt"] += 1
            if isinstance(v, (dict, list)):
                felder(v, acc, p + ".", tiefe + 1)
    elif isinstance(obj, list):
        for item in obj[:10]:
            if isinstance(item, (dict, list)):
                felder(item, acc, prefix + "[].", tiefe + 1)
    return acc


def main():
    key = os.environ.get("GARMIN_PERSONAL_API_KEY", "").strip()
    if not key:
        fg.fail("GARMIN_PERSONAL_API_KEY ist nicht gesetzt.")
    token = fg.get_token(key)
    gestern = dt.date.today() - dt.timedelta(days=1)
    werte = {"d": gestern.isoformat(), "a": (gestern - dt.timedelta(days=6)).isoformat(),
             "b": gestern.isoformat()}
    ergebnis, abbruch = {}, False
    for name, varianten in ENDPOINTS.items():
        versuche, treffer, leerer = [], None, None
        for tpl in varianten:
            if abbruch:
                break
            status, text = aufruf(fg.BASE + tpl.format(**werte), token)
            time.sleep(PAUSE)
            v = {"variante": tpl, "status": status}
            if status == 429:
                abbruch = True
                versuche.append(v)
                break
            if 200 <= status < 300:
                try:
                    daten = json.loads(text) if text.strip() else None
                except json.JSONDecodeError:
                    v["hinweis"] = "Antwort ist kein JSON"
                    versuche.append(v)
                    continue
                if leer(daten):
                    v["hinweis"] = "leere Antwort"
                    leerer = leerer or v
                    versuche.append(v)
                    continue
                typ = "Liste mit %d Eintraegen" % len(daten) if isinstance(daten, list) else type(daten).__name__
                treffer = {"variante": tpl, "status": status, "antwort": typ,
                           "felder": {k: {"gefuellt": e["gefuellt"], "typen": sorted(e["typen"])}
                                      for k, e in sorted(felder(daten).items())}}
                break
            v["hinweis"] = text[:200]
            versuche.append(v)
        ergebnis[name] = treffer or {"ergebnis": "leer" if leerer else "kein Treffer",
                                     "versuche": versuche}
        if abbruch:
            ergebnis["_abbruch"] = "Abruflimit (429), Rest nicht probiert"
            break

    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(ergebnis, f, ensure_ascii=False, indent=1)
    for name, r in ergebnis.items():
        if name.startswith("_"):
            print("Hinweis: " + r)
        elif "felder" in r:
            print(f"OK    {name}: {r['variante']} -> {r['antwort']}, {len(r['felder'])} Felder")
        else:
            codes = ",".join(str(v["status"]) for v in r["versuche"])
            print(f"--    {name}: {r['ergebnis']} (Statuscodes: {codes})")
    print(f"Geschrieben: {OUT}")


if __name__ == "__main__":
    main()
