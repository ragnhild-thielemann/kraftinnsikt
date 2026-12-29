"""Første beskrivende analyse. Ingen av resultatene er kausale."""

from __future__ import annotations

from pathlib import Path

import matplotlib
import pandas as pd

from kraftinnsikt import config
from kraftinnsikt.domain.norgespris import beregn
from kraftinnsikt.storage.db import Database

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

NORSKE = ["NO1", "NO2", "NO3", "NO4", "NO5"]
UTLAND = ["SE3", "DK1", "DE_LU", "NL", "NO2_NSL"]
LAND = {"Danmark": ["DK1"], "Nederland": ["NL"], "Tyskland": ["DE_LU"], "Storbritannia": ["GB"],
        "Sverige": ["SE1", "SE2", "SE3"], "Finland": ["FI"]}
# Statnetts publiserte flaskehalsinntekter 2025, mill. EUR
STATNETT_2025 = {"Danmark": 123.8, "Nederland": 50.1, "Tyskland": 138.7, "Sverige": 114.1}
KURSER = [11.0, 11.5, 12.0]     # antakelser, brukes bare når Norges Bank-data mangler
BLAA, GRAA, BLEKK, DEMPET = "#257de0", "#c2c2c2", "#191919", "#666666"


def last_priser(db: Database) -> pd.DataFrame:
    d = db.sporr("""SELECT sone, time_utc, pris_mwh FROM price_hovedauksjon
                    WHERE komplett AND time_utc >= TIMESTAMP '2024-12-31 23:00'""")
    p = d.pivot(index="time_utc", columns="sone", values="pris_mwh")
    p.index = p.index.tz_localize("UTC").tz_convert(config.OSLO)
    return p


def last_eksport(db: Database) -> pd.DataFrame:
    """Netto fysisk eksport per grense i MWh per time. Positiv verdi er ut av Norge."""
    d = db.sporr("""SELECT fra, til, time_utc, mw FROM flow_hourly
                    WHERE type = 'fysisk' AND komplett AND time_utc >= TIMESTAMP '2024-12-31 23:00'""")
    v = d.pivot(index="time_utc", columns=["fra", "til"], values="mw")
    v.index = v.index.tz_localize("UTC").tz_convert(config.OSLO)
    return pd.DataFrame({f"{a}-{b}": v[(a, b)] - v[(b, a)]
                         for a, b in config.omrader()["grenser_utland"]})


def prisnivaa(p: pd.DataFrame) -> pd.DataFrame:
    rader = []
    for aar, g in p.groupby(p.index.year):
        for z in [*NORSKE, *UTLAND]:
            s = g[z].dropna()
            rader.append({"aar": aar, "sone": z, "snitt": s.mean(), "median": s.median(),
                          "min": s.min(), "maks": s.max(), "timer_negativ": int((s < 0).sum()),
                          "timer_med_data": len(s), "timer_mangler": len(g) - len(s)})
    return pd.DataFrame(rader)


def sammenheng(p: pd.DataFrame) -> pd.DataFrame:
    """Korrelasjon i nivå og i endring fra døgn til døgn, pluss prisforskjell."""
    dogn = p.resample("D").mean().diff()
    rader = []
    for a in NORSKE:
        for b in UTLAND:
            d = p[[a, b]].dropna()
            rader.append({
                "norsk": a, "utland": b, "utland_minus_norsk": (d[b] - d[a]).mean(),
                "andel_utland_dyrest": (d[b] - d[a] > 0.01).mean(),
                "andel_lik_pris": ((d[b] - d[a]).abs() <= 0.01).mean(),
                "korr_nivaa_time": d[a].corr(d[b]), "korr_endring_dogn": dogn[a].corr(dogn[b]),
            })
    return pd.DataFrame(rader)


def utveksling(e: pd.DataFrame) -> pd.DataFrame:
    rader = []
    for aar, g in e.groupby(e.index.year):
        for k in e:
            s = g[k].dropna()
            rader.append({"aar": aar, "grense": k, "eksport_twh": s.clip(lower=0).sum() / 1e6,
                          "import_twh": -s.clip(upper=0).sum() / 1e6, "netto_twh": s.sum() / 1e6,
                          "andel_timer_eksport": (s > 0).mean(), "storste_eksport_mw": s.max(),
                          "storste_import_mw": -s.min(), "timer_mangler": len(g) - len(s)})
    return pd.DataFrame(rader)


def flaskehals(p: pd.DataFrame, e: pd.DataFrame) -> pd.DataFrame:
    """Anslag for Statnetts halvdel: prisforskjell x fysisk flyt x 50 %, i mill. EUR."""
    rader = []
    i2025 = e.index.year == 2025
    for land, offisiell in STATNETT_2025.items():
        sum_ = 0.0
        for k in e:
            a, b = k.split("-")
            if b in LAND[land]:
                sum_ += (e[k] * (p[b] - p[a]).reindex(e.index))[i2025].sum() / 2e6
        rader.append({"land": land, "anslag_mill_eur": sum_, "statnett_mill_eur": offisiell,
                      "avvik_prosent": 100 * (sum_ / offisiell - 1)})
    return pd.DataFrame(rader)


