"""HTTP-API. Grensesnittet henter alt herfra, slik at det senere kan byttes ut."""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Annotated, Literal

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from kraftinnsikt import config
from kraftinnsikt.domain.norgespris import ManglerSats
from kraftinnsikt.storage.db import Database, DatabaseOpptatt
from kraftinnsikt.tjenester import norgespris, priser

app = FastAPI(title="Kraftinnsikt", version="0.2.0",
              description="Priser i øre/kWh. Tid i norsk tid (Europe/Oslo).")
Sone = Literal["NO1", "NO2", "NO3", "NO4", "NO5"]


def database():
    sti = config.datamappe() / "kraftinnsikt.duckdb"
    if not sti.exists():
        raise HTTPException(503, "Databasen finnes ikke. Kjør 'kraftinnsikt hent' først.")
    try:
        db = Database(sti, skrivebeskyttet=True, vent_sekunder=3)
    except DatabaseOpptatt:
        raise HTTPException(503, "Databasen oppdateres. Prøv igjen om litt.") from None
    try:
        yield db
    finally:
        db.lukk()


Db = Annotated[Database, Depends(database)]


@app.exception_handler(ManglerSats)
@app.exception_handler(ValueError)
async def ugyldig(_, e):
    return JSONResponse({"detail": str(e)}, status_code=422)


def rens(x):
    """NaN blir null, slik at manglende data aldri ser ut som et tall."""
    if isinstance(x, dict):
        return {k: rens(v) for k, v in x.items()}
    if isinstance(x, list):
        return [rens(v) for v in x]
    if x is None or x is pd.NaT:
        return None
    if isinstance(x, (pd.Timestamp, datetime)):
        return pd.Timestamp(x).tz_convert(config.OSLO).isoformat()
    if isinstance(x, float):
        return None if math.isnan(x) else round(x, 4)
    return x.item() if hasattr(x, "item") else x


@app.get("/status")
def status(db: Db):
    forste, siste = priser.dekning(db)
    hentet = db.sporr("SELECT max(hentet_utc) t FROM fetch_log WHERE datasett = 'pris'")["t"][0]
    kurs = db.sporr("SELECT max(dato) d FROM fx_rate")["d"][0]
    return {"forste_prisdag": forste, "siste_prisdag": siste,
            "pris_hentet": rens(pd.Timestamp(hentet)) if hentet else None,
            "siste_kurs": None if pd.isna(kurs) else str(pd.Timestamp(kurs).date())}


@app.get("/oversikt")
def oversikt(db: Db, dag: date | None = None, mva: bool = True):
    naa = pd.Timestamp.now(tz=config.OSLO)
    rader = priser.oversikt(db, dag or naa.date(), naa)
    f = 1 + config.satser()["mva"] if mva else 1
    for r in rader:
        for k in ("naa", "snitt", "lavest", "hoyest", "snitt_7", "snitt_30"):
            r[k] = None if r[k] is None else r[k] * f
        for n in r["neste"]:
            n["pris"] *= f
    return rens({"dag": str(dag or naa.date()), "tidspunkt": naa, "mva": mva, "soner": rader})


@app.get("/priser")
def hent_priser(db: Db, soner: Annotated[list[Sone], Query()], fra: date, til: date,
                visning: Literal["time", "dogn", "maaned"] = "time", mva: bool = True):
    if til < fra:
        raise HTTPException(422, "Sluttdato er før startdato.")
    if visning == "time" and (til - fra).days > 366:
        raise HTTPException(422, "Timesvisning kan dekke høyst 366 dager.")
    p = priser.timespriser(db, list(dict.fromkeys(soner)), fra, til)
    p = p * (1 + config.satser()["mva"]) if mva else p
    mangler = p.isna().sum().to_dict()
    a = priser.aggreger(p, visning)
    return {"enhet": "øre/kWh", "mva": mva, "visning": visning, "timer": len(p),
            "timer_mangler": rens(mangler), "tid": [t.isoformat() for t in a.index],
            "serier": {z: rens(a[z].tolist()) for z in a}}


class Forbrukstime(BaseModel):
    tid: datetime
    kwh: float = Field(ge=0)


class Kalkyle(BaseModel):
    sone: Sone
    bolig: Literal["bolig", "fritidsbolig"] = "bolig"
    mva: bool = True
    kontrafaktisk: bool = False
    kwh_per_maaned: dict[Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")],
                         Annotated[float, Field(ge=0, allow_inf_nan=False)]] | None = None
    timer: list[Forbrukstime] | None = None

    @model_validator(mode="after")
    def en_kilde(self):
        if bool(self.kwh_per_maaned) == bool(self.timer):
            raise ValueError("Oppgi enten kwh_per_maaned eller timer.")
        return self


@app.post("/norgespris")
def kalkuler(k: Kalkyle, db: Db):
    timer = None
    if k.timer:
        timer = pd.Series([t.kwh for t in k.timer], index=pd.to_datetime(
            [t.tid for t in k.timer], utc=True).tz_convert(config.OSLO)).sort_index()
        if timer.index.duplicated().any():
            raise HTTPException(422, "Samme time finnes flere ganger i forbruksfilen.")
    return rens(norgespris.kalkuler(db, k.sone, k.bolig, k.mva, k.kontrafaktisk,
                                    k.kwh_per_maaned, timer))


@app.get("/norgespris/historikk")
def historikk(db: Db, sone: Sone, bolig: Literal["bolig", "fritidsbolig"] = "bolig",
              mva: bool = True):
    return rens(norgespris.historikk(db, sone, bolig, mva))


@app.get("/datakilder")
def datakilder(db: Db):
    d = db.sporr("""SELECT kilde, datasett, count(*) svar, max(hentet_utc) sist_hentet
                    FROM fetch_log GROUP BY kilde, datasett ORDER BY kilde, datasett""")
    d["sist_hentet"] = pd.to_datetime(d["sist_hentet"], utc=True)
    dekn = db.sporr("""SELECT sone, count(*) timer, sum((NOT komplett)::INT) ufullstendige,
                       min(time_utc) forste, max(time_utc) siste FROM price_hovedauksjon
                       GROUP BY sone ORDER BY sone""")
    for k in ("forste", "siste"):
        dekn[k] = pd.to_datetime(dekn[k]).dt.tz_localize("UTC")
    dekn["mangler"] = ((dekn["siste"] - dekn["forste"]) / pd.Timedelta(hours=1) + 1
                       - dekn["timer"]).astype(int)
    s = config.satser()
    return rens({"hentinger": d.to_dict("records"), "prisdekning": dekn.to_dict("records"),
                 "satser": {k: [{**x, "gyldig_fra": str(x["gyldig_fra"]),
                                 "gyldig_til": str(x["gyldig_til"])} for x in s[k]]
                            for k in ("norgespris", "stromstotte")}})
