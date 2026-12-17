# Köln-Monitor · Prototyp Arbeitsmarkt

Ein Datensammler holt die Arbeitsmarktzahlen der Bundesagentur für Arbeit für
Köln, NRW und Deutschland. Er prüft sie und legt sie als JSON-Datei ab. Ein
kleines Widget liest diese Datei und lässt sich per iFrame in We.Publish einbetten.

```
sammler/arbeitsmarkt.py            Datensammler (Python, nur Standardbibliothek)
.github/workflows/arbeitsmarkt.yml Zeitsteuerung: werktags 10:17 und 13:17 Uhr
docs/arbeitsmarkt.html             das Widget
docs/data/arbeitsmarkt.json        die Daten mit Archiv aller bisher abgerufenen Monate
docs/einbetten.js                  passt die iFrame-Höhe auf der We.Publish-Seite an
```

## Einrichten (etwa 20 Minuten)

1. **Repository anlegen:** Auf GitHub ein neues Repository anlegen, z. B. `koeln-monitor`, und diesen Ordner hochladen.
2. **GitHub Pages einschalten:** Settings › Pages › Source: *Deploy from a branch*, Branch `main`, Ordner `/docs`. Das Widget liegt danach unter
   `https://<konto>.github.io/koeln-monitor/arbeitsmarkt.html`.
3. **Eigene Subdomain (empfohlen):** Unter Settings › Pages › Custom domain z. B. `monitor.euer-medium.de` eintragen. Beim DNS-Anbieter einen CNAME-Eintrag auf `<konto>.github.io` setzen.
4. **Ersten Lauf starten:** Reiter *Actions* › „Arbeitsmarktdaten aktualisieren“ › *Run workflow*. Der Lauf ersetzt die Startdatei durch die Daten der Schnittstelle.

**Wichtig beim ersten Lauf:** Die Schnittstelle der BA gibt es erst seit Dezember 2025. Ihr genaues CSV-Format war beim Bau des Prototyps nicht abrufbar. Der Sammler sucht die Zeilen *Arbeitslose insgesamt* und *Arbeitslosenquote (alle zivilen Erwerbspersonen)* daher selbst und bricht ab, wenn er sie nicht eindeutig findet. Schlägt der erste Lauf fehl, auf einem Rechner `python sammler/arbeitsmarkt.py --dump` ausführen. Mit dieser Ausgabe lässt sich der Abschnitt „Auswertung“ im Skript in wenigen Minuten anpassen.

## Einbetten in We.Publish

In einen Embed- oder HTML-Block einfügen:

```html
<iframe
  src="https://monitor.euer-medium.de/arbeitsmarkt.html"
  data-koeln-monitor
  title="Köln-Monitor: Arbeitslosigkeit in Köln, NRW und Deutschland"
  style="width:100%;height:620px;border:0"
  loading="lazy"></iframe>
<script src="https://monitor.euer-medium.de/einbetten.js" defer></script>
```

- Die `height` ist nur der Startwert. Läuft das Skript, passt sich der iFrame der Höhe des Widgets an.
- Lässt der Block kein `<script>` zu, die Höhe fest auf etwa 620 px (Desktop) setzen. Sobald der Verlauf sichtbar ist, braucht das Widget etwa 900 px.
- GitHub Pages erlaubt das Einbetten in fremde Seiten. Bei einem anderen Server darf er weder `X-Frame-Options: DENY` senden noch ein `frame-ancestors` ohne eure Domain.

## Was das Widget zeigt

- **Titel als Befund**, automatisch erzeugt, z. B. „Köln: 8,9 % Arbeitslosigkeit – 1,2 Punkte über NRW“.
- **Balken** für Köln, NRW und Deutschland mit der Zahl der Arbeitslosen und der Veränderung zum Vorjahresmonat.
- **Tabelle** mit den letzten drei Monaten und dem Vorjahresmonat.
- **Verlaufsdiagramm**, sobald das Archiv sechs Monate ohne Lücke enthält. Die Schnittstelle liefert pro Abruf nur drei Monate, deshalb wächst der Verlauf mit jedem Monat. Ältere Monate lassen sich nachtragen, z. B. über die Zeitreihen-Schnittstelle der BA (`EckwerteZeitreiheALO…`) oder von Hand in der JSON-Datei.

Parameter: `?daten=<url>` für eine andere Datendatei, `?id=<name>` für mehrere Widgets auf einer Seite.

## Sicherungen

- Der Sammler veröffentlicht nichts, wenn eine Region fehlt, die Regionen verschiedene Berichtsmonate haben, ein Wert unplausibel ist oder die Quote um mehr als 1,5 Punkte springt. Die alte Datei bleibt dann online, und GitHub meldet den fehlgeschlagenen Lauf per E-Mail.
- Rückwirkende Korrekturen der BA werden übernommen und im Protokoll des Laufs vermerkt.
- Das Widget setzt keine Cookies, nutzt keine externen Schriften oder Tracker und lädt nur die eigene JSON-Datei.

---

# Modul Wohnungsbau

Genehmigte und fertiggestellte Wohnungen in Köln je Jahr sowie der Bauüberhang zum Jahresende. Quelle sind die städtischen Zahlen (Stadt Köln, Bauaufsichtsamt / Amt für Stadtentwicklung und Statistik). Sie stammen aus der Tabelle „Wohnungsbautätigkeit in Köln“ auf
https://www.stadt-koeln.de/politik-und-verwaltung/statistik/wohnverhaeltnisse-bautaetigkeit-koeln

