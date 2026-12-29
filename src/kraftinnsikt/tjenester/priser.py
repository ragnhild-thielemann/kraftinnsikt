"""Priser i øre/kWh, uten mva. når ikke annet er oppgitt."""

from __future__ import annotations

from datetime import date

import pandas as pd

from kraftinnsikt import config
from kraftinnsikt.storage.db import Database

SNITT = {"time": None, "dogn": "D", "maaned": "MS"}


def dogn_grenser(fra: date, til: date) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Start på fra-dagen og slutt på til-dagen i norsk tid."""
    return (pd.Timestamp(fra).tz_localize(config.OSLO),
            (pd.Timestamp(til) + pd.Timedelta(days=1)).tz_localize(config.OSLO))


def _naiv(t: pd.Timestamp):
    return t.tz_convert("UTC").tz_localize(None).to_pydatetime()


def kurs_per_time(db: Database, indeks: pd.DatetimeIndex) -> pd.DataFrame:
    """Siste publiserte EUR/NOK på eller før leveringsdagen. 'alder' er antall dager gammel."""
    k = db.sporr("SELECT dato, eur_nok FROM fx_rate ORDER BY dato")
    dag = indeks.tz_localize(None).normalize().as_unit("ns")
    if k.empty:
        return pd.DataFrame({"eur_nok": float("nan"), "alder": float("nan")}, index=indeks)
    k["dato"] = pd.to_datetime(k["dato"]).dt.as_unit("ns")
    m = pd.merge_asof(pd.DataFrame({"dag": dag}), k, left_on="dag", right_on="dato")
    return pd.DataFrame({"eur_nok": m["eur_nok"].values,
                         "alder": (m["dag"] - m["dato"]).dt.days.values}, index=indeks)


def timespriser(db: Database, soner: list[str], fra: date, til: date) -> pd.DataFrame:
    """Alle timer i perioden, også dem uten pris (NaN). Kolonner per sone i øre/kWh."""
    a, b = dogn_grenser(fra, til)
    d = db.sporr(
        f"""SELECT sone, time_utc, pris_mwh FROM price_hovedauksjon
            WHERE komplett AND time_utc >= ? AND time_utc < ?
            AND sone IN ({', '.join('?' * len(soner))})""", [_naiv(a), _naiv(b), *soner])
    indeks = pd.date_range(a, b, freq="h", inclusive="left")
    p = d.pivot(index="time_utc", columns="sone", values="pris_mwh")
    p.index = pd.DatetimeIndex(p.index).tz_localize("UTC").tz_convert(config.OSLO)
    p = p.reindex(index=indeks, columns=soner)
    return p.mul(kurs_per_time(db, indeks)["eur_nok"], axis=0) / 10


def aggreger(p: pd.DataFrame, visning: str) -> pd.DataFrame:
    """Snitt per døgn eller måned. Perioder med manglende timer beholdes, men kan telles."""
    regel = SNITT[visning]
    return p if regel is None else p.resample(regel).mean()


def dekning(db: Database) -> tuple[date | None, date | None]:
    """Første hele døgn og siste døgn med norske priser."""
    r = db.sporr("""SELECT min(time_utc) a, max(time_utc) b FROM price_hovedauksjon
                    WHERE sone = 'NO1' AND komplett""").iloc[0]
    if pd.isna(r["a"]):
        return None, None
    a, b = (pd.Timestamp(x).tz_localize("UTC").tz_convert(config.OSLO) for x in r)
    return (a.date() if a.hour == 0 else (a + pd.Timedelta(days=1)).date()), b.date()


def oversikt(db: Database, dag: date, naa: pd.Timestamp) -> list[dict]:
    """Nøkkeltall per norsk område for én dag."""
    soner = config.omrader()["norske_soner"]
    p = timespriser(db, soner, (pd.Timestamp(dag) - pd.Timedelta(days=29)).date(),
                    (pd.Timestamp(dag) + pd.Timedelta(days=1)).date())
    dogn = p.index.date
    i_dag = p[dogn == dag]
    ut = []
    for z in soner:
        s = i_dag[z].dropna()
        d30 = p.loc[dogn <= dag, z]
        d7 = d30[d30.index.date > (pd.Timestamp(dag) - pd.Timedelta(days=7)).date()]
        naa_pris = p[z].get(naa.floor("h"))
        neste = p.loc[p.index > naa, z].dropna().head(6)
        ut.append({
            "sone": z, "naa": naa_pris, "snitt": s.mean() if len(s) else None,
            "timer_med_pris": len(s), "timer_i_dognet": len(i_dag),
            "lavest": s.min() if len(s) else None, "lavest_time": s.idxmin() if len(s) else None,
            "hoyest": s.max() if len(s) else None, "hoyest_time": s.idxmax() if len(s) else None,
            "snitt_7": d7.mean(), "mangler_7": int(d7.isna().sum()),
            "snitt_30": d30.mean(), "mangler_30": int(d30.isna().sum()),
            "neste": [{"time": t, "pris": v} for t, v in neste.items()],
        })
    return ut
