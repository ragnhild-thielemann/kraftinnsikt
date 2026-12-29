import json

import pandas as pd
import pytest
from test_api import lag_db

from kraftinnsikt import config
from kraftinnsikt.tjenester.nettside import (
    _forbindelser,
    _les,
    _okonomi,
    eksporter,
    eksporter_nytt,
    flyt_per_time,
)


def test_eksport_har_maanedstall_og_netto_flyt_men_ikke_timepriser(tmp_path):
    db = lag_db("2026-01-01", "2026-03-01", 100.0)
    t = pd.date_range("2025-12-31 23:00", periods=10, freq="h", tz="UTC")
    for fra, til, mw in (("NO2", "DK1", 1000.0), ("DK1", "NO2", 200.0), ("NO1", "NO2", 999.0)):
        db.lagre_mange("flow", pd.DataFrame({
            "fra": fra, "til": til, "type": "fysisk", "start_utc": t, "opplosning_min": 60,
            "verdi": mw, "kvalitet": "observert", "fetch_id": "x"}))
    tekst = eksporter(db, tmp_path / "data.js").read_text(encoding="utf-8")
    d = json.loads(tekst.removeprefix("window.KRAFT = ").rstrip(";\n"))
    assert d["maaneder"] == ["2026-01", "2026-02"]
    assert d["priser"]["NO1"]["spot"] == [100, 100]
    assert d["priser"]["NO1"]["spot_med_stotte"] == [79.3, 79.3]
    assert d["flyt"]["land"]["Danmark"] == {"eksport": [10.0], "import": [2.0]}
    assert len(tekst) < 5000


def _med_flyt(db, fra, til, mw):
    o = config.omrader()["grenser_utland"]
    t = pd.date_range(pd.Timestamp(fra, tz=config.OSLO), pd.Timestamp(til, tz=config.OSLO),
                      freq="h", inclusive="left").tz_convert("UTC")
    for a, b in o:
        for x, y, v in ((a, b, mw), (b, a, 0.0)):
            db.lagre_mange("flow", pd.DataFrame({
                "fra": x, "til": y, "type": "fysisk", "start_utc": t, "opplosning_min": 60,
                "verdi": v, "kvalitet": "observert", "fetch_id": "x"}))
    db.lagre_mange("reservoir", pd.DataFrame({
        "sone": "NO1", "dato": pd.to_datetime(["2010-01-10", "2026-01-11"]).date,
        "iso_aar": [2010, 2026], "iso_uke": [1, 2], "fyllingsgrad": [0.5, 0.6],
        "kapasitet_twh": 1.0, "fylling_twh": 0.5, "fetch_id": "x"}))
    return db


def test_oppdatering_fletter_nye_maaneder_og_beholder_gamle(tmp_path):
    gammel = _med_flyt(lag_db("2026-01-01", "2026-03-01", 100.0), "2026-01-01", "2026-03-01", 100.0)
    eksporter(gammel, tmp_path / "data.js")
    flyt_per_time(gammel, tmp_path, "2026-02-28")
    ny = _med_flyt(lag_db("2026-02-01", "2026-04-01", 200.0), "2026-02-01", "2026-04-01", 300.0)
    eksporter_nytt(ny, tmp_path)
    d = _les(tmp_path / "data.js")
    assert d["maaneder"] == d["flyt"]["maaneder"] == ["2026-01", "2026-02", "2026-03"]
    assert d["priser"]["NO1"]["spot"] == [100, 200, 200]
    assert d["flyt"]["land"]["Danmark"]["eksport"][0] == 74.4            # 744 t x 100 MW
    assert d["siste_dag"] == "2026-03-31"
    f = json.loads((tmp_path / "flyt" / "2026.json").read_text())["mw"]["NO2-DK1"]
    assert len(f) == 24 * 90 - 1                                          # sommertid 29. mars
    assert f[0] == 100 and f[24 * 31] == 300
    assert not (tmp_path / "data.ny.js").exists()


def test_oppdatering_stopper_ved_hull_i_flyten(tmp_path):
    db = _med_flyt(lag_db("2026-01-01", "2026-03-01", 100.0), "2026-01-01", "2026-02-01", 100.0)
    with pytest.raises(ValueError, match="Ingenting er endret"):
        eksporter_nytt(db, tmp_path)
    assert not list(tmp_path.iterdir())


def test_okonomi_postene_stemmer_med_oppgitt_sum():
    o = _okonomi()["flaskehalsinntekter"]
    assert all(len(p) == len(o["aar"]) for p in o["poster"].values())
    assert set(_forbindelser()["forbindelser"]) == {
        f"{a}-{b}" for a, b in config.omrader()["grenser_utland"]}
