"""Tolker ENTSO-E-XML til rader i UTC.

Kurvetype A03 utelater en posisjon når verdien er lik den forrige. Slike posisjoner
fylles og merkes 'gjentatt_a03'. For andre kurvetyper er en manglende posisjon et reelt
hull, og den fylles ikke.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pandas as pd

MINUTTER = {"PT15M": 15, "PT30M": 30, "PT60M": 60, "PT1H": 60, "P1D": 1440, "P7D": 10080}
KOLONNER = [
    "start_utc", "opplosning_min", "verdi", "kvalitet", "sekvens", "psr_type", "retning",
    "valuta", "enhet", "kurvetype",
]


class EntsoeFeil(RuntimeError):
    pass


def _navn(e) -> str:
    return e.tag.rsplit("}", 1)[-1]


def _finn(e, navn):
    return next((x for x in e.iter() if _navn(x) == navn), None)


def _tekst(e, navn):
    x = _finn(e, navn)
    return x.text.strip() if x is not None and x.text else None


def tolk(xml: bytes) -> pd.DataFrame:
    """Returnerer én rad per observasjon. Tom tabell betyr at kilden ikke har data."""
    rot = ET.fromstring(xml)
    if _navn(rot).startswith("Acknowledgement"):
        arsak = _tekst(rot, "text") or "ukjent årsak"
        if re.search(r"no matching data", arsak, re.I):
            return pd.DataFrame(columns=KOLONNER)
        raise EntsoeFeil(arsak)

    serier = [e for e in rot.iter() if _navn(e) == "TimeSeries"]
    if len(serier) >= 100:
        raise EntsoeFeil("100 tidsserier eller flere i ett svar. Svaret kan være avkortet; "
                         "del perioden opp.")
    rader = []
    for ts in serier:
        kurve = _tekst(ts, "curveType") or "A01"
        felles = {
            "sekvens": int(
                _tekst(ts, "classificationSequence_AttributeInstanceComponent.position") or 0
            ),
            "psr_type": _tekst(ts, "psrType") or "",
            # A75: outBiddingZone betyr forbruk, for eksempel pumping
            "retning": "forbruk" if _finn(ts, "outBiddingZone_Domain.mRID") is not None
            and _finn(ts, "inBiddingZone_Domain.mRID") is None else "produksjon",
            "valuta": _tekst(ts, "currency_Unit.name") or "",
            "enhet": _tekst(ts, "price_Measure_Unit.name")
            or _tekst(ts, "quantity_Measure_Unit.name") or "",
            "kurvetype": kurve,
        }
        for periode in (e for e in ts.iter() if _navn(e) == "Period"):
            opplosning = _tekst(periode, "resolution")
            if opplosning not in MINUTTER:
                raise EntsoeFeil(f"Ukjent oppløsning: {opplosning}")
            minutter = MINUTTER[opplosning]
            start = pd.Timestamp(_tekst(periode, "start")).tz_convert("UTC")
            slutt = pd.Timestamp(_tekst(periode, "end")).tz_convert("UTC")
            punkter = {}
            for p in (e for e in periode if _navn(e) == "Point"):
                verdi = _tekst(p, "price.amount")
                verdi = _tekst(p, "quantity") if verdi is None else verdi
                if verdi is not None:
                    punkter[int(_tekst(p, "position"))] = float(verdi)
            antall = round((slutt - start) / pd.Timedelta(minutes=minutter))
            siste = None
            for pos in range(1, antall + 1):
                if pos in punkter:
                    siste, kvalitet = punkter[pos], "observert"
                elif kurve == "A03" and siste is not None:
                    kvalitet = "gjentatt_a03"
                else:
                    continue
                rader.append({
                    "start_utc": start + pd.Timedelta(minutes=minutter * (pos - 1)),
                    "opplosning_min": minutter, "verdi": siste, "kvalitet": kvalitet, **felles,
                })
    return pd.DataFrame(rader, columns=KOLONNER)
