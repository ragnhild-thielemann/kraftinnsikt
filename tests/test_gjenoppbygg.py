import json

from test_entsoe import dokument

from kraftinnsikt import config
from kraftinnsikt.ingest.raw import Raalager
from kraftinnsikt.sources.entsoe import DATASETT, URL
from kraftinnsikt.storage.db import Database
from kraftinnsikt.storage.gjenoppbygg import gjenoppbygg


def pris_xml(verdi, sekvens=None):
    navn = "classificationSequence_AttributeInstanceComponent.position"
    ekstra = f"<{navn}>{sekvens}</{navn}>" if sekvens else ""
    return dokument([(1, verdi)], ekstra=ekstra)


def lagre(lager, sone, xml, start="202601012300"):
    p = {**DATASETT["pris"].parametere, "in_Domain": config.eic(sone),
         "out_Domain": config.eic(sone), "periodStart": start}
    lager.lagre("entsoe", "pris", URL, p, xml)


def test_nyeste_henting_vinner_og_resultatet_er_likt_hver_gang(tmp_path):
    lager = Raalager(tmp_path)
    lagre(lager, "NO2", pris_xml(10))
    lagre(lager, "NO2", pris_xml(20))
    svar = []
    for _ in range(2):
        db = Database(":memory:")
        assert gjenoppbygg(lager, db) == 2
        svar.append(db.sporr("SELECT * FROM price_da ORDER BY start_utc"))
    assert svar[0]["verdi"].tolist() == [20] * 4
    assert svar[0].equals(svar[1])
    logg = db.sporr("SELECT parametere FROM fetch_log")["parametere"]
    assert all("securityToken" not in json.loads(x) for x in logg)


def test_hovedauksjon_velger_riktig_tysk_sekvens(tmp_path):
    lager = Raalager(tmp_path)
    lagre(lager, "DE_LU", pris_xml(100, 1))
    lagre(lager, "DE_LU", pris_xml(55, 2), start="202601012301")
    lagre(lager, "DK1", pris_xml(100))
    db = Database(":memory:")
    gjenoppbygg(lager, db)
    d = db.sporr("SELECT DISTINCT sone, pris_mwh FROM price_hovedauksjon ORDER BY sone")
    assert d["pris_mwh"].tolist() == [100, 100]
