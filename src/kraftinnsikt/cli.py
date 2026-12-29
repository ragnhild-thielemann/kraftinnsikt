"""Kommandolinje: datatest og henting."""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

from kraftinnsikt import config
from kraftinnsikt.ingest.entsoe_xml import EntsoeFeil
from kraftinnsikt.ingest.kvalitet import dekning
from kraftinnsikt.ingest.raw import Raalager
from kraftinnsikt.sources import norges_bank, nve
from kraftinnsikt.sources.entsoe import DATASETT, EntsoeKlient, maaneder
from kraftinnsikt.storage.db import Database, DatabaseOpptatt
from kraftinnsikt.storage.gjenoppbygg import gjenoppbygg
from kraftinnsikt.tjenester.nettside import eksporter_alt, eksporter_nytt
from kraftinnsikt.tjenester.priser import dekning as dekning_priser

API_PORT, APP_PORT = 8765, 8501


def _tid(tekst) -> pd.Timestamp:
    return pd.Timestamp(tekst).tz_localize(config.OSLO)


def oppgaver(navn_liste):
    """Alle kombinasjoner av datasett og sone eller grense (begge retninger)."""
    o = config.omrader()
    for navn in navn_liste:
        if DATASETT[navn].grense:
            for a, b in o["grenser_utland"] + o["grenser_innenlands"]:
                yield navn, a, b
                yield navn, b, a
        else:
            for sone in o["soner"] if navn == "pris" else o["norske_soner"]:
                yield navn, sone, None


def klargjor(tabell, d, fra, til):
    felter = {"fra": fra, "til": til} if d.grense else {"sone": fra}
    return tabell.assign(type=d.type, **felter)


def _andre_kilder(db, lager, start, slutt) -> list[dict]:
    rader = []
    for navn, tabell, hent in [
        ("magasin (NVE)", "reservoir", lambda: nve.hent(lager)),
        ("EUR/NOK (Norges Bank)", "fx_rate",
         lambda: norges_bank.hent(lager, start.date(), slutt.date())),
    ]:
        try:
            henting, data = hent()
            db.lagre(tabell, data, henting)
            rader.append({"datasett": navn, "status": "ok", "rader": len(data)})
        except Exception as e:  # rapporteres, stopper ikke resten
            rader.append({"datasett": navn, "status": f"feil: {e}"})
    return rader


def datatest(klient, db) -> pd.DataFrame:
    """Henter korte perioder for alle datasett og måler hva som faktisk finnes."""
    mandag = (pd.Timestamp.now(tz=config.OSLO).tz_localize(None).normalize())
    mandag -= pd.Timedelta(days=mandag.weekday() + 7)
    uker = [
        ("sep. 2023, mange hull i R-data", _tid("2023-09-04"), ["pris"]),
        ("sep. 2024, før flytbasert kobling", _tid("2024-09-02"), list(DATASETT)),
        ("siste hele uke", mandag.tz_localize(config.OSLO), list(DATASETT)),
    ]
    rapport = []
    for merke, start, navn_liste in uker:
        slutt = (start.tz_localize(None) + pd.Timedelta(days=7)).tz_localize(config.OSLO)
        for navn, fra, til in oppgaver(navn_liste):
            d = DATASETT[navn]
            hode = {"periode": merke, "datasett": navn, "fra": fra, "til": til or ""}
            print(f"{merke}: {navn} {fra}{' -> ' + til if til else ''}", flush=True)
            try:
                henting, tabell = klient.hent(navn, fra, start, slutt, til)
                db.lagre(d.tabell, klargjor(tabell, d, fra, til), henting)
                rapport += [{**hode, **r} for r in dekning(tabell, start, slutt)]
            except EntsoeFeil as e:
                if "401" in str(e):
                    raise
                rapport.append({**hode, "status": f"feil: {e}"})
    return pd.DataFrame(rapport + _andre_kilder(db, klient.lager, start, slutt))


