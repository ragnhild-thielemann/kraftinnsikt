"""Statistikk for priser, kraftflyt og magasinfylling. Ingen av resultatene er kausale.

Prisene i Norge og Europa settes i samme auksjon. En sammenheng samme dag sier derfor ikke
hvem som påvirker hvem.
"""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.stattools import durbin_watson
from statsmodels.tsa.stattools import adfuller

from kraftinnsikt import config
from kraftinnsikt.storage.db import Database

NORSKE = ["NO1", "NO2", "NO3", "NO4", "NO5"]
UTLAND = ["DE_LU", "DK1", "NL", "SE3", "NO2_NSL"]
START = "2021-01-01"
TEST_FRA = "2025-01-01"
NORMAL = (2001, 2020)        # referanseperiode for magasinfylling


def dognpriser(db: Database) -> pd.DataFrame:
    """Døgnsnitt i EUR/MWh, norsk tid. Døgn med manglende timer blir tomme."""
    d = db.sporr("""SELECT sone, time_utc, pris_mwh FROM price_hovedauksjon WHERE komplett
                    AND time_utc >= TIMESTAMP '2020-12-31 23:00'""")
    p = d.pivot(index="time_utc", columns="sone", values="pris_mwh")
    p.index = p.index.tz_localize("UTC").tz_convert(config.OSLO)
    timer = pd.Series(1, index=pd.date_range(p.index[0], p.index[-1], freq="h"))
    krav = timer.groupby(timer.index.tz_localize(None).normalize()).sum()
    g = p.groupby(p.index.tz_localize(None).normalize())
    return g.mean().where(g.count().eq(krav, axis=0))[[*NORSKE, *UTLAND]].asfreq("D")


def magasin(db: Database) -> pd.DataFrame:
    """Fyllingsgrad i prosent, og avvik fra snittet for samme uke i referanseperioden."""
    m = db.sporr("""SELECT sone, dato, iso_aar, iso_uke, fyllingsgrad * 100 AS fylling
                    FROM reservoir ORDER BY sone, dato""")
    m["dato"] = pd.to_datetime(m["dato"])
    ref = m[m["iso_aar"].between(*NORMAL)].groupby(["sone", "iso_uke"])["fylling"].mean()
    normal = pd.MultiIndex.from_frame(m[["sone", "iso_uke"]]).map(ref)
    return m.assign(normal=normal.astype(float), avvik=m["fylling"] - normal.astype(float))


def _uten_ukemonster(s: pd.DataFrame) -> pd.DataFrame:
    """Trekker fra snittet per ukedag, siden priser flest steder faller i helgene."""
    return s - s.groupby(s.index.dayofweek).transform("mean")


def samvariasjon(p: pd.DataFrame) -> list[dict]:
    """Korrelasjon per år mellom døgnendringer, renset for ukemønster."""
    e = _uten_ukemonster(p.diff())
    ut = []
    for a in NORSKE:
        for b in UTLAND:
            for aar, g in e.groupby(e.index.year):
                d = g[[a, b]].dropna()
                ut.append({"norsk": a, "utland": b, "aar": int(aar), "n": len(d),
                           "r": d[a].corr(d[b]) if len(d) >= 200 else None})
    return ut


def forsinkelse(p: pd.DataFrame, maks: int = 7) -> dict:
    """Korrelasjon mellom norsk endring dag t og tysk endring dag t-k."""
    e = _uten_ukemonster(p.diff())
    return {"lag": list(range(-maks, maks + 1)), "n": int(e["DE_LU"].notna().sum()),
            "r": {a: [e[a].corr(e["DE_LU"].shift(k)) for k in range(-maks, maks + 1)]
                  for a in NORSKE}}


def _adf_p(serie: pd.Series) -> float:
    with warnings.catch_warnings():             # statsmodels 0.15 varsler om nytt returformat
        warnings.simplefilter("ignore", FutureWarning)
        return float(adfuller(serie)[1])


def _koeff(m, navn: dict) -> list[dict]:
    ki = m.conf_int()
    return [{"navn": tekst, "b": m.params[k], "se": m.bse[k], "lav": ki.loc[k, 0],
             "hoy": ki.loc[k, 1], "p": m.pvalues[k]} for k, tekst in navn.items()]


def endringsmodell(p: pd.DataFrame, sone: str) -> dict:
    """Døgnendring i norsk pris forklart med endring i tysk pris samme dag og ukedag."""
    e = p[[sone, "DE_LU"]].diff().dropna()
    x = pd.get_dummies(e.index.dayofweek, drop_first=True, prefix="ukedag", dtype=float)
    x.index = e.index
    x = sm.add_constant(x.assign(tysk=e["DE_LU"]))
    m = sm.OLS(e[sone], x).fit(cov_type="HAC", cov_kwds={"maxlags": 14})
    return {"n": int(m.nobs), "r2": m.rsquared, "dw": float(durbin_watson(m.resid)),
            "koeff": _koeff(m, {"tysk": "Endring i tysk pris"})}


