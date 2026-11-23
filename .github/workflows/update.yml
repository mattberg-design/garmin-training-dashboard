#!/usr/bin/env python3
"""Holt Aktivitaeten ueber die persoenliche Garmin-Connect-API.

- Der API-Schluessel kommt aus der Umgebungsvariable GARMIN_PERSONAL_API_KEY
  (in der GitHub Action aus dem Secret GARMIN_API).
- Es wird nie ein Schluessel oder Token ausgegeben.
- Gespeichert werden die Rohdaten der Aktivitaeten, nur ohne Namen,
  Profilbild-Links, Startkoordinaten und Kommentare.

Ausgabedateien (Ordner data/):
  raw_activities.json     alle bereinigten Aktivitaeten (neu geladene ersetzen alte)
  field_overview.json     welche Felder es gibt, wie oft gefuellt, welcher Typ (keine Werte)
  sample_activities.json  je Sportart eine Beispiel-Aktivitaet, um Einheiten zu pruefen

Optional: START_DATE=JJJJ-MM-TT. Ohne Angabe: ab 14 Tage vor der neuesten
gespeicherten Aktivitaet, beim ersten Lauf ab 2025-01-01.
"""
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.request
import urllib.parse

BASE = "https://personal.connectapi.garmin.com"
TOKEN_URL = BASE + "/personalapitoken-service/personal-api/personal-api-key/token"
LIST_URL = BASE + "/activitylist-service/activities/search/activities"

DATA_DIR = "data"
RAW_FILE = os.path.join(DATA_DIR, "raw_activities.json")
FIELDS_FILE = os.path.join(DATA_DIR, "field_overview.json")
SAMPLE_FILE = os.path.join(DATA_DIR, "sample_activities.json")

PAGE_SIZE = 99          # laut Swagger: limit, Standard 99
MAX_PAGES = 200         # Sicherheitsgrenze gegen Endlosschleifen
DEFAULT_START = "2025-01-01"
OVERLAP_DAYS = 14       # bei Updates etwas zurueckgehen, damit nichts fehlt

# Felder, die nicht gespeichert werden (Datenschutz)
DROP_FIELDS = {
    "ownerId",
    "ownerDisplayName",
    "ownerFullName",
    "ownerProfileImageUrlSmall",
    "ownerProfileImageUrlMedium",
    "ownerProfileImageUrlLarge",
    "startLatitude",
    "startLongitude",
    "comments",
}


def fail(message):
    print("FEHLER: " + message)
    sys.exit(1)


def http_call(req, what):
    """Fuehrt eine Anfrage aus (mit Wiederholung bei Serverproblemen)
    und gibt den Antworttext zurueck. Gibt nie Header oder Schluessel aus."""
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                return response.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            if err.code in (429, 500, 502, 503, 504) and attempt < 3:
                wait = 5 * attempt
                print(f"{what}: Statuscode {err.code}, neuer Versuch in {wait} s")
                time.sleep(wait)
                continue
            hint = ""
            if err.code == 401:
                hint = (" Schluessel oder Token nicht akzeptiert "
                        "(Schluessel abgelaufen? Oder braucht Garmin einen anderen Header?).")
            elif err.code == 403:
                hint = " Zugriff auf diesen Endpunkt nicht erlaubt."
            elif err.code == 400:
                hint = " Ungueltige Parameter."
            fail(f"{what}: Statuscode {err.code}.{hint}")
        except urllib.error.URLError as err:
            if attempt < 3:
                time.sleep(5 * attempt)
                continue
            fail(f"{what}: Verbindungsfehler ({err.reason}).")
    fail(f"{what}: fehlgeschlagen.")


def get_token(api_key):
    req = urllib.request.Request(
        TOKEN_URL,
        data=b"",
        method="POST",
        # Accept bewusst "*/*": Garmin antwortet auf "application/json" mit 406,
        # der curl-Test (ohne Accept-Header) lief dagegen durch.
        headers={"Authorization": "ApiKey " + api_key, "Accept": "*/*"},
    )
    body = http_call(req, "Token-Anfrage")
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        text = body.strip()
        if text and " " not in text and len(text) > 20:
            return text
        fail("Token-Antwort ist weder JSON noch ein erkennbares Token.")
    if isinstance(data, dict):
        for key in ("access_token", "accessToken", "token"):
            value = data.get(key)
            if isinstance(value, str) and value:
                return value
        fail("Token-Antwort enthaelt kein erwartetes Feld. Vorhandene Feldnamen: "
             + ", ".join(sorted(data.keys())))
    fail("Token-Antwort hat ein unerwartetes Format.")


