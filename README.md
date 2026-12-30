# Kansrijk – voetbalvoorspellingen

Een webapp voor je telefoon. Elke ochtend krijg je:

- **Top 10**: de 10 meest waarschijnlijke picks met een odd van 1.50 of hoger
- **Top 5**: eerst kanshebbers (de laatste 5, de thuis/uit-reeks en de recente H2H wijzen dezelfde kant op, bijv. BTTS of teamgoals over 1.5; kans 50%+), daarna de picks met de meeste value bij minimaal 55% kans en een odd van 1.70+, aangevuld tot 5 met odd 1.60+ (eventueel met licht negatieve value, label "lage value")
- **Specials**: tot 5 picks voor teamwinst, winst + BTTS en over 2.5 + BTTS (kans 40%+, odd 1.70+, geen negatieve value)
- **Combi**: de double en triple van de dag, 2 of 3 wedstrijden gecombineerd met een totaalodd rond 2 (double) en rond 3 (triple). Elk onderdeel heeft minimaal 60% kans, elke wedstrijd komt maar in één combi voor en niet als hij al een losse pick is, en binnen een combi is elke markt waar mogelijk anders
- **Interessant vandaag**: tot 10 wedstrijden met minimaal 50% kans en odd 1.30+ die net niet aan de strengere eisen voldoen
- **Wedstrijden**: alle geanalyseerde wedstrijden per competitie, met kans op een goal per helft, O2.5 en BTTS
- **Wedstrijdpagina** (tik op een wedstrijd), met vijf tabbladen:
  - *Overzicht*: samenvatting tegenover het competitiegemiddelde (over 2.5/1.5, BTTS, goals, kaarten, corners), "wie gaat winnen" (thuisvorm tegen uitvorm, met uitslagen), team trends, teamkaarten met vorm en stats voor algemeen/thuis/uit (inclusief xG), blessures en de redenering van het model
  - *Goals*: gaat team X scoren?, vergelijking goals voor/tegen, tabellen voor totaal goals, 1e en 2e helft, BTTS (ook per helft), zelf gescoord en tegengoals
  - *H2H*: winstverdeling, overs, BTTS en clean sheets met aantallen, en alle vorige uitslagen
  - *Corners*: corners en kaarten voor/tegen/totaal, over-percentages en het competitiegemiddelde
  - *Markten*: goal-timing, kans dat elk team scoort en alle markten (kans, fair odd, odd, value)
  - Bij Goals en Corners kies je tussen thuis/uit, laatste 10 en dit seizoen
- **Analyse**: per dag welke picks goed en fout waren, waarom een pick waarschijnlijk misging, welke markten wel uitkwamen, en een totaaloverzicht per kansniveau, markt, lijst en competitie. Elke nacht rond 01:00 schrijft Claude er een dagverslag met lessen bij.
- **Resultaten**: hoe vaak de picks raak waren en wat het oplevert (ROI), automatisch bijgehouden

Deze markten doen mee voor de picks: 1X2, dubbele kans (1X/X2), over 1.5, over 2.5, under 3.5, BTTS, over 2.5 + BTTS, teamgoals over 1.5/2.5 (thuis en uit) en BTTS + winst. Odds voor dubbele kans, teamgoals en BTTS + winst komen van API-Football.

De app draait gratis op GitHub. Elke dag om ±04:45, 12:15 en 17:15 haalt GitHub automatisch de data op, rekent alles door en zet de picks klaar. Wedstrijden die al bezig zijn blijven zichtbaar (met LIVE-label), en picks van begonnen wedstrijden blijven staan. Om 23:45 rekent een extra run de picks van die dag af: bij elke pick zie je dan ✓ Goed of ✗ Fout met de eindstand.

---

## Wat je nodig hebt

