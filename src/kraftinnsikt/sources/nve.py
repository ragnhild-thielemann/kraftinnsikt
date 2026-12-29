"""Magasinfylling fra NVE."""

from __future__ import annotations

import json

import pandas as pd
import requests

from kraftinnsikt.ingest.raw import Raalager

URL = "https://biapi.nve.no/magasinstatistikk/api/Magasinstatistikk/HentOffentligData"


def tolk(innhold: bytes) -> pd.DataFrame:
    """Beholder bare elspotområder.

    omrnr 1-4 brukes både for elspotområder (EL) og vassdragsområder (VASS). Uten filter
    på omrType blandes to ulike områder.
    """
    d = pd.DataFrame(json.loads(innhold))
    if "omrType" not in d:
        raise ValueError("NVE-svaret mangler omrType, og områdene kan ikke skilles.")
    d = d[d["omrType"].str.strip() == "EL"]
    ut = pd.DataFrame({
        "sone": "NO" + d["omrnr"].astype(int).astype(str),
        "dato": pd.to_datetime(d["dato_Id"]).dt.date,
        "iso_aar": d["iso_aar"].astype(int),
        "iso_uke": d["iso_uke"].astype(int),
        "fyllingsgrad": d["fyllingsgrad"].astype(float),
        "kapasitet_twh": d["kapasitet_TWh"].astype(float),
        "fylling_twh": d["fylling_TWh"].astype(float),
    })
    if ut.duplicated(["sone", "dato"]).any():
        raise ValueError("Flere verdier for samme sone og dato i NVE-data.")
    return ut.reset_index(drop=True)


def hent(lager: Raalager):
    svar = requests.get(URL, timeout=120)
    svar.raise_for_status()
    tabell = tolk(svar.content)
    return lager.lagre("nve", "magasin", URL, {}, svar.content), tabell
