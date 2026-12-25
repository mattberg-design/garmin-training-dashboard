#!/usr/bin/env python3
"""Bettet die Strava-Analyse (Bloecke) und Beschreibungen ins fertige Dashboard ein.

Laeuft nach scripts/build_dashboard.py. Liest data/strava_analysis.json und
schreibt <script id="STRAVA"> nach training-os.html. Beschreibungen aus Strava
ergaenzen die Zuordnung <script id="DESC"> (Startzeit -> Beschreibung).
Die Vorlage wird nicht veraendert.
"""
import json
import os
import re

OUTPUT = os.environ.get("OUTPUT", "training-os.html")
SRC = os.environ.get("STRAVA_OUT", os.path.join("data", "strava_analysis.json"))
D_TAG = '<script type="application/json" id="D">'
S_RE = re.compile(r'(<script type="application/json" id="STRAVA">)(.*?)(</script>)', re.S)
DESC_RE = re.compile(r'(<script type="application/json" id="DESC">)(.*?)(</script>)', re.S)


def js(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def put(html, rx, tag_id, payload):
    tag = f'<script type="application/json" id="{tag_id}">{js(payload)}</script>'
    if rx.search(html):
        return rx.sub(lambda m: tag, html, count=1)
    if D_TAG in html:
        return html.replace(D_TAG, tag + "\n" + D_TAG, 1)
    return None


def main():
    if not os.path.exists(OUTPUT) or not os.path.exists(SRC):
        print("Hinweis: Dashboard oder Strava-Analyse fehlt, nichts eingebettet.")
        return
    with open(SRC, encoding="utf-8") as f:
        cache = json.load(f)
    acts = sorted(cache.get("activities", {}).values(), key=lambda a: a["start"])
    slim = [{k: v for k, v in a.items() if k != "desc"} for a in acts]
    payload = {"updated": cache.get("updated"), "ftp": cache.get("ftp"),
               "hm_pace": cache.get("hm_pace"), "a": slim}
    with open(OUTPUT, encoding="utf-8", newline="") as f:
        html = f.read()
    html2 = put(html, S_RE, "STRAVA", payload)
    if html2 is None:
        print("Hinweis: Platz fuer die Strava-Analyse nicht gefunden.")
        return
    html = html2
    # Beschreibungen aus Strava ergaenzen
    desc = {}
    m = DESC_RE.search(html)
    if m:
        try:
            desc = json.loads(m.group(2)) or {}
        except json.JSONDecodeError:
            desc = {}
    neu = 0
    for a in acts:
        if a.get("desc"):
            desc[a["start"]] = a["desc"]
            neu += 1
    html2 = put(html, DESC_RE, "DESC", desc)
    if html2 is not None:
        html = html2
    with open(OUTPUT, "w", encoding="utf-8", newline="") as f:
        f.write(html)
    print(f"Strava-Analyse eingebettet: {len(acts)} Einheiten, {neu} Beschreibungen.")


if __name__ == "__main__":
    main()
