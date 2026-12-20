#!/usr/bin/env python3
"""Bettet Trainingsbeschreibungen (z. B. "10'+15'+25'") ins fertige Dashboard ein.

Laeuft nach scripts/build_dashboard.py. Liest data/raw_activities.json und
schreibt eine Zuordnung "Startzeit -> Beschreibung" als <script id="DESC"> in
training-os.html. Das Dashboard nutzt sie, um Intervalle zu erkennen.

Datenschutz: Es werden nur Beschreibungen uebernommen, die nach Training
aussehen (Intervalle, Minuten, Seuil, Sweet Spot usw.), gekuerzt auf 160 Zeichen.
Andere Kommentare bleiben draussen. Die Vorlage wird nicht veraendert.
"""
import json
import os
import re
import sys

OUTPUT = os.environ.get("OUTPUT", "training-os.html")
RAW_FILE = os.environ.get("RAW_FILE", os.path.join("data", "raw_activities.json"))
MAX_LEN = 160
TRAINING = re.compile(
    r"\d\s*[x×]\s*\d|\d+\s*['’′]|\bmin\b|minut|seuil|schwelle|sweet|intervall|"
    r"vo2|ftp|threshold|tempo|\bz[1-5]\b|fartlek|pyramid",
    re.I,
)
DESC_RE = re.compile(r'(<script type="application/json" id="DESC">)(.*?)(</script>)', re.S)
D_TAG = '<script type="application/json" id="D">'


def main():
    if not os.path.exists(OUTPUT):
        print(f"Hinweis: {OUTPUT} fehlt, nichts eingebettet.")
        return
    if not os.path.exists(RAW_FILE):
        print(f"Hinweis: {RAW_FILE} fehlt, nichts eingebettet.")
        return
    with open(RAW_FILE, encoding="utf-8") as f:
        raw = json.load(f)
    mapping = {}
    gesehen = 0
    for a in raw:
        if not isinstance(a, dict):
            continue
        text = a.get("description")
        start = a.get("startTimeLocal")
        if not isinstance(text, str) or not text.strip():
            continue
        gesehen += 1
        if not isinstance(start, str) or len(start) < 16:
            continue
        text = " ".join(text.split())
        if TRAINING.search(text):
            mapping[start[:16].replace("T", " ")] = text[:MAX_LEN]
    blob = json.dumps(mapping, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    with open(OUTPUT, encoding="utf-8", newline="") as f:
        html = f.read()
    tag = '<script type="application/json" id="DESC">' + blob + "</script>"
    if DESC_RE.search(html):
        html = DESC_RE.sub(lambda m: tag, html, count=1)
    elif D_TAG in html:
        html = html.replace(D_TAG, tag + "\n" + D_TAG, 1)
    else:
        print("Hinweis: Platz fuer die Beschreibungen nicht gefunden.")
        return
    with open(OUTPUT, "w", encoding="utf-8", newline="") as f:
        f.write(html)
    print(f"Beschreibungen gefunden: {gesehen}, davon Training eingebettet: {len(mapping)}")
    if gesehen == 0:
        print("Hinweis: raw_activities.json enthaelt keine Beschreibungen (Feld 'description' leer).")


if __name__ == "__main__":
    main()
