"""Norgespris-kalkulator og historikk, bygget på domain.norgespris."""

from __future__ import annotations

from datetime import date

import pandas as pd

from kraftinnsikt import config
from kraftinnsikt.domain.norgespris import beregn, norgespris_sats, sats
from kraftinnsikt.storage.db import Database
from kraftinnsikt.tjenester.priser import dekning, timespriser


def _maaned_slutt(m: str) -> date:
    return (pd.Timestamp(m) + pd.offsets.MonthEnd(0)).date()


def _spot(db: Database, sone: str, fra: str, til: str):
    """Spotpris for hele måneder, avgrenset til det som er publisert."""
    p = timespriser(db, [sone], pd.Timestamp(fra).date(), _maaned_slutt(til))[sone]
    _, siste = dekning(db)
    return p[p.index.date <= siste] if siste else p.iloc[:0]


def _snitt_hele_maaneder(p: pd.Series) -> pd.Series:
    m = p.index.strftime("%Y-%m")
    return p.groupby(m).mean()[p.groupby(m).apply(lambda s: s.notna().all())]


def jevnt_forbruk(indeks: pd.DatetimeIndex, kwh: dict[str, float]) -> pd.Series:
    """Fordeler månedens forbruk likt på alle månedens timer, også dem uten pris ennå."""
    ut = pd.Series(0.0, index=indeks)
    navn = indeks.strftime("%Y-%m")
    for m, v in kwh.items():
        start = pd.Timestamp(m).tz_localize(config.OSLO)
        slutt = (pd.Timestamp(m) + pd.offsets.MonthBegin(1)).tz_localize(config.OSLO)
        ut[navn == m] = v / ((slutt - start) / pd.Timedelta(hours=1))
    return ut


def kalkuler(db: Database, sone: str, bolig: str, mva: bool, kontrafaktisk: bool,
             kwh_per_maaned: dict[str, float] | None = None,
             timer: pd.Series | None = None) -> dict:
    if timer is not None:
        fra, til = timer.index.min().strftime("%Y-%m"), timer.index.max().strftime("%Y-%m")
    else:
        fra, til = min(kwh_per_maaned), max(kwh_per_maaned)
    spot = _spot(db, sone, fra, til)
    kwh = timer.reindex(spot.index) if timer is not None else jevnt_forbruk(
        spot.index, kwh_per_maaned)
    d = pd.DataFrame({"spot_ore": spot, "kwh": kwh})
    bestilt = int(len(timer) if timer is not None else len(d))
    d = d.dropna()
    if d.empty:
        raise ValueError("Ingen timer med både pris og forbruk i perioden.")
    d = d.rename_axis("time_utc").reset_index()
    r = beregn(d, bolig, mva, kontrafaktisk, _snitt_hele_maaneder(spot))

    kr = ["kwh", "kr_spot", "kr_spot_med_stotte", "kr_norgespris", "kr_spart_med_norgespris"]
    mnd = r.groupby("maaned")[kr].sum().reset_index()
    diff = r["spot_ore"] - r["referansepris"]
    forste = config.satser()["norgespris"][0]["gyldig_fra"]
    return {
        "sammendrag": {
            **r[kr].sum().to_dict(), "timer": len(r), "timer_uten_data": bestilt - len(r),
            "timer_over": int((diff > 0).sum()), "timer_under": int((diff < 0).sum()),
            "snitt_spot_ore": r["spot_ore"].mean(), "snitt_differanse_ore": diff.mean(),
            "forste_time": r["time_utc"].min(), "siste_time": r["time_utc"].max(),
        },
        "satser": _satser(sorted(r["maaned"].unique()), bolig, kontrafaktisk),
        "kontrafaktisk": bool(pd.Timestamp(fra).date() < forste),
        "maaneder": mnd.to_dict("records"),
        "timer": r[["time_utc", "spot_ore", "referansepris", *kr]].to_dict("records"),
    }


def _satser(maaneder: list[str], bolig: str, kontrafaktisk: bool) -> list[dict]:
    """Satsene som faktisk er brukt, slått sammen der de er like."""
    ut: list[dict] = []
    for m in maaneder:
        dag = pd.Timestamp(m).date()
        n = norgespris_sats(dag, kontrafaktisk)
        rad = {"norgespris": n["referansepris"], "tak_kwh": n["tak_kwh"][bolig],
               "antatt": dag < config.satser()["norgespris"][0]["gyldig_fra"]}
        if bolig == "bolig":
            s = sats("stromstotte", dag)
            rad |= {"terskel": s["terskel"], "dekningsgrad": s["dekningsgrad"],
                    "grunnlag": s["grunnlag"]}
        if ut and {k: v for k, v in ut[-1].items() if k not in ("fra", "til")} == rad:
            ut[-1]["til"] = m
        else:
            ut.append({"fra": m, "til": m, **rad})
    return ut


def historikk(db: Database, sone: str, bolig: str, mva: bool) -> list[dict]:
    """Snittkostnad per kWh og måned ved jevnt forbruk under taket."""
    forste, siste = dekning(db)
    if not siste:
        return []
    start = max(pd.Timestamp(config.satser()["stromstotte"][0]["gyldig_fra"]),
                pd.Timestamp(forste) + pd.offsets.MonthBegin(0))
    fra, til = start.strftime("%Y-%m"), siste.strftime("%Y-%m")
    spot = _spot(db, sone, fra, til)
    snitt = _snitt_hele_maaneder(spot)
    d = spot.dropna().rename("spot_ore").rename_axis("time_utc").reset_index().assign(kwh=1.0)
    r = beregn(d, bolig, mva, True, snitt)
    g = r.groupby("maaned").agg(
        timer=("kwh", "size"), spot=("kr_spot", "mean"), spot_med_stotte=("kr_spot_med_stotte", "mean"),
        norgespris=("kr_norgespris", "mean"))
    g[["spot", "spot_med_stotte", "norgespris"]] *= 100
    grense = config.satser()["norgespris"][0]["gyldig_fra"].strftime("%Y-%m")
    return g.assign(kontrafaktisk=g.index < grense).reset_index().to_dict("records")
