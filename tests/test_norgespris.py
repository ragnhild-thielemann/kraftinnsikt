from datetime import date

import pandas as pd
import pytest

from kraftinnsikt.domain.norgespris import ManglerSats, beregn, sats


def timer(spot, kwh, start="2026-02-01"):
    t = pd.date_range(pd.Timestamp(start, tz="Europe/Oslo"), periods=len(spot), freq="h")
    return pd.DataFrame({"time_utc": t.tz_convert("UTC"), "spot_ore": spot, "kwh": kwh})


@pytest.mark.parametrize("spot,med_stotte", [(20, 20.0), (60, 60.0), (200, 89.3)])
def test_eksemplene_i_planen(spot, med_stotte):
    r = beregn(timer([spot], [100]), mva=False).iloc[0]      # 100 kWh gjør øre om til kroner
    assert r["kr_spot_med_stotte"] == pytest.approx(med_stotte)
    assert r["kr_norgespris"] == pytest.approx(40)


def test_mva():
    r = beregn(timer([200], [100])).iloc[0]
    assert r["kr_norgespris"] == pytest.approx(50)


def test_negativ_spotpris_gir_fortsatt_norgespris():
    r = beregn(timer([-10], [100]), mva=False).iloc[0]
    assert r["kr_norgespris"] == pytest.approx(40) and r["kr_spot_med_stotte"] == pytest.approx(-10)


def test_tak_deler_timen_og_resten_gaar_til_spot():
    r = beregn(timer([100, 100], [900, 300]), bolig="fritidsbolig", mva=False)
    assert r["kr_norgespris"].tolist() == pytest.approx([360, 100 * 0.4 + 200 * 1.0])
    assert r["kr_spot_med_stotte"].tolist() == r["kr_spot"].tolist()


def test_tak_nullstilles_ved_norsk_maanedsskifte():
    d = timer([100, 100], [1000, 1000], start="2026-02-28 23:00")
    r = beregn(d, bolig="fritidsbolig", mva=False)
    assert r["maaned"].tolist() == ["2026-02", "2026-03"]
    assert r["kr_norgespris"].tolist() == pytest.approx([400, 400])


def test_ny_sats_fra_nyttaar_norsk_tid():
    r = beregn(timer([100, 100], [100, 100], start="2026-12-31 23:00"), mva=False)
    assert r["kr_norgespris"].tolist() == pytest.approx([40, 45])
    assert r["kr_spot_med_stotte"].tolist() == pytest.approx([100 - 20.7, 100 - 18.9])


def test_uregistrerte_perioder_og_hull_avvises():
    with pytest.raises(ManglerSats):
        sats("norgespris", date(2025, 9, 30))
    with pytest.raises(ManglerSats):
        sats("stromstotte", date(2021, 11, 30))
    with pytest.raises(ValueError, match="gjennomsnittspris"):
        beregn(timer([50], [1], start="2022-02-01"), kontrafaktisk=True)
    with pytest.raises(ValueError):
        beregn(timer([None], [1]))
