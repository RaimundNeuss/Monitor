#!/usr/bin/env python3
"""Köln Monitor – Modul Blitzer & Co.

Wertet die Rohdaten der städtischen Geschwindigkeitsüberwachung
(Offene Daten Köln, Amt für öffentliche Ordnung) jahresweise aus und
schreibt docs/data/blitzer.json (ausgezählte Werte aller Jahre) sowie
docs/data/blitzer_messstellen.json (alle Messstellen je Jahr, für spätere Karten).

Aufrufe:
  python sammler/blitzer.py                 # Katalog prüfen, fehlende Jahre nachladen
  python sammler/blitzer.py --import DIR    # Archiv aus lokal geladenen Dateien bauen
  python sammler/blitzer.py --jahr 2025     # ein Jahr neu laden und auswerten

Die Stadt veröffentlicht einmal im Jahr (bisher Ende April) einen neuen
Datensatz „Geschwindigkeitsüberwachung Köln JJJJ“. Adressen und Dateinamen
wechseln, deshalb sucht der Sammler über die Such-Schnittstelle des Portals.
"""
import argparse, csv, io, json, os, re, sys, tempfile, urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone

HIER = os.path.dirname(os.path.abspath(__file__))
WURZEL = os.path.dirname(HIER)
ZIEL = os.path.join(WURZEL, 'docs', 'data', 'blitzer.json')
ZIEL_MS = os.path.join(WURZEL, 'docs', 'data', 'blitzer_messstellen.json')
PORTAL = 'https://www.offenedaten-koeln.de'
SUCHE = PORTAL + '/api/1/search?fulltext=Geschwindigkeits%C3%BCberwachung&page-size=50'

STUFEN = [('bis 10', 1, 10), ('11–15', 11, 15), ('16–20', 16, 20), ('21–25', 21, 25),
          ('26–30', 26, 30), ('31–40', 31, 40), ('41 und mehr', 41, 10**6)]

FAHRZEUG = {}
for c in ('04a', '05a'): FAHRZEUG[c] = 'Pkw'
for c in ('06a', '06b', '06c', '06d', '07a', '10a', '11a', '11b'): FAHRZEUG[c] = 'Lkw'
for c in ('08a', '08b', '09a'): FAHRZEUG[c] = 'Bus'
for c in ('01a', '02a', '03a'): FAHRZEUG[c] = 'Motorrad'
FAHRZEUG_REIHE = ['Pkw', 'Lkw', 'Bus', 'Motorrad']

UMLAND = {'BM', 'BN', 'DN', 'EU', 'GL', 'GM', 'JÜL', 'LEV', 'NE', 'SLE', 'SU'}
KENNZ_REIHE = ['Köln', 'Kölner Umland', 'Sonstige Deutschland', 'Ausland/fehlend']
# Sonderkennzeichen von Bund und Behörden, die nicht in der Kreisliste stehen
SONDER = {'Y', 'BW', 'BP', 'BD', 'THW', 'X', 'NRW'}

TOP_MESSSTELLEN = 10


# ---------------------------------------------------------------- Lesen
def _dekodieren(roh):
    for enc in ('utf-8-sig', 'cp1252'):
        try:
            return roh.decode(enc)
        except UnicodeDecodeError:
            pass
    return roh.decode('latin1')


