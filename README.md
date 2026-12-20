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

Vier Ansichten zum Umschalten (Reiter, auch per Pfeiltasten). Start mit „Großstädte“, per `?ansicht=nachbarn`, `?ansicht=laender` oder `?ansicht=nrw` mit einer anderen Ansicht.

- **Großstädte:** die 14 größten Städte: Köln, Berlin, Bremen, Dortmund, Düsseldorf, Duisburg, Essen, Frankfurt am Main, Hamburg, Region Hannover, Leipzig, München, Nürnberg, Stuttgart, dazu Deutschland. Berlin und Hamburg sind Stadtstaaten und werden über die Ländertabelle der BA abgerufen. Bremen ist die Stadt ohne Bremerhaven („Bremen, Stadt“). Für Hannover weist die BA nur die Region Hannover aus.
- **Nachbarn:** Köln, Bonn, Leverkusen, Städteregion Aachen, Kreis Düren, Kreis Euskirchen, Oberbergischer Kreis, Rhein-Erft-Kreis, Rhein-Kreis Neuss, Rhein-Sieg-Kreis, Rheinisch-Bergischer Kreis, die rheinland-pfälzischen Kreise Ahrweiler und Neuwied, NRW und Deutschland. Bergisch Gladbach fehlt bewusst: Die BA liefert Quoten nur für Kreise und kreisfreie Städte, die Stadt steckt im Rheinisch-Bergischen Kreis. Aus demselben Grund steht für Aachen die Städteregion Aachen (Stadt Aachen und neun Umlandgemeinden).
- **Bundesländer:** Köln, alle 16 Länder und Deutschland. Farben: Köln Orange, NRW Moosgrün 60 %, die übrigen Länder Hellgrün, Deutschland Moosgrün.
- **NRW:** Köln, alle übrigen 21 kreisfreien Städte in NRW (Bielefeld, Bochum, Bonn, Bottrop, Dortmund, Duisburg, Düsseldorf, Essen, Gelsenkirchen, Hagen, Hamm, Herne, Krefeld, Leverkusen, Mönchengladbach, Mülheim an der Ruhr, Münster, Oberhausen, Remscheid, Solingen, Wuppertal), NRW und Deutschland. Alle sind Großstädte. Kreisangehörige Großstädte (Neuss, Paderborn usw.) fehlen, weil die BA für sie keine Quote ausweist; die Städteregion Aachen steht nur bei den Nachbarn. Titel z. B. „Elf der 21 anderen kreisfreien Städte in NRW haben eine höhere Arbeitslosenquote als Köln“.
- **Balken**, absteigend nach der Quote sortiert. Farben: Köln Orange, Vergleichsregionen Hellgrün, NRW Moosgrün 60 %, Deutschland Moosgrün. Rechts die Veränderung zum Vorjahresmonat in Prozentpunkten. Beim Überfahren erscheinen die Zahl der Arbeitslosen und der Vorjahreswert.
- **Titel als Befund**, automatisch erzeugt, z. B. „Köln hat unter acht Großstädten die zweithöchste Arbeitslosenquote“.
- **Tabelle** aller gesammelten Monate seit dem Vorjahresmonat. Die Spalten „Region“ und „Vorjahr“ bleiben beim seitlichen Scrollen stehen. Die Tabelle öffnet beim neuesten Monat.
- Fehlt für eine Region der aktuelle Monat, steht ein Hinweis unter den Balken.

## Regionsnamen prüfen

Die BA erwartet die amtlichen Regionsnamen. Für einige Städte probiert der Sammler mehrere Schreibweisen. Welche Namen funktionieren, zeigt:

```
python sammler/arbeitsmarkt.py --regionen
```

Köln, NRW und Deutschland sind Pflicht: Fehlt eine davon, bricht der Lauf ab. Die übrigen Regionen dürfen ausfallen. Sie bleiben dann auf dem alten Stand, und das Protokoll des Laufs nennt sie. Eine neue Schreibweise trägt man in der Liste `REGIONEN` oben im Skript nach.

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