def hent(klient, db, start, slutt, navn_liste, arbeidere=4, jobber=None) -> int:
    """Henter måned for måned, nyeste først, slik at ferske data kan brukes tidlig.

    API-kallene går parallelt, mens databasen bare skrives fra hovedtråden.
    De siste 14 dagene hentes på nytt fordi tall revideres.
    """
    fersk = pd.Timestamp.now(tz=config.OSLO) - pd.Timedelta(days=14)
    jobber = [(a, b, *o) for a, b in reversed(list(maaneder(start, slutt)))
              for o in (jobber or oppgaver(navn_liste))]
    feil = ferdig = 0
    with ThreadPoolExecutor(arbeidere) as tråder:
        ventende = {
            tråder.submit(klient.hent, navn, fra, a, b, til, b < fersk): (a, navn, fra, til)
            for a, b, navn, fra, til in jobber
        }
        for f in as_completed(list(ventende)):
            a, navn, fra, til = ventende.pop(f)      # frigjør minne fortløpende
            merke = f"{a:%Y-%m} {navn} {fra}{' -> ' + til if til else ''}"
            ferdig += 1
            try:
                henting, tabell = f.result()
                d = DATASETT[navn]
                antall = db.lagre(d.tabell, klargjor(tabell, d, fra, til), henting)
                print(f"[{ferdig}/{len(jobber)}] {merke}: {antall} rader", flush=True)
            except EntsoeFeil as e:
                if "401" in str(e):
                    tråder.shutdown(wait=False, cancel_futures=True)
                    raise
                feil += 1
                print(f"[{ferdig}/{len(jobber)}] FEIL {merke}: {e}", file=sys.stderr, flush=True)
    for r in _andre_kilder(db, klient.lager, start, slutt):
        print(r)
        feil += r["status"] != "ok"
    return feil


def oppdateringsperiode(db, naa: pd.Timestamp):
    """Fra sju dager før siste prisdag, høyst i dag, til og med i morgen."""
    _, siste = dekning_priser(db)
    i_dag = naa.tz_localize(None).normalize()
    fra = min(i_dag, pd.Timestamp(siste) if siste else i_dag) - pd.Timedelta(days=7)
    return fra.tz_localize(config.OSLO), (i_dag + pd.Timedelta(days=2)).tz_localize(config.OSLO)


def oppdater_nettside(klient, mappe: Path, naa: pd.Timestamp) -> int:
    """Henter forrige og denne måneden til en midlertidig database og oppdaterer filene.

    Siste dag er i forgårs, slik at målt flyt er ferdig publisert. Feiler en henting, blir
    filene stående uendret.
    """
    slutt = naa.tz_localize(None).normalize() - pd.Timedelta(days=1)
    start = (slutt - pd.Timedelta(days=1)).replace(day=1) - pd.DateOffset(months=1)
    a, b = (t.tz_localize(config.OSLO) for t in (start, slutt))
    with Database(":memory:") as db:
        o = config.omrader()
        jobber = [("pris", z, None) for z in o["norske_soner"]]
        jobber += [("flyt_fysisk", *g) for x, y in o["grenser_utland"] for g in ((x, y), (y, x))]
        feil = hent(klient, db, a, b, None, jobber=jobber)
        # Kursen før månedsskiftet trengs når måneden starter med helg eller helligdag.
        henting, kurs = norges_bank.hent(klient.lager, (start - pd.Timedelta(days=14)).date(),
                                         slutt.date())
        db.lagre("fx_rate", kurs, henting)
        if feil:
            print("Hentingen var ikke fullstendig. Nettsiden er ikke endret.", file=sys.stderr)
            return 1
        for fil in eksporter_nytt(db, mappe):
            print(f"Oppdaterte {fil}")
    return 0


def _vent_paa_port(port: int, prosess, sekunder: int = 60) -> bool:
    slutt = time.monotonic() + sekunder
    while time.monotonic() < slutt and prosess.poll() is None:
        with socket.socket() as s:
            s.settimeout(1)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return prosess.poll() is None
        time.sleep(0.3)
    return False


def start_app() -> int:
    """Starter API og grensesnitt. Begge stoppes med Ctrl+C."""
    miljo = {**os.environ, "KRAFTINNSIKT_API": f"http://127.0.0.1:{API_PORT}"}
    api = subprocess.Popen([sys.executable, "-m", "uvicorn", "kraftinnsikt.api.main:app",
                            "--host", "127.0.0.1", "--port", str(API_PORT),
                            "--log-level", "warning"], env=miljo, cwd=config.ROT)
    app = None
    try:
        if not _vent_paa_port(API_PORT, api):
            print("API-et startet ikke. Se feilmeldingen over.", file=sys.stderr)
            return 1
        app = subprocess.Popen([sys.executable, "-m", "streamlit", "run",
                                str(config.ROT / "app" / "app.py")], env=miljo, cwd=config.ROT)
        if _vent_paa_port(APP_PORT, app):
            print(f"Appen kjører på http://127.0.0.1:{APP_PORT}. Stopp med Ctrl+C.", flush=True)
            webbrowser.open(f"http://127.0.0.1:{APP_PORT}")
        return app.wait()
    except KeyboardInterrupt:
        return 0
    finally:
        for prosess in filter(None, (app, api)):
            prosess.terminate()