def norgespris(db: Database, p: pd.DataFrame, aar: int = 2026) -> tuple[pd.DataFrame, bool]:
    """Pris per kWh ved jevnt forbruk under taket, uten mva."""
    p = p[p.index.year == aar]
    kurs = db.sporr("SELECT dato, eur_nok FROM fx_rate ORDER BY dato")
    if len(kurs):
        serie = kurs.set_index(pd.to_datetime(kurs["dato"]))["eur_nok"]
        alle = pd.date_range(serie.index[0], p.index[-1].tz_localize(None).normalize())
        # Helg og helligdag bruker siste kurs før datoen.
        serie = serie.reindex(alle).ffill()
        dager = p.index.tz_localize(None).normalize()
        varianter = {"Norges Bank, dagskurs": pd.Series(serie.reindex(dager).values, index=p.index)}
    else:
        varianter = {f"antatt {k:.1f}": k for k in KURSER}
    rader = []
    for navn, k in varianter.items():
        for z in NORSKE:
            ore = (p[z] * k / 10).dropna()              # EUR/MWh x NOK/EUR / 10 = øre/kWh
            r = beregn(pd.DataFrame({"time_utc": ore.index, "spot_ore": ore.values, "kwh": 1.0}),
                       mva=False)
            m = r[["kr_spot", "kr_spot_med_stotte", "kr_norgespris"]].mean() * 100
            rader.append({"kurs": navn, "sone": z, "spot": m["kr_spot"],
                          "spot_med_stotte": m["kr_spot_med_stotte"],
                          "norgespris": m["kr_norgespris"],
                          "spart_med_norgespris": m["kr_spot_med_stotte"] - m["kr_norgespris"],
                          "timer_spot_over": int((ore > 40).sum()),
                          "timer_spot_under": int((ore < 40).sum()), "timer": len(ore)})
    return pd.DataFrame(rader), bool(len(kurs))


def _pynt(ax):
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(GRAA)
    ax.grid(axis="y", color="#e7e7e7", lw=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors=DEMPET, length=0, labelsize=9)
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 7)))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m.%y"))


def figurer(p: pd.DataFrame, e: pd.DataFrame, mappe: Path):
    m = p[NORSKE].tz_localize(None).resample("MS").mean()
    fig, akser = plt.subplots(1, 5, figsize=(13, 3.4), sharey=True, layout="constrained")
    for ax, z in zip(akser, NORSKE, strict=True):
        ax.plot(m.index, m.drop(columns=z), color=GRAA, lw=1)
        ax.plot(m.index, m[z], color=BLAA, lw=2)
        ax.set_title(z, loc="left", fontsize=11, color=BLEKK, fontweight="bold")
        _pynt(ax)
    akser[0].set_ylabel("EUR/MWh", color=DEMPET, fontsize=9)
    fig.suptitle("Spotpris per prisområde, månedssnitt. Grå linjer er de andre områdene.",
                 x=0.01, ha="left", fontsize=11, color=BLEKK)
    fig.savefig(mappe / "priser.png", dpi=160)
    plt.close(fig)

    land = pd.DataFrame({n: e[[k for k in e if k.split("-")[1] in s]].sum(axis=1, min_count=1)
                         for n, s in LAND.items() if n != "Finland"})
    m = land.tz_localize(None).resample("MS").sum() / 1e6
    fig, akser = plt.subplots(1, 5, figsize=(13, 3.4), sharey=True, layout="constrained")
    for ax, n in zip(akser, m, strict=True):
        ax.bar(m.index, m[n], width=24, color=[BLAA if x >= 0 else "#f47230" for x in m[n]])
        ax.axhline(0, color=GRAA, lw=1)
        ax.set_title(n, loc="left", fontsize=11, color=BLEKK, fontweight="bold")
        _pynt(ax)
    akser[0].set_ylabel("TWh per måned", color=DEMPET, fontsize=9)
    fig.suptitle("Netto fysisk utveksling. Over null (blå) er eksport, under null (oransje) "
                 "er import.", x=0.01, ha="left", fontsize=11, color=BLEKK)
    fig.savefig(mappe / "utveksling.png", dpi=160)
    plt.close(fig)


def kjor(db: Database, mappe: Path) -> Path:
    mappe.mkdir(parents=True, exist_ok=True)
    p, e = last_priser(db), last_eksport(db)
    np_, har_kurs = norgespris(db, p)
    tabeller = {"prisnivaa": prisnivaa(p), "sammenheng": sammenheng(p),
                "utveksling": utveksling(e), "flaskehals_2025": flaskehals(p, e),
                "norgespris_2026": np_}
    for navn, t in tabeller.items():
        t.to_csv(mappe / f"{navn}.csv", index=False, float_format="%.4f", encoding="utf-8-sig")
    figurer(p, e, mappe)
    (mappe / "grunnlag.txt").write_text(
        f"Priser: {p.index[0]} til {p.index[-1]}, {len(p)} timer\n"
        f"Fysisk flyt: {e.index[0]} til {e.index[-1]}, {len(e)} timer\n"
        f"Valutakurs: {'Norges Bank' if har_kurs else 'ANTATT, Norges Bank-data mangler'}\n"
        f"Siste henting: {db.sporr('SELECT max(hentet_utc) t FROM fetch_log')['t'][0]}\n",
        encoding="utf-8")
    return mappe
