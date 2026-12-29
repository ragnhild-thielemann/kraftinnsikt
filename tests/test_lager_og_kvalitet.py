import json

import pandas as pd
import pytest

from kraftinnsikt.ingest.kvalitet import dekning, forventede_timer
from kraftinnsikt.ingest.raw import Raalager
from kraftinnsikt.sources import norges_bank, nve
from kraftinnsikt.storage.db import Database


def tid(s):
    return pd.Timestamp(s, tz="Europe/Oslo")


def priser(verdier, minutter=15, start="2026-01-01T23:00Z"):
    return pd.DataFrame({
        "start_utc": pd.date_range(start, periods=len(verdier), freq=f"{minutter}min"),
        "opplosning_min": minutter, "verdi": verdier, "kvalitet": "observert", "sekvens": 0,
        "valuta": "EUR", "enhet": "MWH", "sone": "NO2"})


@pytest.fixture
def henting(tmp_path):
    return Raalager(tmp_path).lagre("test", "x", "http://x", {}, b"innhold")


@pytest.mark.parametrize("dag,neste,timer", [
    ("2026-03-29", "2026-03-30", 23), ("2026-06-01", "2026-06-02", 24),
    ("2026-10-25", "2026-10-26", 25)])
def test_dogn_ved_klokkestilling(dag, neste, timer):
    assert len(forventede_timer(tid(dag), tid(neste))) == timer


def test_timespris_og_ufullstendig_time(henting):
    db = Database(":memory:")
    db.lagre("price_da", priser([10, 20, 30, 40, 50, 60]), henting)
    t = db.sporr("SELECT * FROM price_hourly ORDER BY time_utc")
    assert t["pris_mwh"].tolist() == [25, 55] and t["komplett"].tolist() == [True, False]


def test_ny_henting_oppdaterer_uten_duplikater(henting):
    db = Database(":memory:")
    db.lagre("price_da", priser([1, 2]), henting)
    db.lagre("price_da", priser([1, 9]), henting)
    assert db.sporr("SELECT verdi FROM price_da ORDER BY start_utc")["verdi"].tolist() == [1, 9]


def test_dekning_teller_hull():
    d = priser([1.0] * 96).drop(index=[0, 1, 2, 3, 10])
    r = dekning(d, tid("2026-01-02"), tid("2026-01-03"))[0]
    assert (r["timer_mangler"], r["timer_ufullstendige"], r["timer_forventet"]) == (1, 1, 24)
    assert dekning(d.iloc[:0], tid("2026-01-02"), tid("2026-01-03"))[0]["status"] == "ingen data"


def test_sjekksum_avslorer_endret_fil(tmp_path, henting):
    lager = Raalager(tmp_path)
    assert lager.les(henting) == b"innhold"
    import gzip
    (tmp_path / "raw" / henting.filsti).write_bytes(gzip.compress(b"endret"))
    with pytest.raises(ValueError):
        lager.les(henting)


def test_nve_blander_ikke_elspot_og_vassdrag():
    rad = dict(dato_Id="2026-09-27", omrnr=1, iso_aar=2026, iso_uke=39, kapasitet_TWh=6.0,
               fylling_TWh=4.2)
    data = [dict(rad, omrType="EL", fyllingsgrad=0.7), dict(rad, omrType="VASS", fyllingsgrad=0.9)]
    d = nve.tolk(json.dumps(data).encode())
    assert d["fyllingsgrad"].tolist() == [0.7] and d["sone"].tolist() == ["NO1"]


def test_norges_bank():
    d = norges_bank.tolk(b"FREQ;TIME_PERIOD;OBS_VALUE\nB;2026-01-02;11.5\nB;2026-01-05;11,6\n")
    assert d["eur_nok"].tolist() == [11.5, 11.6]
