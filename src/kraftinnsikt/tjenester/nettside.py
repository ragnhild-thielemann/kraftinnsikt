"""Eksport til den offentlige nettsiden.

Bare beregnede snitt, statistikk og fysisk flyt tas med. Day-ahead-priser per time står ikke på
ENTSO-Es liste over data til fri gjenbruk og eksporteres derfor ikke. Fysisk flyt står på listen.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import yaml

from kraftinnsikt import config
from kraftinnsikt.storage.db import Database
from kraftinnsikt.tjenester.norgespris import historikk
from kraftinnsikt.tjenester.priser import dekning

LAND = {"Danmark": ["DK1"], "Nederland": ["NL"], "Tyskland": ["DE_LU"], "Storbritannia": ["GB"],
        "Sverige": ["SE1", "SE2", "SE3"], "Finland": ["FI"]}


def flyt_per_maaned(db: Database, siste) -> dict:
    """Eksport og import per land i GWh. Måneder med manglende timer oppgis i 'hull'."""
    d = db.sporr("""SELECT fra, til, time_utc, mw FROM flow_hourly WHERE type = 'fysisk'
                    AND komplett AND time_utc >= TIMESTAMP '2020-12-31 23:00'""")
    lokal = d["time_utc"].dt.tz_localize("UTC").dt.tz_convert(config.OSLO)
    d = d.assign(maaned=lokal.dt.strftime("%Y-%m"))[lokal.dt.date <= siste]
    maaneder = sorted(d["maaned"].unique())
    norske = set(config.omrader()["norske_soner"])
    ut = {}
    for land, soner in LAND.items():
        eks = d[d["fra"].isin(norske) & d["til"].isin(soner)].groupby("maaned")["mw"].sum() / 1000
        imp = d[d["til"].isin(norske) & d["fra"].isin(soner)].groupby("maaned")["mw"].sum() / 1000
        ut[land] = {"eksport": [round(x, 3) for x in eks.reindex(maaneder, fill_value=0)],
                    "import": [round(x, 3) for x in imp.reindex(maaneder, fill_value=0)]}
    return {"maaneder": maaneder, "land": ut}


def _skriv(fil: Path, navn: str, data: dict) -> Path:
    fil.parent.mkdir(parents=True, exist_ok=True)
    fil.write_text(f"window.{navn} = " + json.dumps(data, ensure_ascii=False, allow_nan=False,
                                                    separators=(",", ":")) + ";\n",
                   encoding="utf-8", newline="\n")
    return fil


def _les(fil: Path) -> dict:
    return json.loads(fil.read_text(encoding="utf-8").split(" = ", 1)[1].rstrip().rstrip(";"))


def _avrund(x, n: int = 4):
    """Avrunder alle desimaltall i en nestet struktur. NaN blir None."""
    if isinstance(x, dict):
        return {k: _avrund(v, n) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_avrund(v, n) for v in x]
    if isinstance(x, float):
        return None if x != x else round(float(x), n)
    return x


def flyt_per_time(db: Database, mappe: Path, siste) -> list[Path]:
    """Netto fysisk eksport per grense i MW, én fil per år. Manglende timer er null."""
    d = db.sporr("SELECT fra, til, time_utc, mw FROM flow_hourly WHERE type = 'fysisk' AND komplett")
    v = d.pivot(index="time_utc", columns=["fra", "til"], values="mw")
    v.index = v.index.tz_localize("UTC")
    netto = pd.DataFrame({f"{a}-{b}": v[(a, b)] - v[(b, a)]
                          for a, b in config.omrader()["grenser_utland"]
                          if (a, b) in v and (b, a) in v})
    slutt = pd.Timestamp(siste).tz_localize(config.OSLO) + pd.DateOffset(days=1)
    filer = []
    for aar in sorted(set(netto.index.tz_convert(config.OSLO).year)):
        fra = pd.Timestamp(f"{aar}-01-01", tz=config.OSLO).tz_convert("UTC")
        til = min(pd.Timestamp(f"{aar + 1}-01-01", tz=config.OSLO), slutt).tz_convert("UTC")
        timer = pd.date_range(fra, til, freq="h", inclusive="left")
        if not len(timer):
            continue
        fil = mappe / "flyt" / f"{aar}.json"
        ny = netto.reindex(timer)
        if fil.exists():                # ved delvis oppdatering beholdes eldre timer
            gammel = json.loads(fil.read_text(encoding="utf-8"))
            g = pd.DataFrame(gammel["mw"], dtype=float)
            g.index = pd.date_range(gammel["start"], periods=len(g), freq="h")
            alle = pd.date_range(fra, max(g.index[-1], timer[-1]), freq="h")
            ny = ny.reindex(alle).combine_first(g.reindex(alle))
        fil.parent.mkdir(parents=True, exist_ok=True)
        fil.write_text(json.dumps({
            "start": fra.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mw": {k: [None if pd.isna(x) else round(x) for x in ny[k]] for k in ny}},
            separators=(",", ":")), encoding="utf-8", newline="\n")
        filer.append(fil)
    return filer


def utnyttelse(db: Database, siste) -> dict:
    """Målt bruk de siste 365 dagene mot maksimal handelskapasitet."""
    slutt = pd.Timestamp(siste).tz_localize(config.OSLO) + pd.DateOffset(days=1)
    fra = (slutt - pd.DateOffset(days=365)).tz_convert("UTC").tz_localize(None)
    d = db.sporr("""SELECT fra, til, time_utc, mw FROM flow_hourly WHERE type = 'fysisk'
                    AND komplett AND time_utc >= ? AND time_utc < ?""",
                 [fra, slutt.tz_convert("UTC").tz_localize(None)])
    v = d.pivot(index="time_utc", columns=["fra", "til"], values="mw")
    ut = {}
    for a, b in config.omrader()["grenser_utland"]:
        n = (v[(a, b)] - v[(b, a)]).dropna()
        ut[f"{a}-{b}"] = {
            "timer": len(n), "eksport_timer": float((n > 0).mean()),
            "snitt_mw": float(n.abs().mean()), "netto_twh": float(n.sum() / 1e6),
            "maks_ut": float(n.quantile(0.999)), "maks_inn": float(-n.quantile(0.001))}
    return {"fra": str((slutt - pd.DateOffset(days=365)).date()), "til": str(siste), "grenser": ut}


def _forbindelser() -> dict:
    return yaml.safe_load((config.ROT / "config" / "forbindelser.yaml").read_text(encoding="utf-8"))


def _okonomi() -> dict:
    o = yaml.safe_load((config.ROT / "config" / "okonomi.yaml").read_text(encoding="utf-8"))
    f = o["flaskehalsinntekter"]
    for i, sum_ in enumerate(f["oppgitt_sum"]):
        if abs(sum(p[i] for p in f["poster"].values()) - sum_) > 3:   # avrunding i kilden
            raise ValueError(f"Postene for {f['aar'][i]} stemmer ikke med oppgitt sum.")
    return o


def eksporter_alt(db: Database, mappe: Path) -> list[Path]:
    """Full eksport. Krever hele historikken i databasen."""
    from kraftinnsikt.stats.modeller import alt

    _, siste = dekning(db)
    stat = _avrund(alt(db))
    magasin = stat.pop("magasin")
    return [
        eksporter(db, mappe / "data.js"), *flyt_per_time(db, mappe, siste),
        _skriv(mappe / "forbindelser.js", "FORBINDELSER",
               {**_forbindelser(), "bruk": _avrund(utnyttelse(db, siste))}),
        _skriv(mappe / "okonomi.js", "OKONOMI", _okonomi()),
        _skriv(mappe / "statistikk.js", "STATISTIKK", stat),
        _skriv(mappe / "magasin.js", "MAGASIN", magasin)]


def eksporter_nytt(db: Database, mappe: Path) -> list[Path]:
    """Fletter nye måneder inn i filene på nettsiden. Statistikken røres ikke."""
    from kraftinnsikt.stats.modeller import magasin, magasinkurver

    forste, siste = dekning(db)
    ventet = 24 * ((siste - forste).days + 1)
    timer = db.sporr("""SELECT fra, til, count(*) n FROM flow_hourly WHERE type = 'fysisk'
                        AND komplett GROUP BY fra, til""")
    for a, b in config.omrader()["grenser_utland"]:
        n = timer[((timer["fra"] == a) & (timer["til"] == b))]["n"].sum()
        if n < 0.99 * ventet:
            raise ValueError(f"Flyt {a}-{b} har bare {n} av {ventet} timer. Ingenting er endret.")
    fil = mappe / "data.js"
    gammel = _les(fil)
    ny = _les(eksporter(db, mappe / "data.ny.js"))
    (mappe / "data.ny.js").unlink()

    def flett(ma: list, mb: list, a: list, b: list) -> list:
        d = {**dict(zip(ma, a, strict=True)), **dict(zip(mb, b, strict=True))}
        return [d[m] for m in sorted(d)]

    ma, mb = gammel["maaneder"], ny["maaneder"]
    ny["priser"] = {z: {k: flett(ma, mb, gammel["priser"][z][k], v) for k, v in p.items()}
                    for z, p in ny["priser"].items()}
    ny["maaneder"] = sorted({*ma, *mb})
    fa, fb = gammel["flyt"], ny["flyt"]
    ny["flyt"] = {"maaneder": sorted({*fa["maaneder"], *fb["maaneder"]}), "land": {
        n: {k: flett(fa["maaneder"], fb["maaneder"], fa["land"][n][k], v) for k, v in r.items()}
        for n, r in fb["land"].items()}}
    return [_skriv(fil, "KRAFT", ny), *flyt_per_time(db, mappe, siste),
            _skriv(mappe / "magasin.js", "MAGASIN", _avrund(magasinkurver(magasin(db))))]


def eksporter(db: Database, fil: Path) -> Path:
    _, siste = dekning(db)
    priser = {}
    for sone in config.omrader()["norske_soner"]:
        h = historikk(db, sone, "bolig", False)
        priser[sone] = {k: [round(r[k], 2) for r in h]
                        for k in ("spot", "spot_med_stotte", "norgespris")}
    maaneder = [r["maaned"] for r in h]
    satser = config.satser()
    data = {
        "siste_dag": str(siste),
        "laget": pd.Timestamp.now(tz=config.OSLO).date().isoformat(),
        "forste_norgespris": satser["norgespris"][0]["gyldig_fra"].strftime("%Y-%m"),
        "mva": satser["mva"],
        "norgespris": [{"fra": str(s["gyldig_fra"]), "til": str(s["gyldig_til"]),
                        "ore": s["referansepris"], "tak": s["tak_kwh"]}
                       for s in satser["norgespris"]],
        "stotte": [{"fra": str(s["gyldig_fra"]), "til": str(s["gyldig_til"]),
                    "terskel": s["terskel"], "grad": s["dekningsgrad"]}
                   for s in satser["stromstotte"] if s["grunnlag"] == "time"],
        "maaneder": maaneder, "priser": priser, "flyt": flyt_per_maaned(db, siste),
    }
    return _skriv(fil, "KRAFT", data)
