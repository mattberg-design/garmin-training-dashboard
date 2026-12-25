#!/usr/bin/env python3
"""Holt Strava-Aktivitaeten und berechnet Bloecke (Intervalle) aus den Streams.

Warum: Der Schnitt einer Einheit zeigt Intervalle kaum. Dieses Skript liest
pro Einheit den Verlauf (Tempo, Puls, Leistung) und findet die harten Bloecke.

Zugang (GitHub-Secrets, nie ausgegeben):
  STRAVA_CLIENT_ID, STRAVA_CLIENT_SECRET, STRAVA_REFRESH_TOKEN

Optionale Einstellungen (Umgebungsvariablen):
  STRAVA_DAYS     Rueckblick in Tagen beim Erstlauf (Standard 90)
  STRAVA_MAX_NEW  neue Einheiten pro Lauf (Standard 35, schont das Strava-Limit)
  STRAVA_FTP      FTP in Watt fuer die Blockeinteilung (Standard 281)
  RUN_HM_PACE     Ziel-Tempo Halbmarathon in s/km (Standard 242 = 4:02)

Ausgabe: data/strava_analysis.json (Bloecke, keine Namen, keine Orte)
"""
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://www.strava.com/api/v3"
TOKEN_URL = "https://www.strava.com/oauth/token"
OUT = os.environ.get("STRAVA_OUT", os.path.join("data", "strava_analysis.json"))
DAYS = int(os.environ.get("STRAVA_DAYS", "90") or 90)
MAX_NEW = int(os.environ.get("STRAVA_MAX_NEW", "35") or 35)
FTP = float(os.environ.get("STRAVA_FTP", "281") or 281)
HM_PACE = float(os.environ.get("RUN_HM_PACE", "242") or 242)
KEEP_DAYS = 400

RUN_TYPES = {"Run", "TrailRun", "VirtualRun"}
RIDE_TYPES = {"Ride", "VirtualRide", "GravelRide", "MountainBikeRide"}
RUN_HARD_PACE = 255.0     # s/km: schneller als 4:15 gilt als harter Abschnitt
RUN_MIN_BLOCK = 180       # Sekunden
RIDE_HARD_FRAC = 0.88     # ab 88 % der FTP
RIDE_MIN_BLOCK = 180
TRAINING = re.compile(
    r"\d\s*[x×]\s*\d|\d+\s*['’′]|\bmin\b|minut|seuil|schwelle|sweet|intervall|"
    r"vo2|ftp|threshold|tempo|\bz[1-5]\b|fartlek|pyramid", re.I)


# ---------- Berechnung (rein, ohne Netz) ----------
def resample(time, values):
    """Auf 1-Sekunden-Raster bringen, Luecken mit dem letzten Wert fuellen."""
    if not time or not values:
        return []
    n = int(time[-1]) + 1
    out = [None] * n
    for t, v in zip(time, values):
        i = int(t)
        if 0 <= i < n:
            out[i] = v
    last = None
    for i in range(n):
        if out[i] is None:
            out[i] = last
        else:
            last = out[i]
    return out


def smooth(vals, w):
    """Zentrierter gleitender Mittelwert; None-Werte zaehlen als 0."""
    n = len(vals)
    pre = [0.0]
    for v in vals:
        pre.append(pre[-1] + (v or 0.0))
    h = w // 2
    out = []
    for i in range(n):
        a, b = max(0, i - h), min(n, i + h + 1)
        out.append((pre[b] - pre[a]) / (b - a))
    return out


def segments(flags, min_len, max_gap):
    runs, i, n = [], 0, len(flags)
    while i < n:
        if flags[i]:
            j = i
            while j < n and flags[j]:
                j += 1
            runs.append([i, j])
            i = j
        else:
            i += 1
    merged = []
    for r in runs:
        if merged and r[0] - merged[-1][1] <= max_gap:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    return [(a, b) for a, b in merged if b - a >= min_len]


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def run_category(pace):
    if pace < HM_PACE - 10:
        return "schnell"
    return "hm"


def ride_category(frac):
    if frac < 0.95:
        return "sweetspot"
    if frac <= 1.05:
        return "schwelle"
    return "vo2"


