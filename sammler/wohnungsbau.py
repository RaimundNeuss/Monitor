#!/usr/bin/env python3
"""
Köln-Monitor · Datensammler Wohnungsbau

Liest die Tabelle "Wohnungsbautätigkeit in Köln – Entwicklung der Bautätigkeit
in den letzten 10 Jahren" von der Statistikseite der Stadt Köln:
baugenehmigte Wohnungen, fertiggestellte Wohnungen und Wohnungen im Bauüberhang
je Jahr. Schreibt docs/data/wohnungsbau.json und behält ältere Jahre, die aus
dem 10-Jahres-Fenster der Seite herausfallen.

Quelle: Stadt Köln – Bauaufsichtsamt / Amt für Stadtentwicklung und Statistik
https://www.stadt-koeln.de/politik-und-verwaltung/statistik/wohnverhaeltnisse-bautaetigkeit-koeln

Aufruf:
    python sammler/wohnungsbau.py            # abrufen, prüfen, speichern
    python sammler/wohnungsbau.py --dump     # gefundene Tabellen anzeigen (zum Prüfen)
    python sammler/wohnungsbau.py --trocken  # abrufen und prüfen, nichts speichern

Nur Standardbibliothek, keine Abhängigkeiten.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

URL = "https://www.stadt-koeln.de/politik-und-verwaltung/statistik/wohnverhaeltnisse-bautaetigkeit-koeln"
ZIEL = Path(__file__).resolve().parent.parent / "docs" / "data" / "wohnungsbau.json"

SPALTEN = {  # Schlüssel im JSON: Wörter, an denen die Spalte im Tabellenkopf erkannt wird
    "genehmigt": ["genehmigt"],
    "fertiggestellt": ["fertig"],
    "ueberhang": ["überhang", "ueberhang"],
}
GRENZEN = (100, 20_000)  # plausible Wohnungszahl je Jahr und Größe


class Abbruch(Exception):
    """Fehler, bei dem nichts veröffentlicht werden darf."""


# ---------------------------------------------------------------- HTML lesen

class Tabellenleser(HTMLParser):
    """Sammelt alle <table> als Listen von Zeilen mit Zelltexten, dazu Überschrift/Caption davor."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tabellen: list[dict] = []
        self._tab = None
        self._zeile = None
        self._zelle = None
        self._letzter_text = ""

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._tab = {"titel": self._letzter_text.strip(), "zeilen": []}
        elif self._tab is not None and tag == "tr":
            self._zeile = []
        elif self._zeile is not None and tag in ("td", "th"):
            self._zelle = []
        elif tag == "caption" and self._tab is not None:
            self._zelle = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._zelle is not None and self._zeile is not None:
            self._zeile.append(" ".join("".join(self._zelle).split()))
            self._zelle = None
        elif tag == "caption" and self._zelle is not None and self._tab is not None:
            self._tab["titel"] = " ".join("".join(self._zelle).split())
            self._zelle = None
        elif tag == "tr" and self._zeile is not None and self._tab is not None:
            if self._zeile:
                self._tab["zeilen"].append(self._zeile)
            self._zeile = None
        elif tag == "table" and self._tab is not None:
            self.tabellen.append(self._tab)
            self._tab = None

    def handle_data(self, data):
        if self._zelle is not None:
            self._zelle.append(data)
        elif data.strip():
            self._letzter_text = data


def abrufen(versuche: int = 3) -> str:
    fehler = None
    for v in range(1, versuche + 1):
        try:
            anfrage = urllib.request.Request(URL, headers={"User-Agent": "Koeln-Monitor/0.1 (Datensammler)"})
            with urllib.request.urlopen(anfrage, timeout=60) as antwort:
                return antwort.read().decode("utf-8", errors="replace")
        except Exception as e:
            fehler = e
            time.sleep(5 * v)
    raise Abbruch(f"Abruf fehlgeschlagen: {fehler}")


def zahl(text: str) -> int | None:
    t = re.sub(r"[\s  .]", "", text)
    return int(t) if t.isdigit() else None


# ---------------------------------------------------------------- Auswertung

