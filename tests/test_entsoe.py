import pandas as pd
import pytest
import requests

from kraftinnsikt.ingest.entsoe_xml import EntsoeFeil, tolk
from kraftinnsikt.ingest.raw import Raalager
from kraftinnsikt.sources.entsoe import DATASETT, EntsoeKlient, maaneder

NOKKEL = "hemmelig-nokkel-123"


def dokument(punkter, kurve="A03", opplosning="PT60M", start="2026-01-01T23:00Z",
             slutt="2026-01-02T03:00Z", ekstra="", felt="price.amount"):
    pkt = "".join(f"<Point><position>{p}</position><{felt}>{v}</{felt}></Point>"
                  for p, v in punkter)
    return f"""<?xml version="1.0"?><Publication_MarketDocument xmlns="urn:x"><TimeSeries>
      {ekstra}<curveType>{kurve}</curveType><Period><timeInterval><start>{start}</start>
      <end>{slutt}</end></timeInterval><resolution>{opplosning}</resolution>{pkt}</Period>
      </TimeSeries></Publication_MarketDocument>""".encode()


def kvittering(tekst):
    return f"""<Acknowledgement_MarketDocument xmlns="urn:y"><Reason><code>999</code>
      <text>{tekst}</text></Reason></Acknowledgement_MarketDocument>""".encode()


def test_a03_fyller_like_verdier_og_merker_dem():
    d = tolk(dokument([(1, 10), (3, 30)]))
    assert d["verdi"].tolist() == [10, 10, 30, 30]
    assert d["kvalitet"].tolist() == ["observert", "gjentatt_a03", "observert", "gjentatt_a03"]
    assert d["start_utc"].iloc[0] == pd.Timestamp("2026-01-01T23:00Z")


def test_a01_lar_hull_staa():
    d = tolk(dokument([(1, 10), (3, 30)], kurve="A01"))
    assert d["verdi"].tolist() == [10, 30]


def test_a03_uten_forste_posisjon_gjettes_ikke():
    assert len(tolk(dokument([(3, 30)]))) == 2


def test_sekvens_valuta_og_negativ_pris():
    ekstra = ("<currency_Unit.name>EUR</currency_Unit.name><price_Measure_Unit.name>MWH"
              "</price_Measure_Unit.name><classificationSequence_AttributeInstanceComponent."
              "position>2</classificationSequence_AttributeInstanceComponent.position>")
    d = tolk(dokument([(1, -5.5)], ekstra=ekstra))
    assert (d["sekvens"].iloc[0], d["valuta"].iloc[0], d["verdi"].iloc[0]) == (2, "EUR", -5.5)


def test_pumping_skilles_fra_produksjon():
    inn = "<inBiddingZone_Domain.mRID>X</inBiddingZone_Domain.mRID>"
    ut = "<outBiddingZone_Domain.mRID>X</outBiddingZone_Domain.mRID>"
    psr = "<MktPSRType><psrType>B10</psrType></MktPSRType>"
    assert tolk(dokument([(1, 5)], ekstra=inn + psr, felt="quantity"))["retning"][0] == "produksjon"
    d = tolk(dokument([(1, 5)], ekstra=ut + psr, felt="quantity"))
    assert (d["retning"][0], d["psr_type"][0]) == ("forbruk", "B10")


def test_ingen_data_er_tom_tabell_mens_andre_feil_varsles():
    assert tolk(kvittering("No matching data found for Data item X")).empty
    with pytest.raises(EntsoeFeil):
        tolk(kvittering("Delivered time interval is not valid"))


class FalskOkt:
    def __init__(self, svar):
        self.svar, self.kall = list(svar), []

    def get(self, url, params, timeout):
        self.kall.append(params)
        s = self.svar.pop(0)
        if isinstance(s, Exception):
            raise s
        r = requests.Response()
        r.status_code, r._content = s
        return r


UKE = (pd.Timestamp("2026-01-02", tz="Europe/Oslo"), pd.Timestamp("2026-01-03", tz="Europe/Oslo"))


def test_cache_gir_ett_kall_og_nokkelen_lagres_aldri(tmp_path):
    okt = FalskOkt([(200, dokument([(1, 10)]))])
    k = EntsoeKlient(NOKKEL, Raalager(tmp_path), okt, pause=0)
    h1, d1 = k.hent("pris", "NO2", *UKE)
    h2, d2 = k.hent("pris", "NO2", *UKE)
    assert len(okt.kall) == 1 and h1 == h2
    pd.testing.assert_frame_equal(d1, d2)
    assert okt.kall[0]["periodStart"] == "202601012300"
    for fil in tmp_path.rglob("*.json"):
        assert NOKKEL not in fil.read_text(encoding="utf-8")


def test_nytt_forsok_og_skjult_nokkel_i_feil(tmp_path):
    feil = requests.ConnectionError(f"feil mot https://x?securityToken={NOKKEL}")
    k = EntsoeKlient(NOKKEL, Raalager(tmp_path), FalskOkt([feil, (503, b""), (200, dokument([(1, 1)]))]), 0)
    assert len(k.hent("pris", "NO1", *UKE)[1]) == 4
    k = EntsoeKlient(NOKKEL, Raalager(tmp_path / "b"), FalskOkt([feil] * 4), 0)
    with pytest.raises(EntsoeFeil) as e:
        k.hent("pris", "NO1", *UKE)
    assert NOKKEL not in str(e.value)


def test_avvist_nokkel_gir_tydelig_feil(tmp_path):
    k = EntsoeKlient(NOKKEL, Raalager(tmp_path), FalskOkt([(401, b"")]), 0)
    with pytest.raises(EntsoeFeil, match="401"):
        k.hent("pris", "NO1", *UKE)


def test_flytretning_fra_er_out_domain(tmp_path):
    okt = FalskOkt([(200, kvittering("No matching data found"))])
    EntsoeKlient(NOKKEL, Raalager(tmp_path), okt, 0).hent("flyt_fysisk", "NO2", *UKE, til="DK1")
    assert okt.kall[0]["out_Domain"] == "10YNO-2--------T"
    assert okt.kall[0]["in_Domain"] == "10YDK-1--------W"
    assert DATASETT["flyt_fysisk"].type == "fysisk"


def test_maaneder_dekker_perioden_uten_overlapp():
    a, b = pd.Timestamp("2025-01-15", tz="Europe/Oslo"), pd.Timestamp("2025-04-02", tz="Europe/Oslo")
    m = list(maaneder(a, b))
    assert m[0][0] == a and m[-1][1] == b and len(m) == 4
    assert all(x[1] == y[0] for x, y in zip(m, m[1:]))