```
sammler/wohnungsbau.py              liest die Tabelle der Stadt, prüft und archiviert
.github/workflows/wohnungsbau.yml   jeden Montag 8:23 Uhr
docs/wohnungsbau.html               das Widget
docs/data/wohnungsbau.json          alle Jahre (auch solche, die aus dem 10-Jahres-Fenster der Seite fallen)
```

- Die Stadt aktualisiert die Tabelle etwa einmal im Jahr, meist im Frühjahr. Der wöchentliche Lauf findet die neuen Zahlen ohne Zutun.
- Nachträgliche Korrekturen der Stadt werden übernommen und im Protokoll des Laufs vermerkt.
- Bei unplausiblen Werten, Lücken in den Jahren oder einer veränderten Seite bricht der Sammler ab, und die alte Datei bleibt online. Zum Prüfen: `python sammler/wohnungsbau.py --dump`.
- Monatswerte gibt es nicht: Die Stadt veröffentlicht jährlich, und die Landesdatenbank NRW führt die Baugenehmigungen nur als Jahrestabellen (31111-01i ff.). Monatszahlen für Köln stehen nur in den PDF-Berichten von IT.NRW.

Einbetten in We.Publish:

```html
<iframe src="https://raimundneuss.github.io/Monitor/wohnungsbau.html"
  data-koeln-monitor title="Köln-Monitor: Wohnungsbau in Köln"
  style="width:100%;height:900px;border:0" loading="lazy"></iframe>
```

---

## Startdaten Arbeitsmarkt

`docs/data/arbeitsmarkt.json` enthält Werte, die von Hand aus BA-Veröffentlichungen übertragen wurden: Arbeitsmarktreport Köln, Stadt (November 2026) und Pressemitteilungen für NRW und Deutschland. Die Bundeswerte sind auf Tausend gerundet. Die NRW-Bestände sind aus den gemeldeten Veränderungen errechnet. Das Widget kennzeichnet diese Daten, bis der erste automatische Lauf sie ersetzt.

---

# Modul Rheinpegel

Wasserstand und Abfluss des Pegels Köln (Rhein-km 688). Quelle ist PEGELONLINE, die Plattform der Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV). Es handelt sich um ungeprüfte Rohdaten im 15-Minuten-Takt unter der Datenlizenz Deutschland – Zero – Version 2.0.

```
sammler/pegel.py                  holt die letzten 31 Tage von der REST-Schnittstelle, bildet Tageswerte, prüft
.github/workflows/pegel.yml       stündlich zur Minute 7
docs/pegel.html                   große Grafik: Wasserstand und Abfluss
docs/t_pegel.html                 Teaser-Kachel für die Leitseite
docs/data/pegel.json              Stand, 15-Minuten-Werte der letzten 8 Tage, Tageswerte von Vorjahr und laufendem Jahr
docs/data/pegel_archiv.json       Tageswerte vom 01.01.2000 bis zum Ende des Vorjahres (nur für „Seit 2000“)
```

- **Archiv:** Die Schnittstelle liefert nur 31 Tage. Das Archiv seit 2000 wurde einmalig aus dem Rohdaten-Download von PEGELONLINE aufgebaut: `python sammler/pegel.py --import W.json Q.json`. Danach pflegt der stündliche Lauf es selbst. Zum Jahreswechsel wandert das abgelaufene Jahr ins Archiv.
- **Tageswerte:** je Kalendertag Mittel, Tiefst- und Höchstwert der 15-Minuten-Werte. Ein Tag braucht mindestens 12 Stunden Messwerte, sonst bleibt er leer. Das betrifft z. B. einige Tage im Abfluss zwischen August und Oktober 2026.
- **Neuester Wert:** Widget und Teaser fragen zusätzlich direkt bei PEGELONLINE nach dem jüngsten Messwert. Klappt das nicht, gilt der Stand der Datei, höchstens etwa eine Stunde alt.
- **Sicherungen:** Werte außerhalb plausibler Grenzen und einzelne Ausreißer werden verworfen und im Protokoll des Laufs vermerkt. Kommen keine aktuellen Wasserstände (weniger als 24 Stunden oder älter als 12 Stunden), bricht der Lauf ab, und die alten Dateien bleiben online. Fehlt nur der Abfluss, wird der Wasserstand trotzdem aktualisiert.
- **Schwellen** (in `sammler/pegel.py`, Liste `SCHWELLEN`): 297 cm langjähriges Mittel, 450 cm Hochwasser, 830 cm Schifffahrt eingestellt, 1070 cm Katastrophenalarm, 1130 cm Altstadt überflutet. Die Grafik zeigt nur die Linien, die im sichtbaren Bereich liegen. Ab 450 cm werden die aktuellen Kurven orange, der Titel bekommt einen Hinweis „Hochwasser“, und der Teaser stellt auf Orange um.

Widget-Parameter: `?ansicht=jahr|7tage|24h|2000` (Startansicht, z. B. `7tage` für Hochwasserartikel), `?live=0` (nur die Datei lesen), `?daten=…`, `?archiv=…`, `?id=…`.

Einbetten in We.Publish:

```html
<iframe src="https://raimundneuss.github.io/Monitor/pegel.html"
  data-koeln-monitor title="Köln-Monitor: Rheinpegel Köln"
  style="width:100%;height:1250px;border:0" loading="lazy"></iframe>
```

---

# Teaser-Kacheln

Für jedes Modul gibt es neben der großen Grafik `xxx.html` eine quadratische Kachel `t_xxx.html` für die Leitseite. Sie zeigt eine aktuelle Kennzahl, standardmäßig Weiß auf Moosgrün, beim Überfahren Moosgrün auf Hellgrün. Ein Klick öffnet `xxx.html` im ganzen Fenster; mit `?ziel=<Adresse>` führt die Kachel stattdessen auf eine We.Publish-Seite.