def analyse_run(time, speed, dist, hr):
    v = resample(time, speed)
    if not v:
        return [], None
    d = resample(time, dist) if dist else []
    h = resample(time, hr) if hr else []
    vs = smooth(v, 30)
    thr = 1000.0 / RUN_HARD_PACE
    segs = segments([x >= thr for x in vs], RUN_MIN_BLOCK, 25)
    blocks = []
    for a, b in segs:
        dur = b - a
        km = ((d[b - 1] - d[a]) / 1000.0) if d and len(d) >= b else (mean(v[a:b]) or 0) * dur / 1000.0
        if km <= 0:
            continue
        pace = dur / km
        hs = h[a:b] if h else []
        blocks.append({"s": a, "d": dur, "km": round(km, 2), "p": round(pace, 1),
                       "hr": round(mean(hs)) if mean(hs) else None,
                       "hrm": int(max(x for x in hs if x)) if any(hs) else None,
                       "k": run_category(pace)})
    dec = None
    if not blocks and len(v) >= 2400 and h:
        idx = [i for i in range(len(v)) if v[i] and v[i] > 2.0 and h[i]]
        if len(idx) >= 1800:
            half = len(idx) // 2
            def ef(ix):
                return mean([v[i] for i in ix]) / mean([h[i] for i in ix])
            e1, e2 = ef(idx[:half]), ef(idx[half:])
            dec = round((e1 - e2) / e1 * 100, 1)
    return blocks, dec


def analyse_ride(time, watts, hr):
    w = resample(time, watts)
    if not w:
        return [], None, None, None
    h = resample(time, hr) if hr else []
    ws = smooth(w, 30)
    np_ = None
    if len(ws) >= 30:
        np_ = round((sum(x ** 4 for x in ws) / len(ws)) ** 0.25)
    avg = round(mean(w)) if mean(w) else None
    segs = segments([x >= RIDE_HARD_FRAC * FTP for x in ws], RIDE_MIN_BLOCK, 30)
    blocks = []
    for a, b in segs:
        aw = mean(w[a:b])
        hs = h[a:b] if h else []
        blocks.append({"s": a, "d": b - a, "w": round(aw), "pf": round(aw / FTP * 100),
                       "hr": round(mean(hs)) if mean(hs) else None,
                       "hrm": int(max(x for x in hs if x)) if any(hs) else None,
                       "k": ride_category(aw / FTP)})
    dec = None
    if not blocks and len(w) >= 2400 and h:
        idx = [i for i in range(len(w)) if w[i] and w[i] > 50 and h[i]]
        if len(idx) >= 1800:
            half = len(idx) // 2
            def ef(ix):
                return mean([w[i] for i in ix]) / mean([h[i] for i in ix])
            e1, e2 = ef(idx[:half]), ef(idx[half:])
            dec = round((e1 - e2) / e1 * 100, 1)
    return blocks, dec, np_, avg


# ---------- Strava-Zugriff ----------
class Limit(Exception):
    pass


