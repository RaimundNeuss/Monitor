#!/usr/bin/env python3
"""
Köln-Monitor · Datensammler Arbeitsmarkt

Ruft die "Eckwerte Arbeitslosigkeit" der Statistik der Bundesagentur für Arbeit
für Köln, NRW, Deutschland, 13 weitere Großstädte, die Nachbarkreise (auch
Ahrweiler und Neuwied in Rheinland-Pfalz), alle kreisfreien Städte in NRW und alle Länder ab, prüft die Werte und schreibt sie in
docs/data/arbeitsmarkt.json. Bereits gespeicherte Monate bleiben erhalten,
so wächst das Archiv mit jedem Lauf.

Aufruf:
    python sammler/arbeitsmarkt.py            # abrufen, prüfen, speichern
    python sammler/arbeitsmarkt.py --dump     # nur Rohtabellen anzeigen (zum Prüfen)
    python sammler/arbeitsmarkt.py --regionen # prüfen, welche Regionsnamen die BA kennt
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

KR, BL, D = "EckwerteTabelleALOKr", "EckwerteTabelleALOBL", "EckwerteTabelleALOD"

# Schlüssel im JSON, Anzeigename, Tabelle der BA, Filtername, mögliche amtliche Namen, Pflicht
# Die BA erwartet den amtlichen Regionsnamen. Wo die genaue Schreibweise nicht
# sicher ist, stehen mehrere Varianten; die erste, die Daten liefert, wird genommen.
# Berlin und Hamburg sind zugleich Länder und werden über die Ländertabelle abgerufen.
REGIONEN = [
    ("koeln", "Köln", KR, "Kreis", ["Köln, Stadt"], True),
    ("nrw", "NRW", BL, "Bundesland", ["Nordrhein-Westfalen"], True),
    ("deutschland", "Deutschland", D, None, [None], True),
    # Großstädte
    ("berlin", "Berlin", BL, "Bundesland", ["Berlin"], False),
    ("duesseldorf", "Düsseldorf", KR, "Kreis", ["Düsseldorf, Stadt", "Düsseldorf, Landeshauptstadt"], False),
    ("frankfurt", "Frankfurt am Main", KR, "Kreis", ["Frankfurt am Main, Stadt", "Frankfurt am Main, kreisfreie Stadt", "Frankfurt am Main"], False),
    ("hamburg", "Hamburg", BL, "Bundesland", ["Hamburg"], False),
    ("leipzig", "Leipzig", KR, "Kreis", ["Leipzig, Stadt", "Leipzig, kreisfreie Stadt"], False),
    ("muenchen", "München", KR, "Kreis", ["München, Landeshauptstadt", "München, Stadt", "München, kreisfreie Stadt"], False),
    ("stuttgart", "Stuttgart", KR, "Kreis", ["Stuttgart, Landeshauptstadt", "Stuttgart, Stadt", "Stuttgart, kreisfreie Stadt"], False),
    ("bremen", "Bremen", KR, "Kreis", ["Bremen, Stadt"], False),  # Stadt ohne Bremerhaven; das Land steht unter land_hb
    ("hannover", "Region Hannover", KR, "Kreis", ["Region Hannover"], False),  # die Stadt allein weist die BA nicht aus
    ("nuernberg", "Nürnberg", KR, "Kreis", ["Nürnberg, Stadt"], False),
    # Nachbarn
    ("bonn", "Bonn", KR, "Kreis", ["Bonn, Stadt", "Bonn, Bundesstadt"], False),
    ("leverkusen", "Leverkusen", KR, "Kreis", ["Leverkusen, Stadt"], False),
    ("euskirchen", "Kreis Euskirchen", KR, "Kreis", ["Euskirchen", "Euskirchen, Kreis", "Kreis Euskirchen"], False),
    ("aachen", "Städteregion Aachen", KR, "Kreis", ["Städteregion Aachen", "Aachen, Städteregion", "Aachen"], False),
    ("dueren", "Kreis Düren", KR, "Kreis", ["Düren", "Düren, Kreis", "Kreis Düren"], False),
    ("oberberg", "Oberbergischer Kreis", KR, "Kreis", ["Oberbergischer Kreis"], False),
    ("rhein_erft", "Rhein-Erft-Kreis", KR, "Kreis", ["Rhein-Erft-Kreis"], False),
    ("rhein_kreis_neuss", "Rhein-Kreis Neuss", KR, "Kreis", ["Rhein-Kreis Neuss"], False),
    ("rhein_sieg", "Rhein-Sieg-Kreis", KR, "Kreis", ["Rhein-Sieg-Kreis"], False),
    ("rhein_berg", "Rheinisch-Bergischer Kreis", KR, "Kreis", ["Rheinisch-Bergischer Kreis"], False),
    ("ahrweiler", "Kreis Ahrweiler", KR, "Kreis", ["Ahrweiler", "Ahrweiler, Landkreis", "Landkreis Ahrweiler"], False),
    ("neuwied", "Kreis Neuwied", KR, "Kreis", ["Neuwied", "Neuwied, Landkreis", "Landkreis Neuwied"], False),
    # Kreisfreie Städte in NRW (Bonn, Düsseldorf, Köln, Leverkusen stehen schon oben)
    ("bielefeld", "Bielefeld", KR, "Kreis", ["Bielefeld, Stadt"], False),
    ("bochum", "Bochum", KR, "Kreis", ["Bochum, Stadt"], False),
    ("bottrop", "Bottrop", KR, "Kreis", ["Bottrop, Stadt"], False),
    ("dortmund", "Dortmund", KR, "Kreis", ["Dortmund, Stadt"], False),
    ("duisburg", "Duisburg", KR, "Kreis", ["Duisburg, Stadt"], False),
    ("essen", "Essen", KR, "Kreis", ["Essen, Stadt"], False),
    ("gelsenkirchen", "Gelsenkirchen", KR, "Kreis", ["Gelsenkirchen, Stadt"], False),
    ("hagen", "Hagen", KR, "Kreis", ["Hagen, Stadt der FernUniversität", "Hagen, Stadt"], False),
    ("hamm", "Hamm", KR, "Kreis", ["Hamm, Stadt"], False),
    ("herne", "Herne", KR, "Kreis", ["Herne, Stadt"], False),
    ("krefeld", "Krefeld", KR, "Kreis", ["Krefeld, Stadt"], False),
    ("moenchengladbach", "Mönchengladbach", KR, "Kreis", ["Mönchengladbach, Stadt"], False),
    ("muelheim", "Mülheim an der Ruhr", KR, "Kreis", ["Mülheim an der Ruhr, Stadt"], False),
    ("muenster", "Münster", KR, "Kreis", ["Münster, Stadt"], False),
    ("oberhausen", "Oberhausen", KR, "Kreis", ["Oberhausen, Stadt"], False),
    ("remscheid", "Remscheid", KR, "Kreis", ["Remscheid, Stadt"], False),
    ("solingen", "Solingen", KR, "Kreis", ["Solingen, Klingenstadt", "Solingen, Stadt"], False),
    ("wuppertal", "Wuppertal", KR, "Kreis", ["Wuppertal, Stadt"], False),
    # Bundesländer (Berlin, Hamburg und NRW stehen schon oben)
    ("land_bw", "Baden-Württemberg", BL, "Bundesland", ["Baden-Württemberg"], False),
    ("land_by", "Bayern", BL, "Bundesland", ["Bayern"], False),
    ("land_bb", "Brandenburg", BL, "Bundesland", ["Brandenburg"], False),
    ("land_hb", "Bremen", BL, "Bundesland", ["Bremen"], False),
    ("land_he", "Hessen", BL, "Bundesland", ["Hessen"], False),
    ("land_mv", "Mecklenburg-Vorpommern", BL, "Bundesland", ["Mecklenburg-Vorpommern"], False),
    ("land_ni", "Niedersachsen", BL, "Bundesland", ["Niedersachsen"], False),
    ("land_rp", "Rheinland-Pfalz", BL, "Bundesland", ["Rheinland-Pfalz"], False),
    ("land_sl", "Saarland", BL, "Bundesland", ["Saarland"], False),
    ("land_sn", "Sachsen", BL, "Bundesland", ["Sachsen"], False),
    ("land_st", "Sachsen-Anhalt", BL, "Bundesland", ["Sachsen-Anhalt"], False),
    ("land_sh", "Schleswig-Holstein", BL, "Bundesland", ["Schleswig-Holstein"], False),
    ("land_th", "Thüringen", BL, "Bundesland", ["Thüringen"], False),
]

ZIEL = Path(__file__).resolve().parent.parent / "docs" / "data" / "arbeitsmarkt.json"

# Plausibilitätsgrenzen: was außerhalb liegt, wird nicht veröffentlicht
GRENZEN = {
    "quote": (0.5, 30.0),
    "arbeitslose": {"nrw": (300_000, 2_000_000), "deutschland": (1_000_000, 8_000_000),
                    "berlin": (50_000, 600_000), "hamburg": (30_000, 300_000)},
    "arbeitslose_sonst": (1_000, 300_000),  # Kreise und kreisfreie Städte
    "arbeitslose_land": (10_000, 1_500_000),  # Flächenländer und Bremen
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

def region_aus_text(text: str) -> str:
    """Den Eintrag 'Kreis:; …' bzw. 'Bundesland:; …' oder 'Region:; …' aus dem Kopf der CSV lesen."""
    for zeile in zeilen(text)[:10]:
        if zeile and zeile[0].lower().rstrip(":").strip() in ("region", "kreis", "bundesland", "land"):
            return " ".join(z for z in zeile[1:] if z).strip()
    return ""


def pruefe_region(schluessel: str, monate: dict) -> None:
    """Werte einer Region auf Plausibilität prüfen; Abbruch bei Auffälligkeiten."""
    for monat, w in monate.items():
        q, a = w.get("quote"), w.get("arbeitslose")
        if q is not None and not (GRENZEN["quote"][0] <= q <= GRENZEN["quote"][1]):
            raise Abbruch(f"{schluessel} {monat}: Quote {q} unplausibel.")
        lo, hi = GRENZEN["arbeitslose"].get(schluessel, GRENZEN["arbeitslose_land" if schluessel.startswith("land_") else "arbeitslose_sonst"])
        if schluessel == "koeln":
            lo, hi = 10_000, 200_000
        if a is not None and not (lo <= a <= hi):
            raise Abbruch(f"{schluessel} {monat}: Arbeitslose {a} unplausibel.")
    reihe = sorted(monate)
    for m1, m2 in zip(reihe, reihe[1:]):
        q1, q2 = monate[m1].get("quote"), monate[m2].get("quote")
        if q1 is not None and q2 is not None and abs(q2 - q1) > MAX_SPRUNG_QUOTE:
            raise Abbruch(f"{schluessel}: Sprung {m1}->{m2} von {q1} auf {q2} – bitte prüfen.")


def revisionen(neu: dict, alt: dict) -> list[str]:
    hinweise = []
    for k, monate in neu.items():
        for monat, w in monate.items():
            vorher = alt.get("regionen", {}).get(k, {}).get("monate", {}).get(monat)
            if vorher and vorher.get("quote") is not None and w.get("quote") is not None and vorher["quote"] != w["quote"]:
                hinweise.append(f"{k} {monat}: Quote korrigiert {vorher['quote']} -> {w['quote']} (Revision der BA)")
    return hinweise


def region_holen(schluessel, tabelle, filtername, namen) -> tuple[dict, str]:
    """Varianten des amtlichen Namens durchprobieren. Liefert (Monate, benutzter Name)."""
    fehler = []
    for name in namen:
        filter_ = {filtername: name} if filtername else {}
        try:
            text = abrufen(tabelle, filter_, versuche=2)
        except Abbruch as e:
            fehler.append(f"{name!r}: {e}")
            continue
        region = region_aus_text(text)
        kern = (name or "Deutschland").split(",")[0].strip()
        for vorsatz in ("Landkreis ", "Kreis ", "Städteregion "):
            if kern.startswith(vorsatz):
                kern = kern[len(vorsatz):]
        kern = kern.lower()
        if region and kern not in region.lower():
            fehler.append(f"{name!r}: Antwort gehört zu {region!r}")
            continue
        monate = auswerten(schluessel, text)
        pruefe_region(schluessel, monate)
        return monate, name or "Deutschland"
    raise Abbruch(f"{schluessel}: kein Name passt ({'; '.join(fehler)})")


# ---------------------------------------------------------------- Ablauf

def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--dump", action="store_true", help="Rohtabellen ausgeben und beenden")
    p.add_argument("--regionen", action="store_true", help="nur prüfen, welche Regionsnamen funktionieren")
    p.add_argument("--trocken", action="store_true", help="nichts speichern")
    args = p.parse_args()

    if args.dump:
        for schluessel, name, tabelle, filtername, namen, _ in REGIONEN[:3]:
            filter_ = {filtername: namen[0]} if filtername else {}
            print(f"\n===== {name} ({tabelle} {filter_}) =====")
            for nr, zeile in enumerate(zeilen(abrufen(tabelle, filter_))[:40]):
                print(f"{nr:>3}: {zeile}")
        return 0

    alt = json.loads(ZIEL.read_text(encoding="utf-8")) if ZIEL.exists() else {}

    neu: dict[str, dict] = {}
    namen_ok: dict[str, str] = {}
    fehlend: list[str] = []
    for schluessel, name, tabelle, filtername, namen, pflicht in REGIONEN:
        try:
            neu[schluessel], namen_ok[schluessel] = region_holen(schluessel, tabelle, filtername, namen)
            if args.regionen:
                bm = max(neu[schluessel])
                print(f"OK      {name:<28} BA-Name {namen_ok[schluessel]!r:<36} {bm}: {neu[schluessel][bm]['quote']} %")
        except Abbruch as fehler:
            if args.regionen:
                print(f"FEHLER  {name:<28} {fehler}")
            elif pflicht:
                print(f"ABBRUCH: {fehler}\nDie veröffentlichte Datei bleibt unverändert.", file=sys.stderr)
                return 1
            else:
                print(f"Warnung: {fehler} – Region bleibt auf altem Stand.", file=sys.stderr)
                fehlend.append(schluessel)
        time.sleep(1)  # die Schnittstelle schonen
    if args.regionen:
        return 0

    berichtsmonat = max(neu["koeln"])
    for k in ("nrw", "deutschland"):
        if max(neu[k]) != berichtsmonat:
            print(f"ABBRUCH: {k} hat Berichtsmonat {max(neu[k])}, Köln {berichtsmonat}.", file=sys.stderr)
            return 1
    for k in list(neu):
        if max(neu[k]) != berichtsmonat:
            print(f"Warnung: {k} hat Berichtsmonat {max(neu[k])} statt {berichtsmonat} – wird nicht übernommen.", file=sys.stderr)
            del neu[k]
            fehlend.append(k)
    hinweise = revisionen(neu, alt)

    regionen = {}
    for schluessel, name, _, _, _, _ in REGIONEN:
        monate = dict(alt.get("regionen", {}).get(schluessel, {}).get("monate", {}))
        monate.update(neu.get(schluessel, {}))  # neue Werte (auch Revisionen) überschreiben alte
        if monate:
            regionen[schluessel] = {"name": name, "monate": dict(sorted(monate.items()))}

    daten = {
        "thema": "Arbeitsmarkt",
        "kennzahl": "Arbeitslosenquote bezogen auf alle zivilen Erwerbspersonen",
        "quelle": "Statistik der Bundesagentur für Arbeit",
        "quelle_url": "https://statistik.arbeitsagentur.de/",
        "berichtsmonat": berichtsmonat,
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
    print(f"Gespeichert: Berichtsmonat {berichtsmonat}, {len(neu)} von {len(REGIONEN)} Regionen aktualisiert -> {ZIEL}")
    if fehlend:
        print("Nicht aktualisiert:", ", ".join(fehlend))
    return 0


if __name__ == "__main__":
    sys.exit(main())
