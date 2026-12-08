# Het Nederlands Sportoverzicht

De nieuwste sportkoppen van de Nederlandse landelijke media op één pagina, per medium of als tijdlijn, met filter per sport.

## Hoe het werkt

1. `scripts/fetch_feeds.py` haalt elk kwartier de RSS-feeds uit `sources.json` op, bepaalt per kop de sport (trefwoorden) en schrijft ze versleuteld naar `site/data/articles.enc.json`.
2. `site/index.html` is een statische pagina die dat bestand na het wachtwoord ontsleutelt. Geen server en geen database nodig.
3. `.github/workflows/update.yml` draait dat op GitHub Actions en zet de site op GitHub Pages (gratis).

Faalt een feed, dan blijven de koppen van die bron uit de vorige run staan.

## Afscherming met wachtwoord

De koppen worden bij elke update versleuteld (AES-256-GCM; de sleutel komt uit het wachtwoord via PBKDF2-SHA256 met 600.000 rondes). Online staat alleen `data/articles.enc.json`: zonder wachtwoord is daar niets uit te lezen. De pagina zelf bevat geen koppen, alleen het inlogscherm.

- Bezoekers vullen het wachtwoord één keer in; met "Onthoud op dit apparaat" hoeft dat daarna niet meer. Met de knop "Vergrendel" wis je dat weer.
- **Iemand de toegang afnemen:** verander het wachtwoord (zie hieronder) en geef het nieuwe aan de anderen. Bij de volgende update (binnen een kwartier) werkt het oude wachtwoord nergens meer, ook niet op apparaten waar het onthouden was.
- Kies een lang wachtwoord (bijv. vier losse woorden). Iedereen kan het versleutelde bestand downloaden en eindeloos wachtwoorden proberen; een kort wachtwoord is zo te raden.
- Wat niet afgeschermd is: dat de site bestaat en hoe hij eruitziet. De koppen zelf wel.

## Live zetten (± 10 minuten)

1. Maak een nieuwe GitHub-repository en upload de inhoud van deze map.
2. Settings → Secrets and variables → Actions → **New repository secret**: naam `SITE_PASSWORD`, waarde je wachtwoord (minimaal 8 tekens). Wachtwoord wijzigen doe je later op dezelfde plek, waarna je de workflow één keer handmatig draait.
3. Settings → Pages → Source: **GitHub Actions**.
4. Actions → "Sportoverzicht bijwerken" → **Run workflow**. Daarna draait hij elk kwartier vanzelf.
5. De site staat op `https://<gebruikersnaam>.github.io/<repo>/`.

## Lokaal testen

```bash
pip install feedparser==6.0.11 cryptography==44.0.0
SITE_PASSWORD='een lang wachtwoord' python scripts/fetch_feeds.py
cd site && python -m http.server 8000   # open http://localhost:8000
```

## Bronnen aanpassen

Voeg een medium toe of wijzig een feed in `sources.json`. Alleen de NOS-feed is gecontroleerd; check bij de eerste run in de Actions-log welke bronnen `ERR` geven en zoek voor die media de juiste RSS-URL op (meestal te vinden via "RSS" onderaan de site).

## Let op

Er worden alleen koppen, tijd en een link naar het origineel getoond, geen artikeltekst. Controleer wel de gebruiksvoorwaarden van de feeds van DPG Media (AD, Volkskrant, Trouw, Parool) en Mediahuis (Telegraaf, NRC) als je de site openbaar of commercieel wilt maken.
