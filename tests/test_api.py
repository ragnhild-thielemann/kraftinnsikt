import sys
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from kraftinnsikt import config
from kraftinnsikt.api.main import app, database
from kraftinnsikt.cli import oppdateringsperiode
from kraftinnsikt.storage.db import Database
from kraftinnsikt.tjenester import norgespris

sys.path.insert(0, str(Path(__file__).parents[1] / "app"))
from forbruksfil import les  # noqa: E402


def lag_db(fra, til, pris, kurs=10.0):
    db = Database(":memory:")
    t = pd.date_range(pd.Timestamp(fra, tz="Europe/Oslo"), pd.Timestamp(til, tz="Europe/Oslo"),
                      freq="h", inclusive="left").tz_convert("UTC")
    verdier = pris(t) if callable(pris) else pris
    db.lagre_mange("price_da", pd.concat([pd.DataFrame({
        "sone": z, "sekvens": 0, "valuta": "EUR", "enhet": "MWH", "start_utc": t,
        "opplosning_min": 60, "verdi": verdier, "kvalitet": "observert", "fetch_id": "x"})
        for z in config.omrader()["norske_soner"]]))
    db.lagre_mange("fx_rate", pd.DataFrame({
        "dato": [(t[0] - pd.Timedelta(days=3)).date()], "eur_nok": kurs, "fetch_id": "x"}))
    return db


def klient(db):
    app.dependency_overrides[database] = lambda: db
    return TestClient(app)


@pytest.fixture(autouse=True)
def rydd():
    yield
    app.dependency_overrides.clear()


def test_omregning_mva_og_dogn_med_25_timer():
    k = klient(lag_db("2026-10-24", "2026-10-27", 100.0))
    p = {"soner": ["NO1"], "fra": "2026-10-25", "til": "2026-10-25"}
    r = k.get("/priser", params={**p, "mva": False}).json()
    assert len(r["tid"]) == 25 and set(r["serier"]["NO1"]) == {100.0}   # 100 EUR/MWh x 10 = 100 øre
    assert set(k.get("/priser", params=p).json()["serier"]["NO1"]) == {125.0}


def test_manglende_timer_blir_null_og_telles():
    db = lag_db("2026-06-01", "2026-06-03", 50.0)
    db.con.execute("DELETE FROM price_da WHERE start_utc = TIMESTAMP '2026-06-01 10:00'")
    r = klient(db).get("/priser", params={"soner": "NO2", "fra": "2026-06-01",
                                          "til": "2026-06-01"}).json()
    assert r["timer_mangler"]["NO2"] == 1 and r["serier"]["NO2"][12] is None


def test_oversikt_finner_laveste_og_hoyeste_time():
    db = lag_db("2026-05-01", "2026-06-02",
                lambda t: t.tz_convert("Europe/Oslo").hour.astype(float).to_numpy())
    r = klient(db).get("/oversikt", params={"dag": "2026-06-01", "mva": False}).json()["soner"][0]
    assert (r["lavest"], r["hoyest"], r["snitt"]) == (0, 23, 11.5)
    assert r["hoyest_time"].startswith("2026-06-01T23:00") and r["mangler_7"] == 0


def test_kalkulator_hele_kjeden():
    k = klient(lag_db("2026-02-01", "2026-04-01", 200.0))
    r = k.post("/norgespris", json={"sone": "NO1", "mva": False,
                                    "kwh_per_maaned": {"2026-02": 1000, "2026-03": 6000}}).json()
    feb, mars = r["maaneder"]
    assert feb["kr_spot_med_stotte"] == pytest.approx(893, abs=.01)
    assert feb["kr_norgespris"] == pytest.approx(400, abs=.01)
    # Mars: 5 000 kWh under taket og 1 000 kWh til full spotpris
    assert mars["kr_norgespris"] == pytest.approx(5000 * .4 + 1000 * 2, abs=.01)
    assert mars["kr_spot_med_stotte"] == pytest.approx(5000 * .893 + 1000 * 2, abs=.01)
    assert r["sammendrag"]["timer_over"] == 28 * 24 + 31 * 24 - 1


def test_stotte_etter_maanedssnitt_for_2022():
    # Halvparten av timene koster 0 og halvparten 200 øre. Snittet er 100, og støtten 80 % av 30.
    db = lag_db("2022-02-01", "2022-03-01", lambda t: [0.0, 200.0] * (len(t) // 2))
    r = norgespris.kalkuler(db, "NO1", "bolig", False, True, {"2022-02": 672})
    s = r["sammendrag"]
    assert s["kr_spot"] == pytest.approx(672)
    assert s["kr_spot_med_stotte"] == pytest.approx(672 - 672 * .24)
    assert r["kontrafaktisk"] and r["satser"][0]["antatt"]


def test_kontrafaktisk_maa_velges():
    k = klient(lag_db("2025-09-01", "2025-10-01", 100.0))
    sporring = {"sone": "NO1", "kwh_per_maaned": {"2025-09": 100}}
    assert k.post("/norgespris", json=sporring).status_code == 422
    assert k.post("/norgespris", json={**sporring, "kontrafaktisk": True}).status_code == 200


def test_historikk_skiller_tenkt_fra_faktisk():
    h = klient(lag_db("2025-09-01", "2025-11-01", 100.0)).get(
        "/norgespris/historikk", params={"sone": "NO1", "mva": False}).json()
    assert [x["kontrafaktisk"] for x in h] == [True, False]
    assert h[1]["spot_med_stotte"] == pytest.approx(100 - .9 * 25)


def test_eget_timesforbruk_og_timer_uten_pris():
    k = klient(lag_db("2026-02-01", "2026-02-03", 100.0))
    timer = [{"tid": f"2026-02-0{d}T12:00:00+01:00", "kwh": 10} for d in (1, 2, 5)]
    r = k.post("/norgespris", json={"sone": "NO1", "mva": False, "timer": timer}).json()
    assert r["sammendrag"]["kwh"] == 20 and r["sammendrag"]["timer_uten_data"] == 1


def test_forbruksfil_med_norsk_format_og_vintertid():
    fil = "Fra;Til;KWH 60 Forbruk\n" + "".join(
        f"{d};x;1,5\n" for d in ["25.10.2026 01:00", "25.10.2026 02:00", "25.10.2026 02:00",
                                 "25.10.2026 03:00"])
    d = les(fil.encode())
    assert d["kwh"].tolist() == [1.5] * 4 and d["tid"].dt.tz_convert("UTC").dt.hour.tolist() == [
        23, 0, 1, 2]
    with pytest.raises(ValueError, match="kolonnene"):
        les(b"a;b\n1;2\n")


def test_oppdatering_dekker_hull_siden_siste_prisdag():
    db = lag_db("2026-06-01", "2026-06-11", 1.0)
    a, b = oppdateringsperiode(db, pd.Timestamp("2026-06-20 09:00", tz="Europe/Oslo"))
    assert (str(a.date()), str(b.date())) == ("2026-06-03", "2026-06-22")
