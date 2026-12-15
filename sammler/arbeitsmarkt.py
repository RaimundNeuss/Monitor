#!/usr/bin/env python3
"""
Köln-Monitor · Datensammler Arbeitsmarkt

Ruft die "Eckwerte Arbeitslosigkeit" der Statistik der Bundesagentur für Arbeit
für Köln, NRW und Deutschland ab, prüft die Werte und schreibt sie in
docs/data/arbeitsmarkt.json. Bereits gespeicherte Monate bleiben erhalten,
so wächst das Archiv mit jedem Lauf.

Aufruf:
    python sammler/arbeitsmarkt.py            # abrufen, prüfen, speichern
    python sammler/arbeitsmarkt.py --dump     # nur Rohtabellen anzeigen (zum Prüfen)
    python sammler/arbeitsmarkt.py --trocken  # abrufen und prüfen, nichts speichern

Schnittstelle (Stand Dezember 2026):
https://statistik.arbeitsagentur.de/DE/Statischer-Content/Service/API/API-ALO.html
Pro Aufruf liefert sie eine Region als Semikolon-CSV: aktueller Berichtsmonat,
Vormonat und Vorjahresmonat, dazu die Veränderung zum Vorjahr (absolut, in %).
Die Regionsnamen sind die amtlichen Namen der BA. Bestände sind auf Vielfache
von zehn gerundet (statistische Geheimhaltung).

Nur Standardbibliothek, keine Abhängigkeiten.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASIS = "https://statistik-dr.arbeitsagentur.de/bifrontend/bids-api/ct/v1/tableFetch/csv/"

# Schlüssel im JSON, Anzeigename, Tabelle der BA, Filter (amtlicher Name)
REGIONEN = [
    ("koeln", "Köln", "EckwerteTabelleALOKr", {"Kreis": "Köln, Stadt"}),
    ("nrw", "NRW", "EckwerteTabelleALOBL", {"Bundesland": "Nordrhein-Westfalen"}),
    ("deutschland", "Deutschland", "EckwerteTabelleALOD", {}),
]

ZIEL = Path(__file__).resolve().parent.parent / "docs" / "data" / "arbeitsmarkt.json"

# Plausibilitätsgrenzen: was außerhalb liegt, wird nicht veröffentlicht
GRENZEN = {
    "quote": (0.5, 30.0),
    "arbeitslose": {"koeln": (10_000, 200_000), "nrw": (300_000, 2_000_000), "deutschland": (1_000_000, 8_000_000)},
}
MAX_SPRUNG_QUOTE = 1.5  # Prozentpunkte zum Vormonat; mehr ist verdächtig

MONATE = {
    "jan": 1, "januar": 1, "feb": 2, "februar": 2, "mrz": 3, "mär": 3, "märz": 3, "maerz": 3,
    "apr": 4, "april": 4, "mai": 5, "jun": 6, "juni": 6, "jul": 7, "juli": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "okt": 10, "oktober": 10,
    "nov": 11, "november": 11, "dez": 12, "dezember": 12,
}


class Abbruch(Exception):
    """Fehler, bei dem nichts veröffentlicht werden darf."""


# ---------------------------------------------------------------- Abruf

def abrufen(tabelle: str, filter_: dict[str, str], versuche: int = 3) -> str:
    url = BASIS + tabelle
    if filter_:
        url += "?" + urllib.parse.urlencode(filter_, quote_via=urllib.parse.quote)
    letzter_fehler = None
    for versuch in range(1, versuche + 1):
        try:
            anfrage = urllib.request.Request(url, headers={"User-Agent": "Koeln-Monitor/0.1 (Datensammler)"})
            with urllib.request.urlopen(anfrage, timeout=60) as antwort:
                roh = antwort.read()
            for kodierung in ("utf-8-sig", "cp1252", "latin-1"):
                try:
                    text = roh.decode(kodierung)
                    break
                except UnicodeDecodeError:
                    continue
            if "Datensatz leer" in text or not text.strip():
                raise Abbruch(f"Leere Antwort für {tabelle} {filter_} – Regionsname prüfen.")
            return text
        except Abbruch:
            raise
        except Exception as fehler:  # Netzwerk, Zeitüberschreitung, HTTP-Fehler
            letzter_fehler = fehler
            time.sleep(5 * versuch)
    raise Abbruch(f"Abruf fehlgeschlagen ({url}): {letzter_fehler}")


# ---------------------------------------------------------------- Auswertung

def zeilen(text: str) -> list[list[str]]:
    probe = text[:4000]
    trenner = ";" if probe.count(";") >= probe.count(",") else ","
    return [[z.strip().strip('"') for z in zeile] for zeile in csv.reader(io.StringIO(text), delimiter=trenner)]


def zahl(wert: str) -> float | None:
    """Deutsche Zahl lesen: '55.813' -> 55813, '8,9' -> 8.9; '*', '-', 'x' -> None."""
    w = wert.replace(" ", "").replace(" ", "").replace("%", "")
    if not w or not re.search(r"\d", w):
        return None
    w = w.replace(".", "").replace(",", ".")
    try:
        return float(w)
    except ValueError:
        return None


def monat_aus_text(text: str) -> str | None:
    """'Nov 2026', 'November 2026', '11/2026', '2026-11' -> '2026-11'."""
    t = text.lower().strip()
    m = re.search(r"(20\d\d)[-/.](\d{1,2})\b", t)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}"
    m = re.search(r"\b(\d{1,2})[/.](20\d\d)\b", t)
    if m:
        return f"{m.group(2)}-{int(m.group(1)):02d}"
    m = re.search(r"([a-zä]+)\.?\s*(20\d\d)", t)
    if m and m.group(1) in MONATE:
        return f"{m.group(2)}-{MONATE[m.group(1)]:02d}"
    return None


def monatsspalten(tabelle: list[list[str]]) -> tuple[int, dict[int, str]]:
    """Kopfzeile mit den meisten Monatsangaben finden; liefert Zeilennummer und {Spalte: Monat}."""
    beste = (-1, {})
    for nr, zeile in enumerate(tabelle[:15]):
        # Spalten wie "Veränderung November 2026 zum Vorjahresmonat" sind keine Monate
        spalten = {i: m for i, zelle in enumerate(zeile)
                   if "veränder" not in zelle.lower() and (m := monat_aus_text(zelle))}
        if len(spalten) > len(beste[1]):
            beste = (nr, spalten)
    if len(beste[1]) < 2:
        raise Abbruch("Keine Kopfzeile mit Monatsangaben gefunden – Tabellenaufbau mit --dump prüfen.")
    return beste


def zeile_finden(tabelle, ab: int, muss: list[str], nicht: list[str] = ()) -> list[str] | None:
    for zeile in tabelle[ab + 1:]:
        kopf = " ".join(zeile[:3]).lower()
        if all(w in kopf for w in muss) and not any(w in kopf for w in nicht):
            return zeile
    return None


def auswerten(schluessel: str, text: str) -> dict[str, dict[str, float]]:
    tabelle = zeilen(text)
    kopf_nr, spalten = monatsspalten(tabelle)

    arbeitslose = (zeile_finden(tabelle, kopf_nr, ["arbeitslose", "insgesamt"], ["quote", "sgb"])
                   or zeile_finden(tabelle, kopf_nr, ["arbeitslose"], ["quote", "sgb", "unterbesch"]))
    quote = (zeile_finden(tabelle, kopf_nr, ["arbeitslosenquote", "alle"], ["sgb"])
             or zeile_finden(tabelle, kopf_nr, ["quote", "alle zivilen"], ["sgb"])
             or zeile_finden(tabelle, kopf_nr, ["arbeitslosenquote"], ["sgb", "abhängig"]))
    if not arbeitslose or not quote:
        raise Abbruch(f"{schluessel}: Zeile 'Arbeitslose' oder 'Arbeitslosenquote' nicht gefunden – mit --dump prüfen.")

    monate: dict[str, dict[str, float]] = {}
    for spalte, monat in spalten.items():
        a = zahl(arbeitslose[spalte]) if spalte < len(arbeitslose) else None
        q = zahl(quote[spalte]) if spalte < len(quote) else None
        if a is None and q is None:
            continue
        monate[monat] = {"arbeitslose": int(a) if a is not None else None, "quote": q}
    if not monate:
        raise Abbruch(f"{schluessel}: keine Werte gelesen.")
    return monate


# ---------------------------------------------------------------- Prüfung

def pruefen(neu: dict[str, dict], alt: dict) -> list[str]:
    hinweise = []
    berichtsmonate = {k: max(v) for k, v in neu.items()}
    if len(set(berichtsmonate.values())) != 1:
        raise Abbruch(f"Regionen haben verschiedene Berichtsmonate: {berichtsmonate}")
    for k, monate in neu.items():
        for monat, w in monate.items():
            q, a = w.get("quote"), w.get("arbeitslose")
            if q is not None and not (GRENZEN["quote"][0] <= q <= GRENZEN["quote"][1]):
                raise Abbruch(f"{k} {monat}: Quote {q} unplausibel.")
            lo, hi = GRENZEN["arbeitslose"][k]
            if a is not None and not (lo <= a <= hi):
                raise Abbruch(f"{k} {monat}: Arbeitslose {a} unplausibel.")
            vorher = alt.get("regionen", {}).get(k, {}).get("monate", {}).get(monat)
            if vorher and vorher.get("quote") is not None and q is not None and vorher["quote"] != q:
                hinweise.append(f"{k} {monat}: Quote korrigiert {vorher['quote']} -> {q} (Revision der BA)")
        reihe = sorted(monate)
        for m1, m2 in zip(reihe, reihe[1:]):
            q1, q2 = monate[m1].get("quote"), monate[m2].get("quote")
            if q1 is not None and q2 is not None and abs(q2 - q1) > MAX_SPRUNG_QUOTE:
                raise Abbruch(f"{k}: Sprung {m1}->{m2} von {q1} auf {q2} – bitte prüfen.")
    return hinweise


# ---------------------------------------------------------------- Ablauf

def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--dump", action="store_true", help="Rohtabellen ausgeben und beenden")
    p.add_argument("--trocken", action="store_true", help="nichts speichern")
    args = p.parse_args()

    alt = json.loads(ZIEL.read_text(encoding="utf-8")) if ZIEL.exists() else {}

    neu: dict[str, dict] = {}
    for schluessel, name, tabelle, filter_ in REGIONEN:
        text = abrufen(tabelle, filter_)
        if args.dump:
            print(f"\n===== {name} ({tabelle} {filter_}) =====")
            for nr, zeile in enumerate(zeilen(text)[:40]):
                print(f"{nr:>3}: {zeile}")
            continue
        neu[schluessel] = auswerten(schluessel, text)
    if args.dump:
        return 0

    try:
        hinweise = pruefen(neu, alt)
    except Abbruch as fehler:
        print(f"ABBRUCH: {fehler}\nDie veröffentlichte Datei bleibt unverändert.", file=sys.stderr)
        return 1

    regionen = {}
    for schluessel, name, _, _ in REGIONEN:
        monate = dict(alt.get("regionen", {}).get(schluessel, {}).get("monate", {}))
        monate.update(neu[schluessel])  # neue Werte (auch Revisionen) überschreiben alte
        regionen[schluessel] = {"name": name, "monate": dict(sorted(monate.items()))}

    daten = {
        "thema": "Arbeitsmarkt",
        "kennzahl": "Arbeitslosenquote bezogen auf alle zivilen Erwerbspersonen",
        "quelle": "Statistik der Bundesagentur für Arbeit",
        "quelle_url": "https://statistik.arbeitsagentur.de/",
        "berichtsmonat": max(neu["koeln"]),
        "abgerufen": alt.get("abgerufen"),
        "beispieldaten": False,
        "hinweis": "Zahl der Arbeitslosen von der BA auf Vielfache von zehn gerundet.",
        "regionen": regionen,
    }

    # Nur speichern, wenn sich an den Werten etwas geändert hat
    vergleich = lambda d: json.dumps({k: d.get(k) for k in ("berichtsmonat", "regionen")}, sort_keys=True)
    if alt and not alt.get("beispieldaten") and vergleich(alt) == vergleich(daten):
        print(f"Keine neuen Daten (Berichtsmonat {daten['berichtsmonat']}).")
        return 0

    daten["abgerufen"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for h in hinweise:
        print("Hinweis:", h)
    if args.trocken:
        print(json.dumps(daten, ensure_ascii=False, indent=2))
        return 0
    ZIEL.parent.mkdir(parents=True, exist_ok=True)
    ZIEL.write_text(json.dumps(daten, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Gespeichert: Berichtsmonat {daten['berichtsmonat']} -> {ZIEL}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
