"""EUR/NOK fra Norges Bank. Avviker litt fra kursen kraftbørsen bruker."""

from __future__ import annotations

import io

import pandas as pd
import requests

from kraftinnsikt.ingest.raw import Raalager

URL = "https://data.norges-bank.no/api/data/EXR/B.EUR.NOK.SP"


def tolk(innhold: bytes) -> pd.DataFrame:
    d = pd.read_csv(io.BytesIO(innhold), sep=";", dtype=str, encoding="utf-8-sig")
    return pd.DataFrame({
        "dato": pd.to_datetime(d["TIME_PERIOD"]).dt.date,
        "eur_nok": d["OBS_VALUE"].str.replace(",", ".").astype(float),
    })


def hent(lager: Raalager, start, slutt):
    parametere = {"format": "csv", "startPeriod": str(start), "endPeriod": str(slutt),
                  "locale": "en"}
    svar = requests.get(URL, params=parametere, timeout=60)
    svar.raise_for_status()
    tabell = tolk(svar.content)
    return lager.lagre("norges_bank", "eur_nok", URL, parametere, svar.content), tabell
