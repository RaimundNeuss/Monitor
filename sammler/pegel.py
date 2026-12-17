#!/usr/bin/env python3
"""
Köln-Monitor · Datensammler Rheinpegel Köln

Holt Wasserstand (W, cm) und Abfluss (Q, m³/s) des Pegels Köln (Rhein-km 688)
von der REST-Schnittstelle von PEGELONLINE. Die Schnittstelle liefert nur die
letzten 31 Tage im 15-Minuten-Takt; das Archiv seit 2000 wurde einmalig aus dem
Rohdaten-Download von PEGELONLINE übernommen (Aufruf mit --import).

Schreibt
  docs/data/pegel.json         Stand, 15-Minuten-Werte der letzten 8 Tage und
                               Tageswerte von Vorjahr und laufendem Jahr (stündlich)
  docs/data/pegel_archiv.json  Tageswerte vom 01.01.2000 bis zum Ende des Vorjahres
                               (ändert sich praktisch nur um den Jahreswechsel)

Tageswerte je Kalendertag (gesetzliche Zeit, Europe/Berlin): Mittel, Tiefst- und
Höchstwert aus den 15-Minuten-Werten. Ein Tag braucht mindestens 48 Werte (12 Stunden),
sonst bleibt er leer. Der laufende Tag ist vorläufig.

Quelle: PEGELONLINE, Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV),
ungeprüfte Rohdaten, Lizenz: Datenlizenz Deutschland – Zero – Version 2.0.

Aufruf:
    python sammler/pegel.py                       # abrufen, prüfen, speichern
    python sammler/pegel.py --trocken             # abrufen und prüfen, nichts speichern
    python sammler/pegel.py --import W.json Q.json   # Archiv aus dem Rohdaten-Download aufbauen

Nur Standardbibliothek, keine Abhängigkeiten.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

UUID = "a6ee8177-107b-47dd-bcfd-30960ccc6e9c"
API = f"https://www.pegelonline.wsv.de/webservices/rest-api/v2/stations/{UUID}"
DATEN = Path(__file__).resolve().parent.parent / "docs" / "data"
ZIEL = DATEN / "pegel.json"
ARCHIV = DATEN / "pegel_archiv.json"
BERLIN = ZoneInfo("Europe/Berlin")
ARCHIV_START = date(2000, 1, 1)
VERLAUF_TAGE = 8
MIN_WERTE_JE_TAG = 48

GRENZEN = {"w": (0, 1400), "q": (100, 15_000)}   # plausible Werte am Pegel Köln
SPRUNG = {"w": 60, "q": 800}                     # Einzelwert, der so weit von beiden Nachbarn abweicht, gilt als Ausreißer

SCHWELLEN = [  # Kölner Pegel in cm; vom Widget dezent an der Skala angezeigt
    {"cm": 297, "text": "langjähriges Mittel"},
    {"cm": 450, "text": "Hochwasser"},
    {"cm": 830, "text": "Schifffahrt eingestellt"},
    {"cm": 1070, "text": "Katastrophenalarm"},
    {"cm": 1130, "text": "Altstadt überflutet"},
]
FELDER = ["w_mittel", "w_min", "w_max", "q_mittel", "q_min", "q_max"]


class Abbruch(Exception):
    """Fehler, bei dem nichts veröffentlicht werden darf."""


# ---------------------------------------------------------------- Messwerte

def zeit(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(timezone.utc)


def abrufen(groesse: str, versuche: int = 3) -> list[dict]:
    url = f"{API}/{groesse}/measurements.json?start=P31D"
    fehler = None
    for v in range(1, versuche + 1):
        try:
            anfrage = urllib.request.Request(url, headers={"User-Agent": "Koeln-Monitor/0.1 (Datensammler)"})
            with urllib.request.urlopen(anfrage, timeout=60) as antwort:
                return json.loads(antwort.read().decode("utf-8"))
        except Exception as e:
            fehler = e
            time.sleep(5 * v)
    raise Abbruch(f"Abruf {groesse} fehlgeschlagen: {fehler}")


def bereinigen(roh: list[dict], art: str) -> tuple[dict[datetime, float], list[str]]:
    """Zeitstempel -> Wert; entfernt Fehlwerte, Unplausibles und einzelne Ausreißer."""
    lo, hi = GRENZEN[art]
    werte, hinweise = {}, []
    for m in roh:
        v = m.get("value")
        if v is None or v == -777:
            continue
        if not lo <= v <= hi:
            hinweise.append(f"{art.upper()} {m['timestamp']}: {v} außerhalb {lo}–{hi}, verworfen")
            continue
        werte[zeit(m["timestamp"])] = float(v)
    reihe = sorted(werte)
    for a, b, c in zip(reihe, reihe[1:], reihe[2:]):
        if (c - a) <= timedelta(minutes=45):
            va, vb, vc = werte.get(a), werte.get(b), werte.get(c)
            if None not in (va, vb, vc) and abs(vb - va) > SPRUNG[art] and abs(vb - vc) > SPRUNG[art] and abs(va - vc) < SPRUNG[art] / 3:
                hinweise.append(f"{art.upper()} {b.isoformat()}: Ausreißer {vb:g} (Nachbarn {va:g}/{vc:g}), verworfen")
                del werte[b]
    return werte, hinweise


def tageswerte(w: dict[datetime, float], q: dict[datetime, float], heute: date | None = None) -> dict[str, list]:
    """Kalendertag (Berlin) -> [w_mittel, w_min, w_max, q_mittel, q_min, q_max]."""
    gruppen: dict[date, dict[str, list[float]]] = {}
    for art, reihe in (("w", w), ("q", q)):
        for t, v in reihe.items():
            gruppen.setdefault(t.astimezone(BERLIN).date(), {"w": [], "q": []})[art].append(v)
    tage = {}
    for tag, g in gruppen.items():
        zeile = []
        for art in ("w", "q"):
            v = g[art]
            if len(v) >= MIN_WERTE_JE_TAG or (tag == heute and v):
                zeile += [round(sum(v) / len(v)), round(min(v)), round(max(v))]
            else:
                zeile += [None, None, None]
        if any(x is not None for x in zeile):
            tage[tag.isoformat()] = zeile
    return tage


# ---------------------------------------------------------------- Dateien

def spalten(tage: dict[str, list], von: date, bis: date) -> dict:
    n = (bis - von).days + 1
    aus = {"start": von.isoformat(), "ende": bis.isoformat()}
    for i, f in enumerate(FELDER):
        aus[f] = [(tage.get((von + timedelta(d)).isoformat()) or [None] * 6)[i] for d in range(n)]
    return aus


def zeilen(block: dict | None) -> dict[str, list]:
    if not block:
        return {}
    von = date.fromisoformat(block["start"])
    tage = {}
    for d in range(len(block["w_mittel"])):
        zeile = [block[f][d] for f in FELDER]
        if any(x is not None for x in zeile):
            tage[(von + timedelta(d)).isoformat()] = zeile
    return tage


def kopf() -> dict:
    return {
        "thema": "Rheinpegel Köln",
        "quelle": "PEGELONLINE, Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV)",
        "quelle_url": "https://pegelonline.wsv.de/gast/stammdaten?pegelnr=2730010",
        "lizenz": "Datenlizenz Deutschland – Zero – Version 2.0",
        "hinweis": "Ungeprüfte Rohdaten. Tageswerte: Mittel, Tiefst- und Höchstwert der 15-Minuten-Werte.",
        "pegel": {"name": "Köln", "gewaesser": "Rhein", "km": 688.0, "nummer": "2730010", "uuid": UUID},
        "einheiten": {"w": "cm", "q": "m³/s"},
        "schwellen": SCHWELLEN,
    }


def verlauf(w: dict, q: dict, jetzt: datetime) -> dict:
    ende = max(list(w) + list(q))
    start = ende - timedelta(days=VERLAUF_TAGE)
    raster = [start + timedelta(minutes=15 * i) for i in range(VERLAUF_TAGE * 96 + 1)]
    def reihe(r):
        return [None if r.get(t) is None else round(r[t]) for t in raster]
    return {"t0": start.isoformat().replace("+00:00", "Z"), "schritt_min": 15, "w": reihe(w), "q": reihe(q)}


def schreiben(datei: Path, daten: dict, trocken: bool) -> bool:
    text = json.dumps(daten, ensure_ascii=False, separators=(",", ":")) + "\n"
    if datei.exists() and datei.read_text(encoding="utf-8") == text:
        return False
    if not trocken:
        datei.parent.mkdir(parents=True, exist_ok=True)
        datei.write_text(text, encoding="utf-8")
    return True


def veroeffentlichen(alle_tage: dict, w: dict, q: dict, jetzt: datetime, trocken: bool) -> None:
    heute = jetzt.astimezone(BERLIN).date()
    vorjahr_start = date(heute.year - 1, 1, 1)
    # Archiv bis Ende des Vorjahres; das Vorjahr steht zusätzlich in pegel.json (für die Standardansicht)
    archiv = {**kopf(), "inhalt": "Tageswerte seit 2000 bis zum Ende des Vorjahres",
              "tage": spalten(alle_tage, ARCHIV_START, date(heute.year - 1, 12, 31))}
    lw, lq = max(w), (max(q) if q else None)
    haupt = {
        **kopf(),
        "abgerufen": jetzt.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "stand": {
            "zeit": lw.isoformat().replace("+00:00", "Z"), "w": round(w[lw]),
            "q_zeit": lq.isoformat().replace("+00:00", "Z") if lq else None, "q": round(q[lq]) if lq else None,
        },
        "verlauf": verlauf(w, q, jetzt),
        "tage": spalten(alle_tage, vorjahr_start, heute),
        "heute_vorlaeufig": True,
    }
    a = schreiben(ARCHIV, archiv, trocken)
    h = schreiben(ZIEL, haupt, trocken)
    print(f"pegel.json {'aktualisiert' if h else 'unverändert'}, pegel_archiv.json {'aktualisiert' if a else 'unverändert'}"
          f" – Stand {lw.astimezone(BERLIN):%d.%m.%Y %H:%M}: {round(w[lw])} cm" + (f", {round(q[lq])} m³/s" if lq else ""))


# ---------------------------------------------------------------- Abläufe

def lauf(trocken: bool) -> int:
    jetzt = datetime.now(timezone.utc)
    try:
        w, hw = bereinigen(abrufen("W"), "w")
        try:
            q, hq = bereinigen(abrufen("Q"), "q")
        except Abbruch as e:
            q, hq = {}, [f"Abfluss nicht verfügbar: {e}"]
        if len(w) < 96:
            raise Abbruch(f"Nur {len(w)} Wasserstände erhalten.")
        alter = jetzt - max(w)
        if alter > timedelta(hours=12):
            raise Abbruch(f"Neuester Wasserstand ist {alter} alt.")
    except Abbruch as fehler:
        print(f"ABBRUCH: {fehler}\nDie veröffentlichten Dateien bleiben unverändert.", file=sys.stderr)
        return 1
    for h in hw + hq:
        print("Hinweis:", h)

    alt_haupt = json.loads(ZIEL.read_text(encoding="utf-8")) if ZIEL.exists() else {}
    alt_archiv = json.loads(ARCHIV.read_text(encoding="utf-8")) if ARCHIV.exists() else {}
    alle = {**zeilen(alt_archiv.get("tage")), **zeilen(alt_haupt.get("tage"))}
    heute = jetzt.astimezone(BERLIN).date()
    neu = tageswerte(w, q, heute)
    erster = min(neu)  # erster Tag im 31-Tage-Fenster ist meist unvollständig: vorhandene Werte behalten
    for tag, zeile in neu.items():
        if tag == erster and tag in alle:
            continue
        alt = alle.get(tag) or [None] * 6   # fehlt z. B. der Abfluss, bleiben ältere Werte stehen
        alle[tag] = [n if n is not None else a for n, a in zip(zeile, alt)]
    veroeffentlichen(alle, w, q, jetzt, trocken)
    return 0


def importieren(datei_w: str, datei_q: str) -> int:
    """Baut beide Dateien aus dem Rohdaten-Download von PEGELONLINE (JSON) auf."""
    def laden(pfad, art):
        roh = json.loads(Path(pfad).read_text(encoding="utf-8"))
        werte, hinweise = bereinigen(roh, art)
        print(f"{art.upper()}: {len(roh)} Werte gelesen, {len(werte)} übernommen, {len(hinweise)} verworfen")
        for h in hinweise[:20]:
            print("  ", h)
        return werte
    w, q = laden(datei_w, "w"), laden(datei_q, "q")
    jetzt = max(w)
    alle = tageswerte(w, q, jetzt.astimezone(BERLIN).date())
    veroeffentlichen(alle, w, q, jetzt, trocken=False)
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--trocken", action="store_true")
    p.add_argument("--import", dest="imp", nargs=2, metavar=("W_JSON", "Q_JSON"))
    args = p.parse_args()
    if args.imp:
        return importieren(*args.imp)
    return lauf(args.trocken)


if __name__ == "__main__":
    sys.exit(main())
