"""DuckDB-lager. All databasetilgang går gjennom denne modulen."""

from __future__ import annotations

import time
from dataclasses import asdict
from pathlib import Path

import duckdb
import pandas as pd

from kraftinnsikt import config
from kraftinnsikt.ingest.raw import Henting

_hoved = dict(config.omrader()["hovedauksjon"])
_standard = _hoved.pop("standard")
_HOVED = ("CASE sone " + " ".join(f"WHEN '{z}' THEN {n}" for z, n in _hoved.items())
          + f" ELSE {_standard} END")

_OBS = """start_utc TIMESTAMP, opplosning_min INTEGER, verdi DOUBLE NOT NULL,
          kvalitet VARCHAR NOT NULL, fetch_id VARCHAR NOT NULL"""

SKJEMA = f"""
CREATE TABLE IF NOT EXISTS fetch_log (
  fetch_id VARCHAR PRIMARY KEY, kilde VARCHAR, datasett VARCHAR, url VARCHAR,
  parametere VARCHAR, hentet_utc VARCHAR, http_status INTEGER, sha256 VARCHAR, filsti VARCHAR);
CREATE TABLE IF NOT EXISTS price_da (
  sone VARCHAR, sekvens INTEGER, valuta VARCHAR, enhet VARCHAR, {_OBS},
  PRIMARY KEY (sone, sekvens, opplosning_min, start_utc));
CREATE TABLE IF NOT EXISTS flow (
  fra VARCHAR, til VARCHAR, type VARCHAR, {_OBS},
  PRIMARY KEY (fra, til, type, opplosning_min, start_utc));
CREATE TABLE IF NOT EXISTS capacity (
  fra VARCHAR, til VARCHAR, type VARCHAR, {_OBS},
  PRIMARY KEY (fra, til, type, opplosning_min, start_utc));
CREATE TABLE IF NOT EXISTS load (
  sone VARCHAR, type VARCHAR, {_OBS},
  PRIMARY KEY (sone, type, opplosning_min, start_utc));
CREATE TABLE IF NOT EXISTS generation (
  sone VARCHAR, type VARCHAR, psr_type VARCHAR, retning VARCHAR, {_OBS},
  PRIMARY KEY (sone, type, psr_type, retning, opplosning_min, start_utc));
CREATE TABLE IF NOT EXISTS reservoir (
  sone VARCHAR, dato DATE, iso_aar INTEGER, iso_uke INTEGER, fyllingsgrad DOUBLE,
  kapasitet_twh DOUBLE, fylling_twh DOUBLE, fetch_id VARCHAR, PRIMARY KEY (sone, dato));
CREATE TABLE IF NOT EXISTS fx_rate (
  dato DATE PRIMARY KEY, eur_nok DOUBLE, fetch_id VARCHAR);

-- Timespris er snittet av observasjonene i timen. 'komplett' er usann ved manglende kvarter.
CREATE OR REPLACE VIEW price_hourly AS
SELECT sone, sekvens, opplosning_min, valuta, date_trunc('hour', start_utc) AS time_utc,
       avg(verdi) AS pris_mwh, count(*) AS antall,
       sum(opplosning_min) = 60 AS komplett
FROM price_da WHERE opplosning_min <= 60
GROUP BY sone, sekvens, opplosning_min, valuta, date_trunc('hour', start_utc);

-- Bare den felles europeiske auksjonen. Bruk denne ved sammenligning mellom land.
CREATE OR REPLACE VIEW price_hovedauksjon AS
SELECT sone, time_utc, pris_mwh, valuta, komplett FROM price_hourly
WHERE sekvens = {_HOVED};

-- Positiv verdi er flyt fra 'fra' til 'til'. MW som timesnitt er lik MWh.
CREATE OR REPLACE VIEW flow_hourly AS
SELECT fra, til, type, date_trunc('hour', start_utc) AS time_utc, avg(verdi) AS mw,
       sum(opplosning_min) = 60 AS komplett
FROM flow WHERE opplosning_min <= 60
GROUP BY fra, til, type, date_trunc('hour', start_utc);
"""


class DatabaseOpptatt(RuntimeError):
    """En annen prosess skriver til databasen."""


def _koble_til(sti: str, skrivebeskyttet: bool, vent_sekunder: float):
    slutt = time.monotonic() + vent_sekunder
    while True:
        try:
            return duckdb.connect(sti, read_only=skrivebeskyttet)
        except duckdb.IOException as e:
            tekst = str(e).lower()
            if not any(x in tekst for x in ("lock", "used by another", "brukes av en annen")):
                raise
            if time.monotonic() > slutt:
                raise DatabaseOpptatt("Databasen er i bruk av en annen prosess.") from e
            time.sleep(0.25)


class Database:
    def __init__(self, sti: Path | str, skrivebeskyttet: bool = False,
                 vent_sekunder: float = 15):
        if str(sti) != ":memory:":
            Path(sti).parent.mkdir(parents=True, exist_ok=True)
        self.con = _koble_til(str(sti), skrivebeskyttet, vent_sekunder)
        if not skrivebeskyttet:
            self.con.execute(SKJEMA)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.lukk()

    def lukk(self):
        self.con.close()

    def lagre(self, tabell: str, data: pd.DataFrame, henting: Henting) -> int:
        """Setter inn eller oppdaterer. Hele innsettingen lykkes, eller ingenting lagres."""
        kolonner = [r[0] for r in self.con.execute(f"DESCRIBE {tabell}").fetchall()]
        data = data.assign(fetch_id=henting.fetch_id)
        if "start_utc" in data and len(data):
            data["start_utc"] = pd.to_datetime(data["start_utc"], utc=True).dt.tz_localize(None)
        mangler = set(kolonner) - set(data.columns)
        if mangler:
            raise ValueError(f"Mangler kolonner i {tabell}: {sorted(mangler)}")
        self.con.execute("BEGIN")
        try:
            logg = asdict(henting)
            self.con.execute(
                f"INSERT OR IGNORE INTO fetch_log ({', '.join(logg)}) "
                f"VALUES ({', '.join('?' * len(logg))})", list(logg.values()))
            if len(data):
                self.con.register("_inn", data[kolonner])
                self.con.execute(f"INSERT OR REPLACE INTO {tabell} SELECT * FROM _inn")
                self.con.unregister("_inn")
            self.con.execute("COMMIT")
        except Exception:
            self.con.execute("ROLLBACK")
            raise
        return len(data)

    def lagre_mange(self, tabell: str, data: pd.DataFrame) -> int:
        """Rask innsetting av data som allerede er uten duplikater og har fetch_id."""
        kolonner = [r[0] for r in self.con.execute(f"DESCRIBE {tabell}").fetchall()]
        if "start_utc" in data:
            data = data.assign(start_utc=pd.to_datetime(data["start_utc"], utc=True)
                               .dt.tz_localize(None))
        self.con.register("_inn", data[kolonner])
        self.con.execute(f"INSERT OR REPLACE INTO {tabell} SELECT * FROM _inn")
        self.con.unregister("_inn")
        return len(data)

    def sporr(self, sql: str, parametere=None) -> pd.DataFrame:
        return self.con.execute(sql, parametere or []).df()
