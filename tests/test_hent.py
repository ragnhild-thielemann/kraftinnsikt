import threading

import pandas as pd
import pytest

from kraftinnsikt import cli
from kraftinnsikt.ingest.entsoe_xml import EntsoeFeil, tolk
from kraftinnsikt.ingest.raw import Raalager
from kraftinnsikt.storage.db import Database


class FalskKlient:
    def __init__(self, mappe, feil=None):
        self.lager, self.feil, self.kall, self.las = Raalager(mappe), feil, [], threading.Lock()

    def hent(self, navn, fra, start, slutt, til=None, bruk_cache=True):
        with self.las:
            self.kall.append((start, fra))
        if self.feil and self.feil[0] == fra:
            raise EntsoeFeil(self.feil[1])
        f = "%Y-%m-%dT%H:%MZ"
        a, b = start.tz_convert("UTC"), slutt.tz_convert("UTC")
        xml = (f"<D><TimeSeries><curveType>A03</curveType><Period><timeInterval><start>"
               f"{a.strftime(f)}</start><end>{b.strftime(f)}</end></timeInterval><resolution>PT60M"
               "</resolution><Point><position>1</position><price.amount>5</price.amount></Point>"
               "</Period></TimeSeries></D>").encode()
        return self.lager.lagre("entsoe", navn, "u", {"s": fra, "a": a}, xml), tolk(xml)


@pytest.fixture(autouse=True)
def uten_nett(monkeypatch):
    monkeypatch.setattr(cli, "_andre_kilder", lambda *a: [])


FRA, TIL = (pd.Timestamp(x, tz="Europe/Oslo") for x in ("2026-01-01", "2026-04-01"))


def test_parallell_henting_lagrer_alt_og_tar_nyeste_forst(tmp_path):
    db, k = Database(":memory:"), FalskKlient(tmp_path)
    assert cli.hent(k, db, FRA, TIL, ["pris"]) == 0
    r = db.sporr("SELECT sone, count(*) n, count(DISTINCT start_utc) u FROM price_da GROUP BY sone")
    assert len(r) == 16 and set(r["n"]) == set(r["u"]) == {90 * 24 - 1}   # sommertid i mars
    assert k.kall[0][0].month == 3


def test_enkeltfeil_stopper_ikke_resten_men_401_gjor(tmp_path):
    db = Database(":memory:")
    assert cli.hent(FalskKlient(tmp_path, ("GB", "HTTP 503")), db, FRA, TIL, ["pris"]) == 3
    assert db.sporr("SELECT count(DISTINCT sone) n FROM price_da")["n"][0] == 15
    with pytest.raises(EntsoeFeil):
        cli.hent(FalskKlient(tmp_path, ("NO1", "avvist (401)")), db, FRA, TIL, ["pris"])


def test_oppdatering_av_nettsiden_henter_to_maaneder_og_stopper_ved_feil(tmp_path, monkeypatch):
    def kurs(lager, start, slutt):
        assert str(start) == "2026-01-18"                    # to uker før første måned
        h = lager.lagre("norges_bank", "eur_nok", "u", {}, b"x")
        return h, pd.DataFrame({"dato": [pd.Timestamp(start).date()], "eur_nok": [10.0]})

    monkeypatch.setattr(cli.norges_bank, "hent", kurs)
    monkeypatch.setattr(cli, "eksporter_nytt", lambda db, mappe: kall.append(db.sporr(
        """SELECT (SELECT count(*) FROM price_hovedauksjon WHERE sone = 'NO2') p,
                  (SELECT count(*) FROM flow_hourly) f""").iloc[0].tolist()) or [])
    kall, naa = [], pd.Timestamp("2026-03-20 05:00", tz="Europe/Oslo")
    k = FalskKlient(tmp_path)
    assert cli.oppdater_nettside(k, tmp_path, naa) == 0
    timer = 24 * (28 + 18)                                   # 1. februar til og med 18. mars
    assert kall == [[timer, timer * 18]] and len(k.kall) == 2 * (5 + 18)
    assert cli.oppdater_nettside(FalskKlient(tmp_path, ("DK1", "HTTP 503")), tmp_path, naa) == 1
    assert len(kall) == 1