def _uten_nokkel(a) -> int:
    """Kommandoer som ikke bruker ENTSO-E-nøkkelen."""
    lager = Raalager(config.datamappe())
    if a.kommando == "kilder":
        i_dag = pd.Timestamp.now(tz=config.OSLO).date()
        for navn, hent_kilde in [("EUR/NOK", lambda: norges_bank.hent(lager, a.fra, i_dag)),
                                 ("magasin", lambda: nve.hent(lager))]:
            print(f"{navn}: {len(hent_kilde()[1])} rader")
        return 0
    if a.kommando == "nettside":
        with Database(config.datamappe() / a.database, skrivebeskyttet=True) as db:
            for fil in eksporter_alt(db, Path(a.ut)):
                print(f"Skrev {fil}")
        return 0
    sti = config.datamappe() / (a.ut if a.kommando == "gjenoppbygg" else a.database)
    if a.kommando == "gjenoppbygg":
        sti.unlink(missing_ok=True)
        db = Database(sti)
        print(f"{gjenoppbygg(lager, db)} API-svar lagret i {sti}")
    else:
        from kraftinnsikt.stats.forste_analyse import kjor

        db = Database(sti, skrivebeskyttet=True)
        print(f"Rapport: {kjor(db, config.ROT / 'docs' / 'forste-analyse')}")
    db.lukk()
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="kraftinnsikt")
    sub = p.add_subparsers(dest="kommando", required=True)
    sub.add_parser("datatest", help="undersøk hva ENTSO-E faktisk leverer")
    h = sub.add_parser("hent", help="hent og lagre en periode")
    h.add_argument("--fra", required=True, help="første dag, ÅÅÅÅ-MM-DD")
    h.add_argument("--til", required=True, help="dagen etter siste dag, ÅÅÅÅ-MM-DD")
    h.add_argument("--datasett", nargs="+", choices=list(DATASETT), default=list(DATASETT))
    o = sub.add_parser("oppdater", help="hent siste uke og morgendagens priser")
    o.add_argument("--datasett", nargs="+", choices=list(DATASETT), default=["pris"])
    t = sub.add_parser("start", help="oppdater prisene og åpne appen i nettleseren")
    t.add_argument("--uten-oppdatering", action="store_true")
    k = sub.add_parser("kilder", help="hent valutakurs og magasinfylling til rålageret")
    k.add_argument("--fra", default="2020-01-01")
    g = sub.add_parser("gjenoppbygg", help="bygg en database fra rålageret uten API-kall")
    g.add_argument("--ut", default="analyse.duckdb", help="filnavn i datamappen")
    n = sub.add_parser("analyse", help="lag første analyse fra en gjenoppbygd database")
    n.add_argument("--database", default="analyse.duckdb")
    w = sub.add_parser("nettside", help="lag alle datafilene til den offentlige nettsiden")
    w.add_argument("--ut", required=True, help="mappe, for eksempel nettside/kraftinnsikt")
    w.add_argument("--database", default="kraftinnsikt.duckdb")
    y = sub.add_parser("nettside-oppdater", help="hent siste måneder og flett dem inn i nettsiden")
    y.add_argument("--ut", required=True, help="mappen med datafilene")
    a = p.parse_args(argv)
    if a.kommando in ("kilder", "gjenoppbygg", "analyse", "nettside"):
        return _uten_nokkel(a)

    if a.kommando == "start":
        if not a.uten_oppdatering and main(["oppdater"]):
            print("Oppdateringen var ikke fullstendig. Appen starter med det som finnes.")
        return start_app()

    try:
        klient = EntsoeKlient(config.api_nokkel(), Raalager(config.datamappe()))
    except config.ManglerNokkel as e:
        print(e, file=sys.stderr)
        return 2
    if a.kommando == "nettside-oppdater":
        return oppdater_nettside(klient, Path(a.ut), pd.Timestamp.now(tz=config.OSLO))
    navn = "datatest.duckdb" if a.kommando == "datatest" else "kraftinnsikt.duckdb"
    try:
        db = Database(config.datamappe() / navn)
    except DatabaseOpptatt as e:
        print(f"{e} Vent til den andre jobben er ferdig.", file=sys.stderr)
        return 1
    try:
        if a.kommando == "oppdater":
            start, slutt = oppdateringsperiode(db, pd.Timestamp.now(tz=config.OSLO))
            return 1 if hent(klient, db, start, slutt, a.datasett) else 0
        if a.kommando == "hent":
            return 1 if hent(klient, db, _tid(a.fra), _tid(a.til), a.datasett) else 0
        rapport = datatest(klient, db)
        sti = config.datamappe() / "rapporter" / "datatest.csv"
        sti.parent.mkdir(parents=True, exist_ok=True)
        rapport.to_csv(sti, index=False, encoding="utf-8-sig")
        kort = rapport.assign(status=rapport["status"].str.split(":").str[0])
        print("\n", kort.groupby(["datasett", "status"]).size().to_string())
        print(f"\nHele rapporten: {sti}")
        return 0
    except EntsoeFeil as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        db.lukk()


if __name__ == "__main__":
    raise SystemExit(main())