def fetch_page(token, start_date, end_date, start):
    params = {
        "startDate": start_date,
        "endDate": end_date,
        "start": start,
        "limit": PAGE_SIZE,
    }
    url = LIST_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url,
        headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
    )
    body = http_call(req, f"Aktivitaetsliste (start={start})")
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        fail("Aktivitaetsliste ist kein gueltiges JSON.")
    if not isinstance(data, list):
        fail("Aktivitaetsliste hat ein unerwartetes Format (erwartet: Liste).")
    return data


def clean(activity):
    return {k: v for k, v in activity.items() if k not in DROP_FIELDS}


def load_existing():
    if not os.path.exists(RAW_FILE):
        return []
    try:
        with open(RAW_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        print("Hinweis: vorhandene raw_activities.json nicht lesbar, wird neu aufgebaut.")
        return []


def latest_date(activities):
    dates = []
    for a in activities:
        value = a.get("startTimeLocal")
        if isinstance(value, str) and len(value) >= 10:
            try:
                dates.append(datetime.date.fromisoformat(value[:10]))
            except ValueError:
                pass
    return max(dates) if dates else None


def choose_start(existing):
    explicit = os.environ.get("START_DATE", "").strip()
    if explicit:
        try:
            return datetime.date.fromisoformat(explicit)
        except ValueError:
            fail("START_DATE muss das Format JJJJ-MM-TT haben, z. B. 2025-01-01.")
    last = latest_date(existing)
    if last:
        return last - datetime.timedelta(days=OVERLAP_DAYS)
    return datetime.date.fromisoformat(DEFAULT_START)


def field_overview(activities):
    overview = {}
    for a in activities:
        for key, value in a.items():
            entry = overview.setdefault(key, {"gefuellt": 0, "typen": set()})
            if value is not None:
                entry["gefuellt"] += 1
            entry["typen"].add(type(value).__name__)
    return {
        k: {"gefuellt": v["gefuellt"], "typen": sorted(v["typen"])}
        for k, v in sorted(overview.items())
    }


def sports_count(activities):
    counts = {}
    for a in activities:
        t = a.get("activityType")
        key = t.get("typeKey") if isinstance(t, dict) else None
        counts[key or "unbekannt"] = counts.get(key or "unbekannt", 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: -kv[1]))


def samples(activities):
    seen = {}
    for a in activities:
        t = a.get("activityType")
        key = t.get("typeKey") if isinstance(t, dict) else None
        key = key or "unbekannt"
        if key not in seen and len(seen) < 6:
            seen[key] = a
    return list(seen.values())


def write_json(path, data):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def main():
    api_key = os.environ.get("GARMIN_PERSONAL_API_KEY", "").strip()
    if not api_key:
        fail("GARMIN_PERSONAL_API_KEY ist nicht gesetzt.")

    existing = load_existing()
    start_day = choose_start(existing)
    end_day = datetime.date.today()
    print(f"Zeitraum: {start_day} bis {end_day} "
          f"(bereits gespeichert: {len(existing)} Aktivitaeten)")

    token = get_token(api_key)

    fetched = []
    for page in range(MAX_PAGES):
        items = fetch_page(token, start_day.isoformat(), end_day.isoformat(),
                           page * PAGE_SIZE)
        fetched.extend(items)
        print(f"Seite {page + 1}: {len(items)} Aktivitaeten")
        if len(items) < PAGE_SIZE:
            break
    else:
        print(f"Hinweis: Abbruch nach {MAX_PAGES} Seiten.")

    merged = {}
    for a in existing:
        if isinstance(a, dict) and a.get("activityId") is not None:
            merged[str(a["activityId"])] = a
    new_count = 0
    for a in fetched:
        if not isinstance(a, dict) or a.get("activityId") is None:
            continue
        key = str(a["activityId"])
        if key not in merged:
            new_count += 1
        merged[key] = clean(a)

    result = sorted(merged.values(),
                    key=lambda a: str(a.get("startTimeLocal", "")),
                    reverse=True)

    write_json(RAW_FILE, result)
    write_json(FIELDS_FILE, field_overview(result))
    write_json(SAMPLE_FILE, samples(result))

    print(f"Neu: {new_count}, insgesamt gespeichert: {len(result)}")
    print("Sportarten: " + json.dumps(sports_count(result), ensure_ascii=False))
    print("Felder: " + ", ".join(sorted({k for a in result for k in a.keys()})))


if __name__ == "__main__":
    main()
