#!/usr/bin/env python3
"""Berechnet aus data/raw_activities.json die Kennzahlen fuers Dashboard.

Ergebnis: data/dashboard.json

Annahmen stehen im Block KONSTANTEN und werden in dashboard.json unter
meta.annahmen mitgeliefert, damit das Dashboard sie anzeigen kann.

Belastung pro Aktivitaet (TSS-aehnliche Einheit, 1 h an der Schwelle ~ 100):
  1. Rad mit Leistungsmesser: trainingStressScore von Garmin.
  2. Sonst Pulszonen: Minuten je Zone x Zonennummer (Edwards-TRIMP), mal einen
     Faktor, der an Fahrten mit Leistung UND Pulszonen kalibriert wurde.
  3. Ohne Puls: Dauer x grober Wert je Sportart.
Fitness = gleitender Mittelwert ueber 42 Tage, Muedigkeit = ueber 7 Tage,
Form = Fitness - Muedigkeit (jeweils Tagesende).
"""
import datetime as dt
import json
import math
import os
from collections import defaultdict

RAW_FILE = os.path.join("data", "raw_activities.json")
OUT_FILE = os.path.join("data", "dashboard.json")

# ---------------------------------------------------------------- KONSTANTEN
CTL_TAGE = 42                 # Fitness: Zeitkonstante in Tagen
ATL_TAGE = 7                  # Muedigkeit: Zeitkonstante in Tagen
EINSCHWING_TAGE = 42          # so lange sind Fitness/Form noch unzuverlaessig
EDWARDS_ZU_TSS = 0.436        # kalibriert an 58 Fahrten mit Leistung (r = 0,85)
FALLBACK_TSS_PRO_STUNDE = {"lauf": 55, "rad": 50, "sonst": 30}
MIN_LAUF_KM = 3.0             # kuerzere Laeufe zaehlen nicht als "Lauf" (Aufwaermen, Tests)
LANGER_LAUF_KM = 15.0
LAUF_BESTZEITEN = [
    ("fastestSplit_1000", "1 km"),
    ("fastestSplit_1609", "1 Meile"),
    ("fastestSplit_5000", "5 km"),
    ("fastestSplit_10000", "10 km"),
    ("fastestSplit_21098", "Halbmarathon"),
]
LEISTUNGS_DAUERN = [(5, "5 s"), (60, "1 min"), (300, "5 min"), (1200, "20 min"), (3600, "60 min")]
# ---------------------------------------------------------------------------


def sport_von(a):
    key = (a.get("activityType") or {}).get("typeKey", "") or ""
    if "running" in key:
        return "lauf"
    if "cycling" in key or "biking" in key:
        return "rad"
    return "sonst"


def tag_von(a):
    return dt.date.fromisoformat(a["startTimeLocal"][:10])


def belastung(a):
    """Gibt (Belastung, Methode) zurueck."""
    sport = sport_von(a)
    tss = a.get("trainingStressScore")
    if sport == "rad" and tss:
        return float(tss), "Leistung (TSS)"
    zonen = [a.get(f"hrTimeInZone_{i}") for i in range(1, 6)]
    if all(z is not None for z in zonen) and sum(zonen) > 0:
        trimp = sum(z * (i + 1) for i, z in enumerate(zonen)) / 60.0
        return trimp * EDWARDS_ZU_TSS, "Pulszonen"
    stunden = (a.get("duration") or 0) / 3600.0
    return stunden * FALLBACK_TSS_PRO_STUNDE[sport], "Schaetzung (Dauer)"


def fitness_reihen(tageslast):
    k_c = 1 - math.exp(-1 / CTL_TAGE)
    k_a = 1 - math.exp(-1 / ATL_TAGE)
    start = sum(tageslast[:28]) / max(1, min(28, len(tageslast)))
    ctl = atl = start
    ctl_l, atl_l, form_l = [], [], []
    for last in tageslast:
        ctl += (last - ctl) * k_c
        atl += (last - atl) * k_a
        ctl_l.append(round(ctl, 1))
        atl_l.append(round(atl, 1))
        form_l.append(round(round(ctl, 1) - round(atl, 1), 1))
    return ctl_l, atl_l, form_l


def wochenstart(tag):
    return tag - dt.timedelta(days=tag.weekday())