def lies_vorgaenge(text):
    """Liefert Tupel (jahr, monat, kennz, geschwindigkeit, ueberschreitung,
    fahrzeugart, dienststelle, standort) und die Zahl unlesbarer Zeilen.
    Fängt die bekannten Formatfehler der Jahresdateien ab."""
    r = csv.reader(io.StringIO(text), delimiter=';')
    kopf = [h.strip().lower().lstrip('\ufeff') for h in next(r)]
    kopf = ['kennz' if h.startswith('kennz') else h for h in kopf]
    n = len(kopf)
    ik = kopf.index('kennz')
    out, fehler = [], 0
    for row in r:
        row = [x.strip() for x in row]
        if not row or not any(row):
            continue
        # überzähliges leeres Feld am Zeilenende (ab April 2022)
        while len(row) > n and row[-1] == '':
            row = row[:-1]
        # fehlendes Kennzeichen: alles eine Spalte nach links gerutscht (2024/2025)
        if len(row) == n and row[-1] == '' and re.fullmatch(r'[SK]-\d+', row[n - 2]) is None \
                and re.fullmatch(r'[SK]-\d+', row[n - 3] or '') is not None:
            row = row[:ik] + [''] + row[ik:-1]
        # Kennzeichen und Geschwindigkeit verschmolzen (2023)
        if len(row) == n - 1:
            m = re.match(r'^(.*-)(\d+)$', row[ik])
            if m:
                row = row[:ik] + [m.group(1), m.group(2)] + row[ik + 1:]
        if len(row) != n:
            fehler += 1
            continue
        d = dict(zip(kopf, row))
        if not d['vorfallsdatum'][:1].isdigit():   # wiederholte Kopfzeilen
            fehler += 1
            continue
        try:
            if 'jahr' in d and d['jahr'].isdigit():
                j, mo = int(d['jahr']), int(d['monat'])
            else:
                dt = d['vorfallsdatum'].zfill(6)
                j, mo = 2000 + int(dt[4:]), int(dt[2:4])
            ue = int(d['ueberschreitung'])
        except ValueError:
            fehler += 1
            continue
        out.append((j, mo, d['kennz'].upper(), d['geschwindigkeit'], ue,
                    d['fahrzeugart'], d['dienststelle'].upper(), d['standort'].lstrip('0') or '0'))
    return out, fehler


def _ort_bereinigen(s):
    s = re.sub(r'\s+', ' ', s.strip())
    return re.sub(r'^(\d{1,4}|[A-Z0-9]{2}|[A-Z]\d{2})\s+', '', s).strip()


def lies_standorte(text):
    """Standorttabelle → {kuerzel: {...}}. Erkennt das alte (Kürzel zuerst)
    und das neue Layout (Kürzel; Kennziffer; Pkw; Lkw; …). Tabellen ohne
    Kürzel (2023) liefern ein leeres Ergebnis."""
    m = {}
    for row in csv.reader(io.StringIO(text), delimiter=';'):
        row = [x.strip().lstrip('\ufeff') for x in row]
        if len(row) < 5 or not row[0].isdigit():
            continue
        if len(row) >= 7 and re.fullmatch(r'\d{3}', row[2]) and re.fullmatch(r'\d{3}', row[3]):
            pk, lk, o, s, ri = row[2], row[3], row[4], row[5], row[6]          # neues Layout
        elif len(row) >= 6 and row[2].isdigit():
            pk, lk, o, s, ri = row[1], row[2], row[3], row[4], row[5]          # alt, mit Lkw
        else:
            pk, lk, o, s, ri = row[1], '', row[2], row[3], row[4]              # alt, Rotlicht
        m[row[0].lstrip('0') or '0'] = {
            'ort': _ort_bereinigen(o), 'strasse': re.sub(r'\s+', ' ', s),
            'richtung': re.sub(r'\s+', ' ', ri), 'limit': int(pk) if pk.isdigit() and int(pk) >= 10 else None}
    return m


# ---------------------------------------------------------------- Stadtteile
def _n(s):
    return re.sub(r'[^a-zäöü]', '', s.lower().replace('ß', 'ss'))

# Schreibweisen in den Standorttabellen, die vom amtlichen Stadtteilnamen abweichen
ST_ALIAS = {'hoehenhaus': 'Höhenhaus', 'hollweide': 'Holweide', 'rheinkassel': 'Merkenich',
            'feldkassel': 'Merkenich', 'gremberg': 'Humboldt/Gremberg', 'humboldt': 'Humboldt/Gremberg',
            'bocklemünd': 'Bocklemünd/Mengenich', 'mengenich': 'Bocklemünd/Mengenich',
            'volkhovenweiler': 'Volkhoven/Weiler', 'esch': 'Esch/Auweiler', 'auweiler': 'Esch/Auweiler',
            'roggendorf': 'Roggendorf/Thenhoven', 'thenhoven': 'Roggendorf/Thenhoven',
            'rath': 'Rath/Heumar', 'heumar': 'Rath/Heumar', 'koelnporz': 'Porz', 'porzzündorf': 'Zündorf', 'porzelsdorf': 'Elsdorf'}


# Zuordnungen von Hand für feste Blitzer, bei denen die Stadt keinen Stadtteil nennt.
# Schlüssel: „Stadtteil Tatort“ und Straße aus der Standorttabelle (bereinigt), weil sich
# die Kürzel zwischen den Tabellenständen ändern können.
ST_MANUELL = {
    # A 3, km 0,85, Anschlussstelle Königsforst: liegt in Brück (Redaktion, 18.12.2026)
    ('BAB 3, km 0,85', 'AS Königsforst / AK Köln-Ost'): 'Brück',
}


