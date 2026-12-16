#!/usr/bin/env python3
"""Sofa-Web-App (Stufe G): erstellt sofa.json mit den Reihen der Startseite, daneben tipps.json (Filmtipps für App und NAS).

Fragt einen laufenden Mediathek-Plus-Server (NAS-Fassung, z. B. das Docker-Image) über seine
Web-Schnittstelle ab – dort steckt die ganze Logik (Film-Themen der Sender, filmdienst, TMDB).
Das TMDB-Token bleibt beim Server, in der Datei stehen nur Plakat-Adressen.

    python3 scripts/sofa-export.py http://127.0.0.1:8080 build-sofa/sofa.json
"""
import json
import os
import re
import sys
import time
import urllib.request

SERVER = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8080"
OUT = sys.argv[2] if len(sys.argv) > 2 else "sofa.json"

# Höchstzahl Einträge je Reihe in der Datei (Serien: Folgen, werden in der Web-App zu Karten)
# „Kurz & gut“ – gleiche Themen wie SHORT_TOPICS in src/lib/sofa/store.svelte.ts
SHORT = ["ausstellung", "fotogr", "rezept,kochen", "architektur", "musik,konzert", "theater", "literatur,buchtipp", "natur,tiere"]
LIMITS = {"films": 160, "series": 400, "docs": 200, "kids": 200, "expiring": 80, "live": 80}
# Diese Felder braucht die Web-App; der Rest bleibt draußen (Dateigröße)
KEEP = (
    "url title kind channel topic description duration timestamp website subtitle urlStd availableUntil "
    "downloadable ovUrl ovSubtitle ovLang multiAudio series season episode variant ovOnly pick added"
).split()