def wochen_tabelle(aktivitaeten, bis_tag):
    w = defaultdict(lambda: defaultdict(float))
    for a in aktivitaeten:
        t = tag_von(a)
        s = sport_von(a)
        z = w[wochenstart(t)]
        km = (a.get("distance") or 0) / 1000.0
        std = (a.get("duration") or 0) / 3600.0
        z["belastung"] += a["_last"]
        if s == "lauf":
            z["lauf_km"] += km
            z["lauf_h"] += std
            z["lauf_einheiten"] += 1
            if km >= MIN_LAUF_KM:
                z["lauf_anzahl"] += 1
        elif s == "rad":
            z["rad_km"] += km
            z["rad_h"] += std
            z["rad_hm"] += a.get("elevationGain") or 0
            z["rad_anzahl"] += 1
        else:
            z["sonst_h"] += std
    erste = min(w)
    tage = []
    t = erste
    while t <= wochenstart(bis_tag):
        tage.append(t)
        t += dt.timedelta(days=7)
    out = []
    for t in tage:
        z = w[t]
        out.append({
            "woche": t.isoformat(),
            "lauf_km": round(z["lauf_km"], 1), "lauf_h": round(z["lauf_h"], 2),
            "lauf_anzahl": int(z["lauf_anzahl"]), "lauf_einheiten": int(z["lauf_einheiten"]),
            "rad_km": round(z["rad_km"], 1), "rad_h": round(z["rad_h"], 2),
            "rad_hm": int(z["rad_hm"]), "rad_anzahl": int(z["rad_anzahl"]),
            "sonst_h": round(z["sonst_h"], 2), "belastung": round(z["belastung"], 1),
        })
    return out


def lauf_rekorde(aktivitaeten, key, heute):
    items = sorted(
        (tag_von(a), a[key]) for a in aktivitaeten
        if sport_von(a) == "lauf" and a.get(key)
    )
    if not items:
        return None
    bester, verlauf = None, []
    for tag, wert in items:
        if bester is None or wert < bester:
            bester = wert
            verlauf.append({"datum": tag.isoformat(), "sekunden": round(wert, 1)})

    def bestwert(tage):
        grenze = heute - dt.timedelta(days=tage)
        c = [(w, t) for t, w in items if t >= grenze]
        return {"sekunden": round(min(c)[0], 1), "datum": min(c)[1].isoformat()} if c else None

    rekord = min((w, t) for t, w in items)
    return {
        "rekord": {"sekunden": round(rekord[0], 1), "datum": rekord[1].isoformat()},
        "bestwert_90_tage": bestwert(90),
        "bestwert_365_tage": bestwert(365),
        "verlauf": verlauf,
    }


def leistungs_kennzahlen(aktivitaeten, heute):
    rad = [a for a in aktivitaeten if sport_von(a) == "rad"]
    out = {}
    for sek, name in LEISTUNGS_DAUERN:
        key = f"maxAvgPower_{sek}"
        items = [(tag_von(a), a[key]) for a in rad if a.get(key)]
        if not items:
            continue
        beste = max((w, t) for t, w in items)
        grenze = heute - dt.timedelta(days=90)
        c90 = [(w, t) for t, w in items if t >= grenze]
        monat = {}
        for t, w in items:
            m = t.strftime("%Y-%m")
            monat[m] = max(monat.get(m, 0), w)
        out[name] = {
            "beste_watt": beste[0], "datum": beste[1].isoformat(),
            "beste_watt_90_tage": max(c90)[0] if c90 else None,
            "monatsbest": dict(sorted(monat.items())),
        }
    ftp = sorted((tag_von(a), a["maxFtp"]) for a in aktivitaeten if a.get("maxFtp"))
    ftp_verlauf, letzte = [], None
    for t, w in ftp:
        if w != letzte:
            ftp_verlauf.append({"datum": t.isoformat(), "watt": w})
            letzte = w
    schnell = [(a["fastestSplit_40000"], tag_von(a)) for a in rad if a.get("fastestSplit_40000")]
    return {
        "kurve": out,
        "ftp_garmin_aktuell": ftp_verlauf[-1] if ftp_verlauf else None,
        "ftp_garmin_verlauf": ftp_verlauf,
        "rad_40km_beste_sekunden": {"sekunden": round(min(schnell)[0], 1),
                                    "datum": min(schnell)[1].isoformat()} if schnell else None,
    }


