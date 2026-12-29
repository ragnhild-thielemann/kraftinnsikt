"""Klient for ENTSO-E Transparency Platform."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import pandas as pd
import requests

from kraftinnsikt import config
from kraftinnsikt.ingest.entsoe_xml import EntsoeFeil, tolk
from kraftinnsikt.ingest.raw import Raalager

URL = "https://web-api.tp.entsoe.eu/api"
KONTRAKT = "contract_MarketAgreement.Type"


@dataclass(frozen=True)
class Datasett:
    navn: str
    tabell: str
    type: str                       # verdien som lagres i kolonnen 'type'
    grense: bool                    # True: fra/til-sone, False: én sone
    parametere: dict = field(hash=False)


DATASETT = {d.navn: d for d in [
    Datasett("pris", "price_da", "day_ahead", False,
             {"documentType": "A44", "contract_MarketAgreement.type": "A01"}),
    Datasett("flyt_fysisk", "flow", "fysisk", True, {"documentType": "A11"}),
    Datasett("flyt_planlagt_da", "flow", "planlagt_day_ahead", True,
             {"documentType": "A09", KONTRAKT: "A01"}),
    Datasett("flyt_planlagt_total", "flow", "planlagt_total", True,
             {"documentType": "A09", KONTRAKT: "A05"}),
    Datasett("ntc_da", "capacity", "ntc_day_ahead", True,
             {"documentType": "A61", KONTRAKT: "A01"}),
    Datasett("last", "load", "faktisk", False, {"documentType": "A65", "processType": "A16"}),
    Datasett("last_prognose", "load", "prognose_day_ahead", False,
             {"documentType": "A65", "processType": "A01"}),
    Datasett("produksjon", "generation", "faktisk", False,
             {"documentType": "A75", "processType": "A16"}),
]}


def _omradeparametere(d: Datasett, fra: str, til: str | None) -> dict:
    if d.grense:
        return {"out_Domain": config.eic(fra), "in_Domain": config.eic(til)}
    if d.navn == "pris":
        return {"in_Domain": config.eic(fra), "out_Domain": config.eic(fra)}
    if d.tabell == "load":
        return {"outBiddingZone_Domain": config.eic(fra)}
    return {"in_Domain": config.eic(fra)}


def maaneder(start: pd.Timestamp, slutt: pd.Timestamp):
    """Deler [start, slutt) i kalendermåneder etter norsk tid."""
    start, slutt = start.tz_convert(config.OSLO), slutt.tz_convert(config.OSLO)
    while start < slutt:
        neste = (start.tz_localize(None).normalize().replace(day=1)
                 + pd.DateOffset(months=1)).tz_localize(config.OSLO)
        yield start, min(neste, slutt)
        start = neste


class EntsoeKlient:
    def __init__(self, nokkel: str, lager: Raalager, okt=None, pause=0.2, forsok=4):
        self._nokkel, self.lager = nokkel, lager
        self.okt = okt or requests.Session()
        self.pause, self.forsok = pause, forsok

    def _skjul(self, tekst) -> str:
        return str(tekst).replace(self._nokkel, "***")

    def hent(self, navn: str, fra: str, start, slutt, til: str | None = None, bruk_cache=True):
        """Henter én periode. Returnerer (Henting, tabell)."""
        d = DATASETT[navn]
        parametere = {
            **d.parametere, **_omradeparametere(d, fra, til),
            "periodStart": start.tz_convert("UTC").strftime("%Y%m%d%H%M"),
            "periodEnd": slutt.tz_convert("UTC").strftime("%Y%m%d%H%M"),
        }
        if bruk_cache and (treff := self.lager.finn("entsoe", navn, URL, parametere)):
            return treff[0], tolk(treff[1])
        svar = self._kall(parametere)
        tabell = tolk(svar.content)      # tolkes først, så feilsvar aldri havner i cachen
        henting = self.lager.lagre("entsoe", navn, URL, parametere, svar.content, svar.status_code)
        return henting, tabell

    def _kall(self, parametere: dict):
        feil = ""
        for n in range(self.forsok):
            time.sleep(self.pause if n == 0 else min(60, 5 * 2**n) * bool(self.pause))
            try:
                svar = self.okt.get(
                    URL, params={**parametere, "securityToken": self._nokkel}, timeout=120)
            except requests.RequestException as e:
                feil = self._skjul(e)
                continue
            if svar.status_code == 401:
                raise EntsoeFeil("ENTSO-E avviste API-nøkkelen (401). Kontroller .env.")
            if svar.status_code == 429 or svar.status_code >= 500:
                feil = f"HTTP {svar.status_code}"
                continue
            if svar.status_code != 200:
                # Noen feil kommer som XML med forklaring, og 'ingen data' kan også gjøre det.
                try:
                    tolk(svar.content)
                    return svar
                except EntsoeFeil as e:
                    raise EntsoeFeil(f"HTTP {svar.status_code}: {self._skjul(e)}") from None
                except Exception:
                    raise EntsoeFeil(f"HTTP {svar.status_code}") from None
            return svar
        raise EntsoeFeil(f"Ga opp etter {self.forsok} forsøk: {feil}")