| Wat | Waarvoor | Kosten |
|---|---|---|
| **FootyStats API** (footystats.org/api) | wedstrijden, laatste 10, H2H, xG, odds | vanaf £29,99/mnd |
| **API-Football** (dashboard.api-football.com) – *optioneel maar aanbevolen* | blessures/schorsingen + odds teamgoals en BTTS+winst | gratis (100/dag) of Pro $19/mnd |
| **GitHub-account** (github.com) | laat de app elke dag draaien en host de pagina | gratis |

> Tip: de gratis versie van API-Football geeft mogelijk geen toegang tot het lopende seizoen. Als je in de Actions-log "plan" of "season" ziet staan, heb je Pro nodig voor de blessuredata. Zonder die data werkt de app ook, alleen dan zonder blessures en met minder markten.

### Competities om te kiezen bij FootyStats

**Europa:** Eredivisie, Eerste Divisie · Premier League, Championship, League One, League Two · La Liga, Segunda División · Bundesliga, 2. Bundesliga · Serie A, Serie B · Ligue 1, Ligue 2 · Primeira Liga, Liga Portugal 2 · Süper Lig, 1. Lig · Belgische Pro League · Schotse Premiership · Ekstraklasa (PL) · Superliga (DK) · Eliteserien (NO) · Super League (GR) · Champions League, Europa League, Conference League
**Azië:** J1 League, K League 1, Saudi Pro League
**Amerika:** MLS, Liga MX, Brasileirão Série A, Liga Profesional (ARG)

De app gebruikt automatisch alle competities in je FootyStats-pakket. Je hoeft in de code niets aan te passen.

---

## Installatie (eenmalig, ±15 minuten, makkelijkst op een computer)

1. **Maak een repository.** Log in op github.com → **New repository** → naam `voetbal-voorspeller` → kies **Public** (dan is de pagina gratis) → **Create**.
2. **Upload de bestanden.** Pak de zip uit. Kies in je repository **Add file → Upload files** en sleep de *inhoud* van de map erin (`config.json`, `README.md`, en de mappen `scripts`, `docs` en `.github`) → **Commit changes**.
   *Zie je de map `.github` niet staan?* Dat is een verborgen map. Kies dan **Add file → Create new file**, typ als naam `.github/workflows/daily.yml` en plak de inhoud van dat bestand erin.
3. **Zet je API-sleutels erin.** Ga naar **Settings → Secrets and variables → Actions → New repository secret**:
   - Naam `FOOTYSTATS_KEY`, met als waarde je FootyStats-sleutel
   - Naam `APIFOOTBALL_KEY`, met als waarde je API-Football-sleutel (optioneel)

   Je sleutels blijven geheim en komen nooit op de pagina te staan.
4. **Zet de pagina aan.** Ga naar **Settings → Pages → Source: Deploy from a branch**, kies **main** en de map **/docs** → **Save**. Na een minuut krijg je een adres als `https://jouwnaam.github.io/voetbal-voorspeller/`.
5. **Doe de eerste run.** Ga naar **Actions → Dagelijkse voorspellingen → Run workflow**. Na een paar minuten staan de picks op je pagina. Daarna gaat het elke ochtend vanzelf.
6. **Zet de app op je telefoon.** Open het adres in Safari (iPhone) of Chrome (Android) → **Deel → Zet op beginscherm**. Je hebt nu een app-icoon.

---

## Zo werkt het model

Dit gebeurt per wedstrijd:

1. **Eis:** beide teams hebben **minimaal 10 gespeelde wedstrijden**. Zo niet, dan wordt de wedstrijd overgeslagen.
2. **Verwachte doelpunten:** de aanval van de thuisploeg wordt afgezet tegen de verdediging van de uitploeg, en andersom. Dat gebeurt over de laatste 10 wedstrijden, met aparte thuis- en uitcijfers.
3. **xG** van de laatste 10 telt voor 50% mee. Dat is betrouwbaarder dan alleen echte goals.
4. **Thuisvoordeel.**
5. **Vorm:** de goals voor en tegen in de **laatste 5 wedstrijden** tellen voor 40% mee naast de laatste 10. Dat geldt ook voor de over/BTTS-percentages.
6. **H2H:** alleen **onderlinge duels uit het afgelopen jaar** tellen mee. Vanaf 2 recente duels telt het onderlinge doelpuntenpatroon mee, bij 5 of meer voor de volle 15%. Bij minder dan 2 krijgt de pick een label en zakt hij iets in de ranglijst. Oudere duels zie je nog wel (vervaagd) op het H2H-tabblad.
7. **Blessures/schorsingen** (via API-Football): per speler die zeker mist, daalt de verwachting van dat team met 2,5% (maximaal 12,5%).
8. **Poisson-verdeling** van alle mogelijke uitslagen. Daaruit volgt de kans per markt.
9. **Mengen met de markt en de statistiek:** bij 1X2 en dubbele kans telt de bookmaker (zonder marge) voor 70% mee. Bij goalmarkten telt de bookmaker 60% en de echte frequentie 15%: hoe vaak de thuisploeg thuis en de uitploeg uit over X goals, BTTS of 2+ eigen goals had, en hoe vaak de tegenstander 2+ goals weggaf. Zo kan een underdog die vaak scoort tegen een lekke defensie toch hoog uitkomen bij teamgoals.
10. **Value** = kans × odd − 1. Positief betekent dat de odd hoger is dan het model eerlijk vindt.

**Selectie:** per wedstrijd komt er maximaal 1 pick in de lijsten.

- **Top 10** sorteert op kans: minimaal 65% kans en geen negatieve value.
- **Top 5** sorteert op value: minimaal 55% kans.

Zijn er te weinig picks die aan de eisen voldoen, dan zie je er gewoon minder.

## Instellingen aanpassen (`config.json`)

| Instelling | Betekenis |
|---|---|
| `lijsten.veilig.min_odd` / `lijsten.value.min_odd` | minimale odd (1.50 / 1.60); `lijsten.value.stappen` bepaalt hoe de Top 5 wordt gevuld |
| `aantal` | aantal picks per lijst |
| `eisen.min_wedstrijden_per_team` | minimaal aantal gespeelde wedstrijden (10) |
| `eisen.gewenst_h2h` | aantal recente H2H-duels voor vol gewicht (5) |
| `eisen.min_h2h` / `eisen.h2h_max_dagen` | minimaal aantal recente H2H-duels (2) en hoe oud een duel mag zijn (365 dagen) |
| `eisen.min_kans_veilig` / `min_kans_value` | minimale kans per lijst |
| `model.gewicht_*` | hoe zwaar xG, H2H, vorm (`gewicht_laatste5`), de markt en de statistiek meetellen |
| `patronen` | drempels voor kanshebbers: % in de laatste 5 (80), thuis/uit-reeks (60), recente H2H (50), teamgoals 2+ in de laatste 5 (60) en tegenstander 2+ tegen (50) |
| `markten` | welke markten meedoen voor de Top 10/Top 5. Mogelijk: `1`, `X`, `2`, `1X`, `X2`, `over15`, `over25`, `over35`, `under25`, `under35`, `btts`, `btts_nee`, `over25_btts`, `thuis_over15`, `thuis_over25`, `uit_over15`, `uit_over25`, `btts_thuiswin`, `btts_uitwin` |

Pas het bestand aan op GitHub (potloodje) → **Commit**. De volgende run gebruikt de nieuwe instellingen.

## Lokaal testen

```bash
python scripts/run_daily.py --demo          # nepdata, geen sleutel nodig
FOOTYSTATS_KEY=... python scripts/run_daily.py
python -m http.server -d docs 8000          # open http://localhost:8000
```

## Belangrijk

- Kansen zijn schattingen, geen garanties. Ook een pick van 70% gaat 3 op de 10 keer mis.
- Kijk eerst een paar weken naar het tabblad **Resultaten** voordat je er geld op zet.
- Zet nooit meer in dan je kunt missen. Hulp nodig? Kijk op loketkansspel.nl.