def empfehlung(heute, tageslast, ctl, atl, aktivitaeten):
    """Regelbasiert und bewusst einfach. Keine Trainingsberatung."""
    n = len(tageslast)
    form = ctl[-1] - atl[-1]
    sieben = sum(tageslast[-7:])
    schnitt28 = sum(tageslast[-28:]) / 4.0
    acwr = sieben / schnitt28 if schnitt28 > 0 else None
    heute_last = tageslast[-1]
    schwer = max(1.4 * ctl[-1], 60.0)
    gestern, vorgestern = (tageslast[-2] if n > 1 else 0), (tageslast[-3] if n > 2 else 0)
    harte_te = any(
        (a.get("aerobicTrainingEffect") or 0) >= 4.0
        and (heute - tag_von(a)).days in (1, 2) for a in aktivitaeten
    )
    hart_zuletzt = gestern >= schwer or vorgestern >= schwer or harte_te
    hart_3tage = hart_zuletzt or tageslast[-4] >= schwer if n > 3 else hart_zuletzt
    laeufe_7 = sum(
        1 for a in aktivitaeten if sport_von(a) == "lauf"
        and (a.get("distance") or 0) / 1000 >= MIN_LAUF_KM and (heute - tag_von(a)).days < 7
    )
    lang_10 = any(
        sport_von(a) == "lauf" and (a.get("distance") or 0) / 1000 >= LANGER_LAUF_KM
        and (heute - tag_von(a)).days < 10 for a in aktivitaeten
    )
    gruende = [
        f"Form {form:+.1f} (Fitness {ctl[-1]:.1f}, Muedigkeit {atl[-1]:.1f})",
        f"Last der letzten 7 Tage: {sieben:.0f}"
        + (f", Verhaeltnis zum 4-Wochen-Schnitt {acwr:.2f}" if acwr else ""),
        f"Laeufe ab {MIN_LAUF_KM:.0f} km in den letzten 7 Tagen: {laeufe_7}",
    ]
    if heute_last >= 20:
        art, titel, text = "erholung", "Heute schon trainiert", \
            "Der Tag ist erledigt. Essen, trinken, schlafen."
    elif form < -30 or (acwr and acwr > 1.5):
        art, titel, text = "ruhe", "Ruhetag oder sehr locker", \
            "Die Belastung ist hoch. Ruhetag oder maximal 30 bis 40 Minuten ganz locker."
        gruende.append("Form unter -30 oder Wochenlast mehr als 1,5-fach des Schnitts")
    elif hart_zuletzt:
        art, titel, text = "locker", "Locker, 40 bis 60 Minuten", \
            "In den letzten zwei Tagen gab es eine harte Einheit. Heute Zone 1 bis 2, Laufen oder Rad."
        gruende.append("harte Einheit in den letzten 2 Tagen")
    elif form > 10 and not hart_3tage:
        art, titel, text = "qualitaet", "Qualitaetseinheit moeglich", \
            "Frisch und zuletzt keine harte Einheit. Zum Beispiel Schwellenlauf oder Sweet-Spot-Intervalle im Rad."
        gruende.append("Form ueber +10 und 3 Tage ohne harte Einheit")
    elif not lang_10:
        art, titel, text = "lang", "Lange, lockere Einheit", \
            f"Kein langer Lauf (ab {LANGER_LAUF_KM:.0f} km) in den letzten 10 Tagen. Langer Lauf oder lange Radfahrt, locker."
        gruende.append("kein langer Lauf in den letzten 10 Tagen")
    else:
        art, titel, text = "locker", "Locker bis moderat, 45 bis 75 Minuten", \
            "Nichts spricht fuer Ruhe oder Qualitaet. Gleichmaessig und kontrolliert."
    sport_hinweis = "Laufen bevorzugen" if laeufe_7 < 3 and art in ("lang", "qualitaet") \
        else "Laufen oder Rad"
    return {
        "art": art, "titel": titel, "text": text, "sport_hinweis": sport_hinweis,
        "gruende": gruende,
        "hinweis": "Regelbasiert aus Belastung und Form. Schlaf, HRV, Ruhepuls und Termine fliessen nicht ein.",
    }


