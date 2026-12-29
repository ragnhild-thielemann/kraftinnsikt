# Første analyse: priser, kraftflyt og Norgespris

Periode: 1. januar 2025 til 28. desember 2026. Hentet fra ENTSO-E 29. desember 2026.
Analysen er beskrivende. Ingen av resultatene viser årsakssammenheng.

## Priser (observert)

![Spotpris per område](priser.png)

| EUR/MWh, snitt | NO1 | NO2 | NO3 | NO4 | NO5 |
| --- | --- | --- | --- | --- | --- |
| 2025 | 58,4 | 65,4 | 21,1 | 8,7 | 46,9 |
| 2026 til 28.12 | 121,1 | 124,7 | 92,6 | 33,6 | 120,4 |

Prisen i NO1, NO2 og NO5 var høyest i november 2026, med et månedssnitt på 200–212 EUR/MWh.

## Sammenligning med utlandet (beregnet)

- NO2 var i snitt 9,9 EUR/MWh billigere enn DK1 og 15,1 billigere enn Tyskland.
- NO2 var 30,1 EUR/MWh dyrere enn SE3.
- Endringer i døgnprisen i NO2 samvarierer tydelig med DK1 (0,79) og Tyskland (0,76).
  For NO4 er samvariasjonen med Tyskland svak (0,16).

Alle kombinasjoner ligger i `sammenheng.csv`.

## Fysisk utveksling (observert)

![Netto utveksling per land](utveksling.png)

| Netto eksport, TWh | 2025 | 2026 til 28.12 |
| --- | --- | --- |
| Danmark | 7,0 | 1,6 |
| Nederland | 2,4 | 0,0 |
| Tyskland | 7,0 | 2,5 |
| Storbritannia | 9,3 | 5,7 |
| Sverige | -3,5 | -5,2 |
| Finland | 0,2 | 0,3 |
| **Sum** | **22,4** | **4,8** |

Små utvekslinger med Russland er ikke med. Summene er ikke avstemt mot SSB ennå.

## Norgespris mot spotpris i 2026 (beregnet)

Snitt i øre/kWh uten mva. for jevnt forbruk under månedstaket, bolig. Nettleie, elavgift og påslag
er ikke med. Prisene er regnet om med Norges Banks dagskurs. Helger og helligdager bruker siste
kurs før datoen. Kraftbørsens egen kurs kan avvike litt.

| | Spot | Spot med strømstøtte | Norgespris | Norgespris sparer |
| --- | --- | --- | --- | --- |
| NO1 | 132 | 79 | 40 | 39 |
| NO2 | 136 | 79 | 40 | 39 |
| NO3 | 101 | 74 | 40 | 34 |
| NO4 | 37 | 31 | 40 | -9 |
| NO5 | 132 | 80 | 40 | 40 |

I NO4 lønte spot med støtte seg, i de andre områdene lønte Norgespris seg. En husholdning bruker mer
strøm om vinteren, så eget resultat vil avvike.

## Kontroll av datagrunnlaget

- **Pris mot uavhengig serie:** NO2 stemmer i 27 047 av 27 048 timer, desember 2021 til desember 2024.
  Avviket er 28. mai 2023 kl. 14, der ENTSO-E oppgir -10 EUR/MWh og referansen 0. Det er ikke forklart.
- **Hull:** ingen manglende timer i 2025–2026 for norske områder. DE-LU og NL mangler 24 timer,
  fra 20. november 2026 kl. 00.
- **Flaskehalsinntekter 2025:** anslag for Statnetts halvdel mot Statnetts publiserte tall.

| Mill. EUR | Anslag | Statnett | Avvik |
| --- | --- | --- | --- |
| Danmark | 128,3 | 123,8 | +4 % |
| Nederland | 53,7 | 50,1 | +7 % |
| Tyskland | 148,7 | 138,7 | +7 % |
| Sverige | 78,6 | 114,1 | -31 % |

Anslaget er prisforskjell × fysisk flyt × 50 %, uten fradrag for tap. For Sverige kan fysisk flyt
avvike mye fra det markedet handlet, og flytbasert kobling fordeler inntekten annerledes. Det er en
mulig forklaring på avviket, men den er ikke testet. Metoden bør ikke brukes for Sverige.

Kilde for Statnetts tall:
<https://www.statnett.no/globalassets/for-aktorer-i-kraftsystemet/tariff/flaskehalsinntekter-2021-2025.pdf>

## Mangler

- Tilgjengelig kapasitet (NTC): ENTSO-E har bare data for NO2–NL i testukene.
- Britisk pris: ENTSO-E har ingen data. Inntekt og prisforskjell for North Sea Link er ikke beregnet.
- Magasinfylling er hentet, men ikke brukt i analysen ennå.

## Lag analysen på nytt

```powershell
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m kraftinnsikt kilder
.venv\Scripts\python -m kraftinnsikt gjenoppbygg
.venv\Scripts\python -m kraftinnsikt analyse
```

`analyse` oppdaterer tabellene og figurene, men ikke tallene i denne teksten.
