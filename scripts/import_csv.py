#!/usr/bin/env python3
"""Liest alle Garmin-Connect-CSV-Dateien aus data/garmin-csv/ und schreibt data/imported.json.
Zeilenformat wie im Dashboard-Logbuch: [Datum, Titel, Sport, km, Sekunden, Puls|None, Höhenmeter, Last]."""
import csv, glob, io, json, os, re, sys

SRC, OUT = "data/garmin-csv", "data/imported.json"
LTHR, STRAP_FROM = 164, "2026-11-07"
PER_HOUR = {"Rad": 42, "Wandern": 36, "Lauf": 56, "Kraft": 30, "Trail": 64, "Sonstiges": 36}

def num(v, thousands=False):
    v = re.sub(r"\s", "", str(v or ""))
    if not v or v == "--": return None
    if thousands:
        if re.fullmatch(r"\d{1,3}(,\d{3})+", v): v = v.replace(",", "")
        elif re.fullmatch(r"\d{1,3}(\.\d{3})+", v): v = v.replace(".", "")
    try: return float(v.replace(",", "."))
    except ValueError: return None

def secs(v):
    try: p = [int(float(x)) for x in str(v).split(":")]
    except ValueError: return 0
    return p[0]*3600+p[1]*60+p[2] if len(p) == 3 else p[0]*60+p[1] if len(p) == 2 else 0

def sport(t):
    t = t.lower()
    if re.search(r"ski.?alpin|alpine|resort", t): return None
    if "trail" in t: return "Trail"
    if re.search(r"lauf|run", t): return "Lauf"
    if re.search(r"rad|cycl|bik|ride", t): return "Rad"
    if re.search(r"kraft|strength|gym", t): return "Kraft"
    if re.search(r"wander|hik|geh|walk", t): return "Wandern"
    return "Sonstiges"

def load(h, hr, s, d):
    if hr and d >= STRAP_FROM: return round(h * (hr / LTHR) ** 2 * 100)
    return round(h * PER_HOUR.get(s, 60))

def col(head, rx):
    return next((i for i, h in enumerate(head) if re.search(rx, h)), -1)

def parse(path):
    txt = open(path, encoding="utf-8-sig").read()
    first = txt.split("\n")[0]
    delim = ";" if first.count(";") > first.count(",") else ","
    rows = list(csv.reader(io.StringIO(txt), delimiter=delim))
    if len(rows) < 2: return [], 0
    head = [h.strip().lower() for h in rows[0]]
    c = dict(t=col(head, r"aktivitätstyp|activity type"), d=col(head, r"^(datum|date)$"),
             n=col(head, r"^(titel|title)$"), k=col(head, r"^(distanz|distance)"),
             z=col(head, r"^(zeit|time)$"), h=col(head, r"^(ø|avg\.?|durchschn\.?)\s*(hf|hr|herz|heart)"),
             a=col(head, r"gesamtanstieg|total ascent"))
    if min(c["t"], c["d"], c["z"]) < 0: return [], len(rows) - 1
    out, skipped = [], 0
    for r in rows[1:]:
        r = r + [""] * (len(head) - len(r))
        s, z = sport(r[c["t"]]), secs(r[c["z"]])
        d = r[c["d"]].replace("T", " ")[:16]
        if not s or not z or not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", d):
            skipped += 1; continue
        km = (num(r[c["k"]]) if c["k"] >= 0 else 0) or 0
        if re.search(r"schwimm|swim", r[c["t"]], re.I): km /= 1000
        hr = num(r[c["h"]]) if c["h"] >= 0 else None
        el = (num(r[c["a"]], True) if c["a"] >= 0 else 0) or 0
        out.append([d, (r[c["n"]] if c["n"] >= 0 else "") or r[c["t"]], s, round(km, 1), z,
                    hr if hr and hr > 0 else None, round(el), load(z/3600, hr, s, d)])
    return out, skipped

def main():
    files = sorted(glob.glob(os.path.join(SRC, "*.csv")))
    if not files: print("Keine CSV-Dateien in", SRC); return
    seen, rows, skipped = [], [], 0
    for f in files:
        r, s = parse(f); rows += r; skipped += s
    for x in sorted(rows, key=lambda x: x[0], reverse=True):
        if not any(y[0][:10] == x[0][:10] and y[2] == x[2] and abs(y[3]-x[3]) < .15 and abs(y[4]-x[4]) < 90 for y in seen):
            seen.append(x)
    os.makedirs("data", exist_ok=True)
    json.dump(seen, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"{len(files)} Datei(en), {len(seen)} Aktivitäten, {skipped} übersprungen -> {OUT}")

if __name__ == "__main__":
    sys.exit(main())