def stadtteil_tabelle():
    try:
        f = json.load(open(os.path.join(WURZEL, 'docs', 'data', 'stadtteile.json'), encoding='utf-8'))['features']
    except OSError:
        return {}
    t = {_n(x['properties']['name']): x['properties']['name'] for x in f}
    t.update(ST_ALIAS)
    return t


def stadtteil(info, tab):
    """Stadtteil laut Feld „Stadtteil Tatort“ der Standorttabelle. Feste Blitzer, bei denen
    die Stadt dort eine Straße, Brücke oder Autobahn nennt, bleiben ohne Stadtteil."""
    if not info or not tab:
        return None
    for (mo, ms), st in ST_MANUELL.items():
        if _n(info['ort']) == _n(mo) and _n(info['strasse']) == _n(ms):
            return st
    o = re.sub(r'^köln[-\s]*', '', info['ort'], flags=re.I)
    if o.upper().startswith('BAB') or re.match(r'A ?\d+\b', o) and 'km' in o:
        return 'Autobahn'
    st = tab.get(_n(o))
    if st:
        return st
    # Stadtteil als Zusatz am Ende der Straßenangabe, z. B. „in Höhe Haus Nr.17, Stammheim“
    m = re.search(r',\s*(?:Köln-)?([A-ZÄÖÜ][^,]*?)\s*$', info['strasse'])
    return tab.get(_n(m.group(1))) if m else None


def kreuzungen_ergaenzen(tab):
    """Die Kreuzungsanlagen stehen in den Tabellen seit 2023 unter 71xx, in den Falldaten
    aber unter 70xx (7018 ↔ 7118 Riehler Straße usw.). Fehlende 70xx-Kürzel übernehmen
    den Eintrag von 71xx."""
    for k in list(tab):
        if len(k) == 4 and k.startswith('71'):
            tab.setdefault(str(int(k) - 100), tab[k])
    return tab


# ---------------------------------------------------------------- Auswerten
def ist_kreuzungsanlage(dienst, standort, rot_kuerzel):
    """Anlagen an Kreuzungen (Dienststelle K-…; 2017 ohne Dienststelle: Kürzel der k-loc-Tabellen).
    Sie erfassen Rotlicht- und Tempoverstöße."""
    if dienst.startswith('K'):
        return True
    return dienst == '' and standort in rot_kuerzel