def call(url, token=None, data=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            usage = r.headers.get("X-RateLimit-Usage", "")
            limit = r.headers.get("X-RateLimit-Limit", "")
            return json.loads(r.read().decode("utf-8")), usage, limit
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise Limit()
        if e.code == 401:
            print("FEHLER: Strava hat den Zugang abgelehnt (Token oder Berechtigung).")
            sys.exit(1)
        if e.code == 404:
            return None, "", ""
        raise


def short_left(usage, limit):
    try:
        u = int(usage.split(",")[0])
        l = int(limit.split(",")[0])
        return l - u
    except (ValueError, IndexError):
        return 99


def get_access_token():
    cid = os.environ.get("STRAVA_CLIENT_ID", "").strip()
    sec = os.environ.get("STRAVA_CLIENT_SECRET", "").strip()
    ref = os.environ.get("STRAVA_REFRESH_TOKEN", "").strip()
    if not (cid and sec and ref):
        print("Hinweis: Strava-Zugang fehlt (STRAVA_CLIENT_ID, STRAVA_CLIENT_SECRET, "
              "STRAVA_REFRESH_TOKEN). Strava-Analyse wird uebersprungen.")
        sys.exit(0)
    try:
        data, _, _ = call(TOKEN_URL, data={"client_id": cid, "client_secret": sec,
                                           "grant_type": "refresh_token", "refresh_token": ref})
    except urllib.error.HTTPError as e:
        print(f"FEHLER: Token-Abruf bei Strava fehlgeschlagen (Statuscode {e.code}).")
        sys.exit(1)
    if data.get("refresh_token") and data["refresh_token"] != ref:
        print("::warning title=Strava-Refresh-Token geaendert::Strava hat einen neuen "
              "Refresh-Token ausgegeben. Funktioniert der alte weiter, ist nichts zu tun.")
    return data["access_token"]


def load_cache():
    try:
        with open(OUT, encoding="utf-8") as f:
            c = json.load(f)
        if isinstance(c, dict) and isinstance(c.get("activities"), dict):
            return c
    except (OSError, json.JSONDecodeError):
        pass
    return {"version": 1, "activities": {}}


def process(token, summary):
    aid = str(summary["id"])
    typ = summary.get("sport_type") or summary.get("type")
    detail, _, _ = call(f"{API}/activities/{aid}", token)
    keys = "time,velocity_smooth,heartrate,watts,distance"
    st, usage, limit = call(f"{API}/activities/{aid}/streams?keys={keys}&key_by_type=true", token)
    st = st or {}
    g = lambda k: (st.get(k) or {}).get("data")
    time = g("time")
    if not time:
        return None, usage, limit
    start = (summary.get("start_date_local") or "")[:16].replace("T", " ")
    entry = {"start": start, "dur": int(summary.get("moving_time") or 0),
             "km": round((summary.get("distance") or 0) / 1000.0, 1)}
    if typ in RUN_TYPES:
        blocks, dec = analyse_run(time, g("velocity_smooth"), g("distance"), g("heartrate"))
        entry.update({"sport": "Lauf", "blocks": blocks, "dec": dec})
    else:
        w = g("watts")
        if not w:
            entry.update({"sport": "Rad", "blocks": [], "dec": None, "np": None, "avgw": None, "nowatts": True})
        else:
            blocks, dec, np_, avg = analyse_ride(time, w, g("heartrate"))
            entry.update({"sport": "Rad", "blocks": blocks, "dec": dec, "np": np_, "avgw": avg})
    desc = " ".join(str((detail or {}).get("description") or "").split())
    if desc and TRAINING.search(desc):
        entry["desc"] = desc[:160]
    return entry, usage, limit


def main():
    cache = load_cache()
    token = get_access_token()
    acts = cache["activities"]
    if acts:
        last = max(a["start"] for a in acts.values())
        since = dt.datetime.fromisoformat(last.replace(" ", "T")) - dt.timedelta(days=7)
    else:
        since = dt.datetime.now() - dt.timedelta(days=DAYS)
    after = int(since.timestamp())
    todo, page = [], 1
    while page <= 10:
        items, _, _ = call(f"{API}/athlete/activities?after={after}&per_page=100&page={page}", token)
        if not items:
            break
        todo.extend(items)
        if len(items) < 100:
            break
        page += 1
    todo = [a for a in todo if str(a["id"]) not in acts
            and (a.get("sport_type") or a.get("type")) in RUN_TYPES | RIDE_TYPES
            and (a.get("moving_time") or 0) >= 600]
    todo.sort(key=lambda a: a.get("start_date_local", ""), reverse=True)
    print(f"Strava: {len(todo)} neue Einheiten, verarbeitet werden hoechstens {MAX_NEW}.")
    done = 0
    for a in todo[:MAX_NEW]:
        try:
            entry, usage, limit = process(token, a)
        except Limit:
            print("Hinweis: Strava-Abruflimit erreicht. Der Rest folgt beim naechsten Lauf.")
            break
        except urllib.error.HTTPError as e:
            print(f"Hinweis: Einheit uebersprungen (Statuscode {e.code}).")
            continue
        if entry:
            acts[str(a["id"])] = entry
            done += 1
        if short_left(usage, limit) <= 4:
            print("Hinweis: Strava-Limit fast erreicht, Pause bis zum naechsten Lauf.")
            break
    cutoff = (dt.datetime.now() - dt.timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    cache["activities"] = {k: v for k, v in acts.items() if v["start"][:10] >= cutoff}
    cache["updated"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    cache["ftp"], cache["hm_pace"] = FTP, HM_PACE
    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    nb = sum(len(v["blocks"]) for v in cache["activities"].values())
    print(f"Neu analysiert: {done}, gespeichert: {len(cache['activities'])} Einheiten, {nb} Bloecke.")


if __name__ == "__main__":
    main()
