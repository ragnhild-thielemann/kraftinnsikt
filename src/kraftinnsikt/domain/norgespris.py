"""Kostnad med spotpris, strømstøtte og Norgespris, time for time.

Omfatter bare kraftprisen. Nettleie, elavgift og påslag holdes utenfor.
Alle priser inn og alle satser er i øre/kWh uten mva. Kostnader ut er i kroner.
Taket brukes kronologisk gjennom kalendermåneden (norsk tid). Forskriften sier
«de første» kWh per måned, men beskriver ikke metoden nærmere.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from kraftinnsikt import config


class ManglerSats(LookupError):
    pass


def sats(ordning: str, dag: date) -> dict:
    for s in config.satser()[ordning]:
        if s["gyldig_fra"] <= dag <= s["gyldig_til"]:
            return s
    raise ManglerSats(f"Ingen registrert sats for {ordning} den {dag}. Se config/satser.yaml.")


def norgespris_sats(dag: date, kontrafaktisk: bool = False) -> dict:
    """Sats for Norgespris. Før ordningen fantes brukes en antatt sats, men bare på forespørsel."""
    forste = config.satser()["norgespris"][0]
    if kontrafaktisk and dag < forste["gyldig_fra"]:
        return {**forste, "referansepris": config.satser()["kontrafaktisk_referansepris"]}
    return sats("norgespris", dag)


def kwh_under_tak(kwh: pd.Series, maaned: pd.Series, tak: pd.Series) -> pd.Series:
    """Hvor mye av forbruket i hver time som ligger under månedstaket."""
    for_timen = kwh.groupby(maaned).cumsum() - kwh
    return (tak - for_timen).clip(lower=0).combine(kwh, min)


def beregn(timer: pd.DataFrame, bolig: str = "bolig", mva: bool = True,
           kontrafaktisk: bool = False, maanedssnitt: pd.Series | None = None) -> pd.DataFrame:
    """timer: kolonnene time_utc, spot_ore og kwh. Manglende verdier avvises.

    maanedssnitt: spotpris i øre/kWh per 'ÅÅÅÅ-MM'. Kreves for perioder der strømstøtten
    fulgte månedens gjennomsnittspris (før september 2023).
    """
    if bolig not in ("bolig", "fritidsbolig"):
        raise ValueError("bolig må være 'bolig' eller 'fritidsbolig'")
    d = timer[["time_utc", "spot_ore", "kwh"]].copy()
    if d.isna().any().any():
        raise ValueError("Pris eller forbruk mangler. Perioden kan ikke beregnes uten hull.")
    if (d["kwh"] < 0).any():
        raise ValueError("Forbruk kan ikke være negativt.")
    d["time_utc"] = pd.to_datetime(d["time_utc"], utc=True)
    if d["time_utc"].duplicated().any():
        raise ValueError("Samme time finnes flere ganger.")
    d = d.sort_values("time_utc").reset_index(drop=True)
    lokal = d["time_utc"].dt.tz_convert(config.OSLO)
    d["maaned"] = lokal.dt.strftime("%Y-%m")
    dager = lokal.dt.date

    def kolonne(ordning, hent):
        finn = (lambda x: norgespris_sats(x, kontrafaktisk)) if ordning == "norgespris" else (
            lambda x: sats(ordning, x))
        oppslag = {x: hent(finn(x)) for x in dager.unique()}
        return dager.map(oppslag).astype(float)

    faktor = (1 + config.satser()["mva"] if mva else 1) / 100
    d["kr_spot"] = d["spot_ore"] * d["kwh"] * faktor

    d["referansepris"] = ref = kolonne("norgespris", lambda s: s["referansepris"])
    under = kwh_under_tak(d["kwh"], d["maaned"],
                          kolonne("norgespris", lambda s: s["tak_kwh"][bolig]))
    d["kr_norgespris"] = d["kr_spot"] - (d["spot_ore"] - ref) * under * faktor

    if bolig == "bolig":
        terskel = kolonne("stromstotte", lambda s: s["terskel"])
        grad = kolonne("stromstotte", lambda s: s["dekningsgrad"])
        under = kwh_under_tak(d["kwh"], d["maaned"],
                              kolonne("stromstotte", lambda s: s["tak_kwh"][bolig]))
        per_maaned = kolonne("stromstotte", lambda s: s["grunnlag"] == "maanedssnitt") == 1
        grunnlag = d["spot_ore"]
        if per_maaned.any():
            snitt = d["maaned"].map(maanedssnitt if maanedssnitt is not None else {})
            if snitt[per_maaned].isna().any():
                raise ValueError("Månedens gjennomsnittspris må oppgis før september 2023.")
            grunnlag = grunnlag.where(~per_maaned, snitt)
        stotte = (grunnlag - terskel).clip(lower=0) * grad * under * faktor
    else:
        stotte = 0.0                    # strømstøtte gjelder ikke fritidsbolig
    d["kr_spot_med_stotte"] = d["kr_spot"] - stotte
    d["kr_spart_med_norgespris"] = d["kr_spot_med_stotte"] - d["kr_norgespris"]
    return d