def auswerten(html: str) -> dict[str, dict[str, int]]:
    leser = Tabellenleser()
    leser.feed(html)
    for tab in leser.tabellen:
        if not tab["zeilen"]:
            continue
        kopf = [z.lower() for z in tab["zeilen"][0]]
        spalten = {}
        for schluessel, woerter in SPALTEN.items():
            for i, zelle in enumerate(kopf):
                if any(w in zelle for w in woerter):
                    spalten[schluessel] = i
                    break
        if "genehmigt" not in spalten or "fertiggestellt" not in spalten:
            continue
        jahre = {}
        for zeile in tab["zeilen"][1:]:
            if not zeile or not re.fullmatch(r"(19|20)\d\d", zeile[0].strip()):
                continue
            werte = {k: zahl(zeile[i]) if i < len(zeile) else None for k, i in spalten.items()}
            jahre[zeile[0].strip()] = werte
        if jahre:
            return jahre
    raise Abbruch("Tabelle mit 'genehmigt' und 'fertig' im Kopf nicht gefunden – mit --dump prüfen.")


def pruefen(jahre: dict, alt: dict) -> list[str]:
    if len(jahre) < 5:
        raise Abbruch(f"Nur {len(jahre)} Jahre gefunden, erwartet etwa 10.")
    reihe = sorted(int(j) for j in jahre)
    if reihe != list(range(reihe[0], reihe[-1] + 1)):
        raise Abbruch(f"Jahre nicht lückenlos: {reihe}")
    if reihe[-1] < datetime.now().year - 3:
        raise Abbruch(f"Neuestes Jahr {reihe[-1]} ist auffällig alt.")
    hinweise = []
    for j, w in jahre.items():
        for k in ("genehmigt", "fertiggestellt"):
            if w.get(k) is None:
                raise Abbruch(f"{j}: Wert '{k}' fehlt oder ist keine Zahl.")
        for k, v in w.items():
            if v is not None and not (GRENZEN[0] <= v <= GRENZEN[1]):
                raise Abbruch(f"{j}: {k} = {v} unplausibel.")
        vorher = alt.get("jahre", {}).get(j)
        if vorher:
            for k, v in w.items():
                if vorher.get(k) is not None and v is not None and vorher[k] != v:
                    hinweise.append(f"{j} {k}: {vorher[k]} -> {v} (Korrektur der Stadt)")
    return hinweise


# ---------------------------------------------------------------- Ablauf

def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--dump", action="store_true")
    p.add_argument("--trocken", action="store_true")
    args = p.parse_args()

    html = abrufen()

    if args.dump:
        leser = Tabellenleser()
        leser.feed(html)
        print(f"{len(leser.tabellen)} Tabellen gefunden.\n")
        for nr, tab in enumerate(leser.tabellen):
            print(f"===== Tabelle {nr}: {tab['titel'][:100]}")
            for zeile in tab["zeilen"][:14]:
                print("   ", zeile)
            print()
        if not leser.tabellen:
            i = html.lower().find("genehmigt")
            print("Keine <table> gefunden. Textausschnitt um 'genehmigt':\n")
            print(html[max(0, i - 1500): i + 2500] if i >= 0 else "(Wort nicht gefunden)")
        return 0

    alt = json.loads(ZIEL.read_text(encoding="utf-8")) if ZIEL.exists() else {}
    try:
        jahre = auswerten(html)
        hinweise = pruefen(jahre, alt)
    except Abbruch as fehler:
        print(f"ABBRUCH: {fehler}\nDie veröffentlichte Datei bleibt unverändert.", file=sys.stderr)
        return 1

    alle = dict(alt.get("jahre", {}))
    alle.update(jahre)
    daten = {
        "thema": "Wohnungsbau in Köln",
        "quelle": "Stadt Köln – Bauaufsichtsamt / Amt für Stadtentwicklung und Statistik",
        "quelle_url": URL,
        "stichtag": "jeweils 31.12.",
        "neuestes_jahr": max(alle),
        "abgerufen": alt.get("abgerufen"),
        "jahre": dict(sorted(alle.items())),
    }
    if alt and alt.get("jahre") == daten["jahre"]:
        print(f"Keine neuen Daten (neuestes Jahr {daten['neuestes_jahr']}).")
        return 0

    daten["abgerufen"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for h in hinweise:
        print("Hinweis:", h)
    if args.trocken:
        print(json.dumps(daten, ensure_ascii=False, indent=2))
        return 0
    ZIEL.parent.mkdir(parents=True, exist_ok=True)
    ZIEL.write_text(json.dumps(daten, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Gespeichert: {len(jahre)} Jahre bis {daten['neuestes_jahr']} -> {ZIEL}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
