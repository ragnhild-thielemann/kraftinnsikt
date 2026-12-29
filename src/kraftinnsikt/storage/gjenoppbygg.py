"""Bygger databasen på nytt fra rålageret, uten API-kall."""

from __future__ import annotations

import json
import sys

import pandas as pd

from kraftinnsikt import config
from kraftinnsikt.ingest.entsoe_xml import tolk
from kraftinnsikt.ingest.raw import Henting, Raalager
from kraftinnsikt.sources import norges_bank, nve
from kraftinnsikt.sources.entsoe import DATASETT
from kraftinnsikt.storage.db import Database

NOKLER = {
    "price_da": ["sone", "sekvens", "opplosning_min", "start_utc"],
    "flow": ["fra", "til", "type", "opplosning_min", "start_utc"],
    "capacity": ["fra", "til", "type", "opplosning_min", "start_utc"],
    "load": ["sone", "type", "opplosning_min", "start_utc"],
    "generation": ["sone", "type", "psr_type", "retning", "opplosning_min", "start_utc"],
    "reservoir": ["sone", "dato"],
    "fx_rate": ["dato"],
}


def _entsoe_rader(h: Henting, innhold: bytes) -> tuple[str, pd.DataFrame]:
    d, p = DATASETT[h.datasett], json.loads(h.parametere)
    sone = {kode: navn for navn, kode in config.omrader()["soner"].items()}
    if d.grense:
        felter = {"fra": sone[p["out_Domain"]], "til": sone[p["in_Domain"]]}
    else:
        felter = {"sone": sone[p.get("in_Domain") or p["outBiddingZone_Domain"]]}
    return d.tabell, tolk(innhold).assign(type=d.type, **felter)


def gjenoppbygg(lager: Raalager, db: Database) -> int:
    """Nyeste henting vinner når samme observasjon finnes flere ganger."""
    samlet: dict[str, list] = {}
    logg = []
    for sti in lager.mappe.rglob("*.json"):
        try:
            h = Henting(**json.loads(sti.read_text(encoding="utf-8")))
            innhold = lager.les(h)
        except (OSError, ValueError, TypeError) as e:   # f.eks. fil som skrives akkurat nå
            print(f"Hopper over {sti.name}: {e}", file=sys.stderr)
            continue
        if h.kilde == "entsoe":
            tabell, data = _entsoe_rader(h, innhold)
        elif h.kilde == "nve":
            tabell, data = "reservoir", nve.tolk(innhold)
        elif h.kilde == "norges_bank":
            tabell, data = "fx_rate", norges_bank.tolk(innhold)
        else:
            continue
        logg.append(h.__dict__)
        if len(data):
            samlet.setdefault(tabell, []).append(
                data.assign(fetch_id=h.fetch_id, _hentet=h.hentet_utc))
    for tabell, deler in samlet.items():
        data = (pd.concat(deler, ignore_index=True).sort_values("_hentet", kind="stable")
                .drop_duplicates(NOKLER[tabell], keep="last"))
        db.lagre_mange(tabell, data)
    db.lagre_mange("fetch_log", pd.DataFrame(logg))
    return len(logg)