def limit_zurueckgerechnet(geschwindigkeit, ueberschreitung):
    """Tempolimit = gemessen − Überschreitung − Toleranz (3 km/h bis 100 km/h, darüber 3 %, aufgerundet)."""
    try:
        g = int(geschwindigkeit)
    except ValueError:
        return None
    tol = 3 if g <= 100 else -(-g * 3 // 100)
    return g - ueberschreitung - tol


def ist_rotlicht(dienst, standort, ueberschreitung, geschwindigkeit, rot_kuerzel):
    """An Kreuzungsanlagen zählt eine Zeile als Tempofall, wenn es eine Überschreitung gibt und
    das zurückgerechnete Limit 50 oder 70 km/h beträgt (wie die Auswertung der Daten-WG,
    datenwgknowledgekitchen.com). Alle übrigen Zeilen dort gelten als Rotlicht. Die Stadt
    dokumentiert das nicht; die Regel folgt dem Verhalten der Daten."""
    if not ist_kreuzungsanlage(dienst, standort, rot_kuerzel):
        return False
    return not (ueberschreitung > 0 and limit_zurueckgerechnet(geschwindigkeit, ueberschreitung) in (50, 70))


def kennzeichen_gruppe(k, deutsch):
    m = re.fullmatch(r'([A-ZÄÖÜ]{1,3})-?', k)   # 2020 ohne Bindestrich
    if not m:
        return 'Ausland/fehlend'
    z = m.group(1)
    if z == 'K':
        return 'Köln'
    if z in UMLAND:
        return 'Kölner Umland'
    if z in deutsch or z in SONDER:
        return 'Sonstige Deutschland'
    return 'Ausland/fehlend'


def messstelle_text(info):
    if not info:
        return None
    ort, st, ri = info['ort'], info['strasse'], info['richtung']
    name = st if st else ort
    if ort and st and ort.lower() not in st.lower():
        name = f'{ort}, {st}'
    ri = re.sub(r'^(in )?(Fahrtr\w*\.?|FR\.)\s*', '', ri, flags=re.I).strip()
    return {'name': name, 'richtung': ri, 'limit': info['limit']}


def strecke(info):
    """Bezeichnung für feste Blitzer ohne Stadtteil, zusammengefasst nach Straße."""
    if not info:
        return 'ohne Standortangabe'
    o = info['ort']
    m = re.match(r'BAB ?(\d+)', o)
    if m:
        return f'Autobahn A {m.group(1)}'
    m = re.match(r'Bundesstra(ß|ss)e ?(\d+) ?a', o)
    if m:
        return f'B {m.group(2)}a'
    return o.strip(' ,') or 'ohne Standortangabe'


def auswerten(vorgaenge, orte, deutsch, rot_kuerzel, st_tab=None):
    st_tab = stadtteil_tabelle() if st_tab is None else st_tab
    jahre = defaultdict(lambda: {'n': 0, 'rot': 0, 'ohne': 0, 'stufen': Counter(), 'fz': Counter(),
                                  'kz': Counter(), 'ms': Counter(), 'monate': Counter()})
    for j, mo, kz, ge, ue, fz, di, so in vorgaenge:
        a = jahre[j]
        if ist_rotlicht(di, so, ue, ge, rot_kuerzel):
            a['rot'] += 1
            continue
        if ue < 1:
            a['ohne'] += 1
            continue
        a['n'] += 1
        a['monate'][mo] += 1
        for name, lo, hi in STUFEN:
            if lo <= ue <= hi:
                a['stufen'][name] += 1
                break
        a['fz'][FAHRZEUG.get(fz, 'Sonstige')] += 1
        a['kz'][kennzeichen_gruppe(kz, deutsch)] += 1
        a['ms'][so] += 1
    erg, alle_ms = {}, {}
    for j, a in sorted(jahre.items()):
        o = orte.get(j, {})
        top = a['ms'].most_common(TOP_MESSSTELLEN)
        ms = []
        for so, n in top:
            t = messstelle_text(o.get(so)) or {'name': f'Messstelle {so} (nicht in der Standorttabelle)', 'richtung': '', 'limit': None}
            ms.append({'kuerzel': so, **t, 'n': n})
        ms.append({'kuerzel': None, 'name': 'Sonstige', 'richtung': f'{len(a["ms"]) - len(top)} weitere Messstellen',
                   'limit': None, 'n': a['n'] - sum(n for _, n in top)})
        ohne_tab = sum(n for so, n in a['ms'].items() if so not in o)
        erg[str(j)] = {
            'tempoverstoesse': a['n'],
            'rotlicht_ausgeschlossen': a['rot'],
            'ohne_ueberschreitung_ausgeschlossen': a['ohne'],
            'stufen': [{'name': s, 'n': a['stufen'][s]} for s, _, _ in STUFEN],
            'messstellen': ms,
            'messstellen_anzahl': len(a['ms']),
            'messstellen_ohne_standorttabelle': ohne_tab,
            'fahrzeuge': [{'name': f, 'n': a['fz'][f]} for f in FAHRZEUG_REIHE],
            'fahrzeuge_sonstige': a['fz']['Sonstige'],
            'kennzeichen': [{'name': k, 'n': a['kz'][k]} for k in KENNZ_REIHE],
            'monate': [a['monate'][m] for m in range(1, 13)],
        }
        alle_ms[str(j)] = [{'kuerzel': so, **(messstelle_text(o.get(so)) or {}),
                            'stadtteil': stadtteil(o.get(so), st_tab), 'n': n}
                           for so, n in a['ms'].most_common()]
        st, st_ms, ohne = Counter(), Counter(), Counter()
        for so, n in a['ms'].items():
            t = stadtteil(o.get(so), st_tab)
            if t and t != 'Autobahn':
                st[t] += n
                st_ms[t] += 1
            else:
                ohne[strecke(o.get(so))] += n
        erg[str(j)]['stadtteile'] = {t: [n, st_ms[t]] for t, n in st.most_common()}
        erg[str(j)]['ohne_stadtteil'] = [{'name': k, 'n': n} for k, n in ohne.most_common()]
    return erg, alle_ms


def pruefen(erg, alt):
    """Plausibilität: Fallzahl gegen Vorjahr, Summen."""
    for j, v in erg.items():
        for teil in ('stufen', 'fahrzeuge', 'kennzeichen', 'messstellen'):
            s = sum(x['n'] for x in v[teil]) + (v['fahrzeuge_sonstige'] if teil == 'fahrzeuge' else 0)
            if s != v['tempoverstoesse']:
                raise SystemExit(f'{j}: Summe {teil} {s} ≠ {v["tempoverstoesse"]}')
        if 'stadtteile' in v:
            s = sum(x[0] for x in v['stadtteile'].values()) + sum(x['n'] for x in v['ohne_stadtteil'])
            if s != v['tempoverstoesse']:
                raise SystemExit(f'{j}: Summe Stadtteile {s} ≠ {v["tempoverstoesse"]}')
        vj = alt.get(str(int(j) - 1)) or erg.get(str(int(j) - 1))
        if vj:
            q = v['tempoverstoesse'] / vj['tempoverstoesse']
            if not 0.5 <= q <= 2:
                raise SystemExit(f'{j}: {v["tempoverstoesse"]} Fälle, Vorjahr {vj["tempoverstoesse"]} – unplausibel')
        if v['messstellen_ohne_standorttabelle'] > 0.2 * v['tempoverstoesse']:
            print(f'Warnung {j}: {v["messstellen_ohne_standorttabelle"]} Fälle ohne Standorttabelle', file=sys.stderr)


# ---------------------------------------------------------------- Laden
def holen(url):
    import time
    req = urllib.request.Request(url, headers={'User-Agent': 'Koeln-Monitor/1.0'})
    for versuch in range(4):
        try:
            with urllib.request.urlopen(req, timeout=600) as f:
                return f.read()
        except OSError as e:
            if versuch == 3:
                raise
            print(f'Abruf fehlgeschlagen ({e}), neuer Versuch …', file=sys.stderr)
            time.sleep(10 * (versuch + 1))


def katalog():
    """{jahr: [(titel, url), …]} für alle Einzeljahres-Datensätze."""
    d = json.loads(holen(SUCHE))
    r = d['results']
    r = r.values() if isinstance(r, dict) else r
    aus = {}
    for x in r:
        m = re.fullmatch(r'Geschwindigkeitsüberwachung Köln (?:ab )?(\d{4})', x.get('title', '').strip())
        if m:
            aus[int(m.group(1))] = [(y.get('title', ''), y.get('downloadURL', '')) for y in x.get('distribution', [])]
    return aus


def datensatz_laden(dist):
    vorg, orte_tab = None, {}
    for titel, url in dist:
        if not url.lower().endswith('.csv'):
            continue
        name = url.rsplit('/', 1)[-1].lower()
        if 'gesamt' in name or 'geschwindigkeit' in titel.lower():
            vorg = _dekodieren(holen(url))
        elif 'loc' in name or 'standort' in titel.lower():
            orte_tab.update(lies_standorte(_dekodieren(holen(url))))
    if vorg is None:
        raise SystemExit('Keine Vorgangsdatei im Datensatz gefunden')
    return vorg, orte_tab


def deutsche_kuerzel():
    return set(json.load(open(os.path.join(HIER, 'kennzeichen_de.json'), encoding='utf-8')))


def schreiben(erg, alle_ms, alt, alt_ms):
    alt.update(erg)
    alt_ms.update(alle_ms)
    jetzt = datetime.now(timezone.utc).isoformat(timespec='seconds')
    out = {'stand': jetzt,
           'quelle': 'Stadt Köln, Amt für öffentliche Ordnung – Offene Daten Köln (Datenlizenz Deutschland – Zero 2.0)',
           'hinweis': 'Nur Fälle der städtischen Verkehrsüberwachung, ohne Polizei. Rotlichtverstöße ausgeschlossen; an Kreuzungsanlagen zählen Zeilen mit Überschreitung und Limit 50/70 als Tempofall.',
           'jahre': dict(sorted(alt.items()))}
    os.makedirs(os.path.dirname(ZIEL), exist_ok=True)
    json.dump(out, open(ZIEL, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    json.dump({'stand': jetzt, 'jahre': dict(sorted(alt_ms.items()))}, open(ZIEL_MS, 'w', encoding='utf-8'),
              ensure_ascii=False, separators=(',', ':'))


def bestehend():
    try:
        a = json.load(open(ZIEL, encoding='utf-8'))['jahre']
    except (OSError, ValueError, KeyError):
        a = {}
    try:
        b = json.load(open(ZIEL_MS, encoding='utf-8'))['jahre']
    except (OSError, ValueError, KeyError):
        b = {}
    return a, b


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--import', dest='imp', help='Verzeichnis mit lokal geladenen Dateien (siehe IMPORT)')
    ap.add_argument('--jahr', type=int, help='dieses Jahr neu laden')
    args = ap.parse_args()
    deutsch = deutsche_kuerzel()
    alt, alt_ms = bestehend()

    if args.imp:
        erg, ms = import_lokal(args.imp, deutsch)
        pruefen(erg, {})
        schreiben(erg, ms, {}, {})
        print('Archiv gebaut:', ', '.join(f'{j}: {v["tempoverstoesse"]}' for j, v in erg.items()))
        return

    kat = katalog()
    if not kat:
        raise SystemExit('Katalog lieferte keine Datensätze')
    fehlend = [args.jahr] if args.jahr else [j for j in sorted(kat) if str(j) not in alt]
    if not fehlend:
        print('Nichts Neues. Neuestes Jahr im Katalog:', max(kat))
        return
    for j in fehlend:
        vorg, orte_tab = datensatz_laden(kat[j])
        rows, fehler = lies_vorgaenge(vorg)
        rows = [r for r in rows if r[0] == j]
        if not orte_tab and str(j - 1) in alt:
            print(f'Warnung {j}: Standorttabellen ohne Kürzel', file=sys.stderr)
        kreuzungen_ergaenzen(orte_tab)
        # Kürzel, die in der neuen Tabelle fehlen: Eintrag aus früheren Jahren übernehmen
        for vj in sorted(alt_ms):
            for x in alt_ms[vj]:
                if x.get('name') and x['kuerzel'] not in orte_tab:
                    orte_tab[x['kuerzel']] = {'ort': '', 'strasse': x['name'], 'richtung': x.get('richtung', ''),
                                              'limit': x.get('limit')}
        rot = {k for k in orte_tab if k.startswith('70') or (k.startswith('8') and len(k) == 2)}
        erg, ms = auswerten(rows, {j: orte_tab}, deutsch, rot)
        pruefen(erg, alt)
        schreiben(erg, ms, alt, alt_ms)
        print(f'{j}: {erg[str(j)]["tempoverstoesse"]} Tempoverstöße, {fehler} unlesbare Zeilen')


# ---------------------------------------------------------------- Erstimport
IMPORT = {
    # Vorgangsdateien
    'vorgaenge': ['g2017_22.csv', 'g2023.csv', 'g2024.csv', 'g2025.csv'],
    # Standorttabellen je Zeitraum. Die Tabellen von 2023 haben keine Kürzel,
    # für 2023 gelten deshalb die von 2024.
    'orte': {
        range(2017, 2023): ['old_k-loc-03_0.csv', 'old_k-loc-04_0.csv', 'old_s-loc-04_0.csv',
                            'old_s-loc-11_0.csv', 'old_s-loc-02_2.csv', 'old_s-loc-01_3.csv'],
        range(2023, 2025): ['s04_24.csv', 's11_24.csv', 's02_24.csv', 's01_24.csv'],
        range(2025, 2026): ['s04.csv', 's11.csv', 's02.csv', 's01.csv'],
    },
}


def import_lokal(verz, deutsch):
    rows = []
    for f in IMPORT['vorgaenge']:
        r, fehler = lies_vorgaenge(_dekodieren(open(os.path.join(verz, f), 'rb').read()))
        print(f'{f}: {len(r)} Zeilen, {fehler} unlesbar')
        rows += r
    orte, rot, frueher = {}, set(), {}
    for jahre, dateien in IMPORT['orte'].items():
        tab = dict(frueher)      # Kürzel, die in neueren Tabellen fehlen, behalten ihren alten Eintrag
        for f in dateien:
            t = lies_standorte(_dekodieren(open(os.path.join(verz, f), 'rb').read()))
            tab.update(t)
            if 'k-loc' in f:
                rot |= set(t)
        kreuzungen_ergaenzen(tab)
        frueher = tab
        for j in jahre:
            orte[j] = tab
    return auswerten(rows, orte, deutsch, rot)


if __name__ == '__main__':
    main()
