"""Modellene prøves på konstruerte data med kjent svar."""

import numpy as np
import pandas as pd

from kraftinnsikt.stats import modeller as m


def priser(n=1500, b=0.5):
    r = np.random.default_rng(1)
    t = pd.date_range("2021-01-01", periods=n, freq="D")
    tysk = 100 + pd.Series(r.normal(0, 5, n), t).cumsum() / 3 + 10 * (t.dayofweek < 5)
    norsk = 20 + b * tysk + r.normal(0, 2, n)
    p = pd.DataFrame({z: norsk for z in m.NORSKE}, index=t)
    return p.assign(DE_LU=tysk, DK1=tysk, NL=tysk, SE3=norsk, NO2_NSL=np.nan)


def magasindata():
    dato = pd.date_range("2001-01-07", "2025-12-28", freq="W-SUN")
    uke = dato.isocalendar()
    d = pd.DataFrame({"dato": dato, "iso_aar": uke["year"].values, "iso_uke": uke["week"].values,
                      "fylling": 50.0})
    d.loc[d["iso_aar"] > 2020, "fylling"] = 50 + 10 * np.sin(np.arange((d["iso_aar"] > 2020).sum()))
    return pd.concat([d.assign(sone=z) for z in m.NORSKE], ignore_index=True).assign(
        normal=50.0, avvik=lambda x: x["fylling"] - 50)


def test_endringsmodell_finner_kjent_koeffisient():
    k = m.endringsmodell(priser(), "NO2")["koeff"][0]
    assert k["lav"] < 0.5 < k["hoy"] and abs(k["b"] - 0.5) < 0.05


def test_forsinkelse_har_topp_samme_dag():
    f = m.forsinkelse(priser())
    assert f["lag"][int(np.argmax(f["r"]["NO1"]))] == 0


def test_ufullstendig_aar_gir_ingen_korrelasjon():
    rader = [x for x in m.samvariasjon(priser()) if x["utland"] == "NO2_NSL"]
    assert rader and all(x["r"] is None for x in rader)


def test_prognosen_bruker_ikke_framtidige_priser():
    p, mag = priser(), magasindata()
    a = m.prognosetest(p.iloc[:-1], mag, "NO2")
    q = p.copy()
    q.iloc[-1] = 9999.0                                  # endrer bare siste dag
    b = m.prognosetest(q, mag, "NO2")
    fa, fb = a["mae"]["modell"] * a["n"], b["mae"]["modell"] * b["n"]
    # Alle tidligere feil er like. Den nye dagen bommer med omtrent hele hoppet.
    assert b["n"] == a["n"] + 1 and 9000 < fb - fa < 10500
