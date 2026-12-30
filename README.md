# Kraftinnsikt

Analyseplattform for norske strømpriser, Norgespris og utenlandsforbindelser.

Prosjektet er en videreutvikling av semesteroppgaven min i ECON3170,
[En kraftanalyse](https://ragnhild-thielemann.github.io/kraftanalyse.html). Koden og rapporten til
oppgaven ligger i [Termpaper_ECON3170_2026](https://github.com/ragnhild-thielemann/Termpaper_ECON3170_2026).

Prosjektet henter data fra ENTSO-E, NVE og Norges Bank, lagrer dem i DuckDB og lager både en lokal
app og den offentlige nettsiden:

- [Priser og Norgespris](https://ragnhild-thielemann.github.io/kraftinnsikt/)
- [Utenlandsforbindelser, kart og kraftflyt](https://ragnhild-thielemann.github.io/kraftinnsikt/forbindelser.html)
- [Økonomi og finansiering](https://ragnhild-thielemann.github.io/kraftinnsikt/okonomi.html)
- [Statistikk](https://ragnhild-thielemann.github.io/kraftinnsikt/statistikk.html)

## Kom i gang

Krever Python 3.10 eller nyere.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env      # fyll inn ENTSOE_API_KEY i .env
pytest
python -m kraftinnsikt datatest
```

`datatest` henter tre korte perioder og skriver `data/rapporter/datatest.csv`. Rapporten viser
hva ENTSO-E faktisk leverer per datasett og grense, med oppløsning og hull.

Start appen. Den henter først de siste prisene og åpnes deretter i nettleseren:

```powershell
python -m kraftinnsikt start
```

API-et har egen dokumentasjon på <http://127.0.0.1:8765/docs> mens appen kjører.

Hent en lengre periode (sluttdatoen er ikke med):

```powershell
python -m kraftinnsikt hent --fra 2020-01-01 --til 2027-01-01
```

## Avstemming mot SSB

Netto eksport i TWh. ENTSO-E-tallene er fysisk flyt:

| Periode | ENTSO-E | SSB |
| --- | --- | --- |
| 2024 | 17,9 | 18,4 |
| 2025 | 22,5 | 22,8 |
| 1. kvartal 2026 | 0,2 | 0,2 |
| 2. kvartal 2026 | 1,5 | 1,5 |
| 3. kvartal 2026 | 2,0 | 2,0 |

SSB-tallene er fra <https://www.ssb.no/elektrisitet> og tilhørende artikler. Årsavviket på 1–3 %
er ikke forklart. Flyt mot Russland er ikke med i ENTSO-E-tallene her.

Lag analysen i [docs/forste-analyse](docs/forste-analyse/README.md) på nytt, uten nye ENTSO-E-kall:

```powershell
python -m kraftinnsikt kilder        # valutakurs og magasinfylling
python -m kraftinnsikt gjenoppbygg   # database fra rådata
python -m kraftinnsikt analyse
```

Lag datafilene til nettsiden:

```powershell
python -m kraftinnsikt nettside --ut nettside/kraftinnsikt            # alt, fra databasen
python -m kraftinnsikt nettside-oppdater --ut nettside/kraftinnsikt   # bare de siste månedene
```

## Statistikk

`src/kraftinnsikt/stats/modeller.py` inneholder:

- korrelasjon mellom døgnendringer, renset for ukemønster, per år og med forskyvning
- regresjon av norsk pris på tysk pris og magasinfylling, med Newey–West-standardfeil
- prognosetest på 2025 og 2026 mot «samme pris som i går», uten bruk av framtidige data

Resultatene er sammenhenger, ikke årsaker. Prisene settes i samme auksjon.

## Prinsipper

- Alle API-svar lagres uendret i `data/raw` med tidspunkt og sjekksum, men uten API-nøkkel.
- Tid lagres i UTC. Døgn og måneder beregnes i norsk tid.
- Manglende data fylles ikke. ENTSO-Es utelatte like verdier (kurvetype A03) gjenopprettes og
  merkes `gjentatt_a03`.
- Fakta om kabler og økonomi ligger i `config/forbindelser.yaml` og `config/okonomi.yaml`, med kilde.
- Satser ligger i `config/satser.yaml` med gyldighetsperiode og kilde. Mangler en sats, stopper
  beregningen.

## Datakilder

| Kilde | Innhold | Enhet |
| --- | --- | --- |
| ENTSO-E Transparency Platform | Day-ahead-pris, flyt, kapasitet, last, produksjon | EUR/MWh, MW |
| NVE | Magasinfylling per elspotområde, ukentlig | andel, TWh |
| Norges Bank | EUR/NOK, virkedager | NOK per EUR |

## Kjente begrensninger

- Britisk pris mangler. ENTSO-E sluttet å motta britiske data 15. juni 2021.
- Tilgjengelig kapasitet (NTC) finnes på ENTSO-E bare for NO2–NL i de testede ukene.
- Strømstøtte før september 2023 fulgte månedens snittpris. Beregningen tar hensyn til det.
- Månedstaket på 5 000 kWh for strømstøtte er ikke bekreftet for årene før 2025.
- Uten opplastet timesforbruk fordeles forbruket jevnt på alle timer i måneden.
- Norges Banks kurs avviker litt fra kursen kraftbørsen bruker.
- Norgespris-beregningen omfatter ikke nettleie, elavgift eller påslag.