def nivaamodell(p: pd.DataFrame, m: pd.DataFrame, sone: str) -> dict:
    """Ukesnitt forklart med tysk pris, magasinavvik ved forrige ukeslutt og måned."""
    u = p[[sone, "DE_LU"]].resample("W-SUN").agg(lambda s: s.mean() if s.notna().all() else np.nan)
    mag = m[m["sone"] == sone].set_index("dato")["avvik"].asfreq("W-SUN").shift(1)
    d = u.assign(magasin=mag.reindex(u.index)).dropna()
    x = pd.get_dummies(d.index.month, drop_first=True, prefix="mnd", dtype=float)
    x.index = d.index
    x = sm.add_constant(x.assign(tysk=d["DE_LU"], magasin=d["magasin"]))
    r = sm.OLS(d[sone], x).fit(cov_type="HAC", cov_kwds={"maxlags": 8})
    return {"n": int(r.nobs), "r2": r.rsquared, "dw": float(durbin_watson(r.resid)),
            "adf_p_residual": _adf_p(r.resid),
            "koeff": _koeff(r, {"tysk": "Tysk pris",
                                "magasin": "Magasinfylling over normalen, prosentpoeng"}),
            "dato": [f"{t:%Y-%m-%d}" for t in d.index], "faktisk": d[sone].round(1).tolist(),
            "modell": r.fittedvalues.round(1).tolist()}


def prognosetest(p: pd.DataFrame, m: pd.DataFrame, sone: str) -> dict:
    """Prognose for morgendagens døgnpris, bare med data som var kjent dagen før.

    Modellen estimeres på nytt hver måned med all tidligere historikk, og måles på 2025 og 2026.
    """
    mag = m[m["sone"] == sone].set_index("dato")["avvik"]
    # NVE publiserer søndagens fylling på onsdag. Fire dagers forsinkelse unngår framtidsdata.
    mag.index = mag.index + pd.Timedelta(days=4)
    d = pd.DataFrame({
        "y": p[sone], "igaar": p[sone].shift(1), "uke": p[sone].shift(7),
        "snitt7": p[sone].shift(1).rolling(7).mean(), "tysk": p["DE_LU"].shift(1),
        "magasin": mag.reindex(p.index, method="ffill")}).dropna()
    x = pd.get_dummies(d.index.dayofweek, drop_first=True, prefix="u", dtype=float)
    x.index = d.index
    x = sm.add_constant(pd.concat([d.drop(columns="y"), x], axis=1))
    biter = []
    for mnd in pd.period_range(TEST_FRA, d.index[-1], freq="M"):
        tren, test = d.index < mnd.start_time, d.index.to_period("M") == mnd
        if test.any():
            fit = sm.OLS(d["y"][tren], x[tren]).fit()
            biter.append(fit.predict(x[test]))
    spaadd = pd.concat(biter)
    y = d["y"].reindex(spaadd.index)
    metoder = {"modell": spaadd, "igaar": d["igaar"].reindex(y.index),
               "uke": d["uke"].reindex(y.index)}
    feil = {k: v - y for k, v in metoder.items()}
    # Test av om modellens feil i snitt er mindre enn ved å gjenta gårsdagens pris
    tap = feil["modell"].abs() - feil["igaar"].abs()
    t = sm.OLS(tap, np.ones(len(tap))).fit(cov_type="HAC", cov_kwds={"maxlags": 14})
    return {"n": len(y), "fra": f"{y.index[0]:%Y-%m-%d}", "til": f"{y.index[-1]:%Y-%m-%d}",
            "mae": {k: float(f.abs().mean()) for k, f in feil.items()},
            "rmse": {k: float((f**2).mean() ** 0.5) for k, f in feil.items()},
            "snittpris": float(y.mean()), "forskjell_mae": float(t.params.iloc[0]),
            "forskjell_p": float(t.pvalues.iloc[0])}


def magasinkurver(m: pd.DataFrame) -> dict:
    """Fylling per uke i år og i fjor, med laveste, høyeste og snitt i referanseperioden."""
    ut, siste = {}, int(m["iso_aar"].max())
    for sone, g in m.groupby("sone"):
        uker = range(1, 53)
        ref = g[g["iso_aar"].between(*NORMAL)].groupby("iso_uke")["fylling"]
        rad = {k: s.reindex(uker) for k, s in
               {"min": ref.min(), "snitt": ref.mean(), "maks": ref.max()}.items()}
        for navn, aar in {"iaar": siste, "ifjor": siste - 1}.items():
            rad[navn] = g[g["iso_aar"] == aar].set_index("iso_uke")["fylling"].reindex(uker)
        ut[sone] = {k: [None if pd.isna(v) else round(float(v), 1) for v in s]
                    for k, s in rad.items()}
    return {"aar": siste, "referanse": list(NORMAL), "siste_dato": f"{m['dato'].max():%Y-%m-%d}",
            "soner": ut}


def alt(db: Database) -> dict:
    p, m = dognpriser(db), magasin(db)
    return {
        "fra": START, "til": f"{p.index[-1]:%Y-%m-%d}", "dogn": len(p),
        "samvariasjon": samvariasjon(p), "forsinkelse": forsinkelse(p),
        "endring": {z: endringsmodell(p, z) for z in NORSKE},
        "nivaa": {z: nivaamodell(p, m, z) for z in NORSKE},
        "prognose": {z: prognosetest(p, m, z) for z in NORSKE},
        "magasin": magasinkurver(m),
    }