def main():
    if not os.path.exists(RAW_FILE):
        raise SystemExit("FEHLER: data/raw_activities.json fehlt. Zuerst fetch_garmin.py ausfuehren.")
    with open(RAW_FILE, encoding="utf-8") as f:
        roh = json.load(f)
    aktivitaeten = [a for a in roh if isinstance(a, dict) and a.get("startTimeLocal")]
    if not aktivitaeten:
        raise SystemExit("FEHLER: keine Aktivitaeten in raw_activities.json.")

    heute = dt.date.today()
    erster = min(tag_von(a) for a in aktivitaeten)
    letzter = max(tag_von(a) for a in aktivitaeten)
    ende = max(heute, letzter)
    anzahl_tage = (ende - erster).days + 1

    methoden = {}
    for a in aktivitaeten:
        a["_last"], m = belastung(a)
        a["_methode"] = m
        methoden[m] = methoden.get(m, 0) + 1

    tageslast = {"gesamt": [0.0] * anzahl_tage, "lauf": [0.0] * anzahl_tage, "rad": [0.0] * anzahl_tage}
    for a in aktivitaeten:
        i = (tag_von(a) - erster).days
        tageslast["gesamt"][i] += a["_last"]
        s = sport_von(a)
        if s in ("lauf", "rad"):
            tageslast[s][i] += a["_last"]

    belastung_out, jetzt = {}, {}
    reihen = {}
    for name, last in tageslast.items():
        ctl, atl, form = fitness_reihen(last)
        reihen[name] = (ctl, atl)
        belastung_out[name] = {"last": [round(x, 1) for x in last], "fitness": ctl,
                               "muedigkeit": atl, "form": form}
        jetzt[name] = {"fitness": ctl[-1], "muedigkeit": atl[-1], "form": form[-1],
                       "rampe_7_tage": round(ctl[-1] - ctl[-8], 1) if len(ctl) > 7 else None}
    sieben = sum(tageslast["gesamt"][-7:])
    schnitt28 = sum(tageslast["gesamt"][-28:]) / 4.0
    jetzt["wochenlast_zu_4_wochen_schnitt"] = round(sieben / schnitt28, 2) if schnitt28 else None

    bestzeiten = {}
    for key, name in LAUF_BESTZEITEN:
        r = lauf_rekorde(aktivitaeten, key, heute)
        if r:
            bestzeiten[name] = r

    neueste = sorted(aktivitaeten, key=lambda a: a["startTimeLocal"], reverse=True)[:60]
    liste = []
    for a in neueste:
        km = (a.get("distance") or 0) / 1000.0
        dauer = a.get("duration") or 0
        liste.append({
            "start": a["startTimeLocal"], "name": a.get("activityName"),
            "sport": sport_von(a), "typ": (a.get("activityType") or {}).get("typeKey"),
            "km": round(km, 2), "minuten": round(dauer / 60, 1),
            "pace_s_pro_km": round(dauer / km) if sport_von(a) == "lauf" and km > 0.5 else None,
            "puls": a.get("averageHR"), "hoehenmeter": a.get("elevationGain"),
            "leistung_w": a.get("avgPower"), "belastung": round(a["_last"], 1),
            "belastung_methode": a["_methode"], "trainingseffekt": a.get("aerobicTrainingEffect"),
        })

    ergebnis = {
        "meta": {
            "erzeugt": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "heute": heute.isoformat(),
            "anzahl_aktivitaeten": len(aktivitaeten),
            "datenbeginn": erster.isoformat(),
            "letzte_aktivitaet": letzter.isoformat(),
            "belastung_beginnt": erster.isoformat(),
            "einschwingen_bis": (erster + dt.timedelta(days=EINSCHWING_TAGE)).isoformat(),
            "belastung_methoden": methoden,
            "annahmen": [
                "Belastung: Rad mit Leistung nach Garmin-TSS, sonst Pulszonen (Edwards-TRIMP x "
                f"{EDWARDS_ZU_TSS}), ohne Puls grobe Schaetzung nach Dauer.",
                f"Fitness = {CTL_TAGE}-Tage-Mittel, Muedigkeit = {ATL_TAGE}-Tage-Mittel, Form = Fitness - Muedigkeit.",
                f"Die ersten {EINSCHWING_TAGE} Tage nach Datenbeginn sind noch Einschwingphase.",
                f"Als Lauf zaehlen Laeufe ab {MIN_LAUF_KM:.0f} km, kuerzere werden getrennt gezaehlt.",
                "Bestzeiten stammen aus den schnellsten Teilstrecken in Garmin-Aktivitaeten, nicht aus Wettkaempfen.",
            ],
        },
        "belastung": {"start": erster.isoformat(), **belastung_out},
        "heute": jetzt,
        "wochen": wochen_tabelle(aktivitaeten, heute),
        "bestzeiten_lauf": bestzeiten,
        "leistung_rad": leistungs_kennzahlen(aktivitaeten, heute),
        "empfehlung": empfehlung(heute, tageslast["gesamt"], *reihen["gesamt"], aktivitaeten),
        "aktivitaeten": liste,
    }
    os.makedirs("data", exist_ok=True)
    with open(OUT_FILE, "w", encoding="utf-8") as f:
        json.dump(ergebnis, f, ensure_ascii=False, separators=(",", ":"))

    h = jetzt["gesamt"]
    print(f"Aktivitaeten: {len(aktivitaeten)} ({erster} bis {letzter})")
    print("Belastungsmethoden: " + json.dumps(methoden, ensure_ascii=False))
    print(f"Heute gesamt: Fitness {h['fitness']}, Muedigkeit {h['muedigkeit']}, Form {h['form']}")
    print(f"Empfehlung: {ergebnis['empfehlung']['titel']}")
    print(f"dashboard.json geschrieben ({os.path.getsize(OUT_FILE) // 1024} KB)")


if __name__ == "__main__":
    main()