def call(cmd, args=None, timeout=300):
    req = urllib.request.Request(
        f"{SERVER}/api/{cmd}",
        data=json.dumps(args or {}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read())


def reason(e):
    """Fehlertext in einer Zeile; bei einer Fehlerantwort des Servers dessen Meldung"""
    return " ".join((e.read().decode(errors="replace") if hasattr(e, "read") else str(e)).split())[:200]


def fetch_picks():
    """Filmtipps vom Server. filmdienst.de ist manchmal kurz nicht erreichbar (16.12.2026): drei Versuche.
    None, wenn es dabei bleibt."""
    for pause in (20, 40, None):
        try:
            return call("filmdienst_list")
        except OSError as e:  # auch HTTPError, URLError und Zeitüberschreitung
            print(f"Filmtipps nicht geladen: {reason(e)}", file=sys.stderr)
            if pause:
                time.sleep(pause)
    return None


def last_export():
    """Die zuletzt veröffentlichte sofa.json, leer beim ersten Mal"""
    try:
        with open(OUT, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def slim(v):
    out = {k: v[k] for k in KEEP if k in v and v[k] not in ("", None)}
    # Pflichtfelder der Oberfläche
    for k, d in (("suggestedName", ""), ("preview", ""), ("downloadedAt", 0), ("onDisk", False)):
        out.setdefault(k, d)
    for k in ("ovUrl", "ovSubtitle", "subtitle", "urlStd", "website", "series", "description", "topic"):
        out.setdefault(k, "")
    for k in ("season", "episode", "duration", "timestamp", "availableUntil"):
        out.setdefault(k, 0)
    for k in ("variant", "ovOnly", "multiAudio"):
        out.setdefault(k, False)
    out.setdefault("downloadable", True)
    return out


def series_key(v):
    """Serienname klein, nur Buchstaben und Ziffern (Folgen ohne Serienangabe: Thema)"""
    if not v.get("episode") and not v.get("series"):
        return ""
    return re.sub(r"[\W_]+", "", (v.get("series") or v.get("topic") or "").lower())


def export_tips():
    """4.6: tipps.json – die fertig ausgelesenen Filmtipps für App und NAS (src-tauri/src/tips.rs).

    Liest der Server sie nicht vollständig aus (filmdienst umgebaut, Feed weg) oder kennt er den Befehl
    noch nicht, bleibt die letzte gute Datei stehen; nach zwei Tagen lesen die Apps wieder selbst aus."""
    path = os.path.join(os.path.dirname(OUT) or ".", "tipps.json")
    try:
        tips = call("tips_export")
    except Exception as e:
        print(f"::warning::tipps.json nicht erneuert: {reason(e)}", file=sys.stderr)
        return
    with open(path, "w", encoding="utf-8") as f:
        json.dump(tips, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{path}: {len(tips['films'])} Tipps, {len(tips['hidden'])} ausgeblendet", file=sys.stderr)


def main():
    started = time.time()
    last = last_export()
    # Zuerst die Filmtipps: Auch „expiring“ kommt aus ihnen, der Server behält sie danach im Speicher. Gibt es
    # sie gerade nicht, bleiben beide Reihen aus der letzten Datei stehen (ohne inzwischen Abgelaufenes).
    tips = fetch_picks()
    kept = {}
    if tips is None:
        old = last.get("shelves") or {}
        if not old.get("picks"):
            sys.exit("Keine Filmtipps, und in der letzten Datei stehen auch keine")
        kept = {k: [v for v in old.get(k) or [] if not 0 < v["availableUntil"] < started] for k in ("picks", "expiring")}
        print("::warning::Filmtipps nicht erneuert, die aus der letzten Datei bleiben stehen", file=sys.stderr)
    shelves = {}
    for kind, limit in LIMITS.items():
        if kind in kept:
            shelves[kind] = kept[kind]
            print(f"{kind}: {len(shelves[kind])} (letzte Datei)", file=sys.stderr)
            continue
        shelves[kind] = [slim(v) for v in call("sofa_shelf", {"kind": kind, "channel": None})[:limit]]
        print(f"{kind}: {len(shelves[kind])}", file=sys.stderr)
    for words in SHORT:
        shelves[f"short:{words}"] = [slim(v) for v in call("sofa_shelf", {"kind": f"short:{words}", "channel": None})[:40]]
    print(f"Kurz & gut: {sum(len(shelves[f'short:{w}']) for w in SHORT)}", file=sys.stderr)
    if tips is None:
        shelves["picks"] = kept["picks"]
    else:
        shelves["picks"] = [slim(v) for v in tips if not (v.get("media") or {}).get("played")]
    print(f"picks: {len(shelves['picks'])}", file=sys.stderr)
    stage = call("film_of_the_day")
    if stage:
        stage = [slim(stage[0]), stage[1]]

    # Filminfos (Plakat, Jahr, Genre, Bewertung) für Filme, Bilder für Serien/Dokus/Kinder/Live
    films = [v for k in ("films", "picks", "expiring") for v in shelves[k] if not v.get("episode")]
    infos = call("film_info", {"videos": films, "request": None}, timeout=900) if films else {}
    if stage:
        infos[stage[0]["url"]] = stage[1]
    rest = [v for k in ("series", "docs", "kids", "picks") for v in shelves[k] if not (infos.get(v["url"]) or {}).get("poster")]
    # Filme mit Plakat: dazu das Szenenbild des Senders – für das große Bild oben in der Detailansicht
    seen = {v["url"] for v in rest}
    rest += [v for k in ("films", "expiring", "picks") for v in shelves[k] if v["url"] not in seen and not seen.add(v["url"])]
    # Kurzbeiträge: Vorschaubild der Senderseite
    rest += [v for w in SHORT for v in shelves[f"short:{w}"] if v["url"] not in seen and not seen.add(v["url"])]
    art = call("artwork", {"videos": rest}, timeout=900) if rest else {}

    # Trailer: nur für das, was vorne steht (eine Anfrage je Film)
    ids = []
    for v in ([stage[0]] if stage else []) + shelves["picks"] + shelves["expiring"] + shelves["films"][:60]:
        tmdb = (infos.get(v["url"]) or {}).get("tmdb")
        if tmdb and tmdb not in ids:
            ids.append(tmdb)
    trailers = {}
    for tmdb in ids:
        try:
            trailers[str(tmdb)] = call("film_trailer", {"id": tmdb}, timeout=60)
        except Exception:
            pass

    # 4.0.2: Bilder je Serie, von Lauf zu Lauf gesammelt – „Weiterschauen“ und „Nächste Folge“ finden so auch
    # dann ein Bild, wenn die Serie längst nicht mehr in den Reihen steht (Schlüssel wie seriesKey in web.ts)
    names = last.get("names") or {}
    for k in ("series", "kids", "docs"):
        for v in shelves[k]:
            key = series_key(v)
            a = art.get(v["url"])
            if key and a:
                names.pop(key, None)
                names[key] = a  # neu einsortiert = zuletzt gesehen
    names = dict(list(names.items())[-2000:])

    data = {"generated": int(time.time()), "stage": stage, "shelves": shelves, "infos": infos, "art": art, "trailers": trailers, "names": names}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    export_tips()
    print(f"{OUT}: {sum(len(s) for s in shelves.values())} Einträge, {len(infos)} Filminfos, {len(art)} Bilder, "
          f"{sum(1 for t in trailers.values() if t)} Trailer – {time.time() - started:.0f} s", file=sys.stderr)


if __name__ == "__main__":
    main()
