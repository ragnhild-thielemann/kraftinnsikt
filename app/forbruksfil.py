"""Leser timesforbruk fra CSV, for eksempel eksport fra Elhub."""

from __future__ import annotations

import io

import pandas as pd


def les(innhold: bytes) -> pd.DataFrame:
    """Returnerer kolonnene tid (norsk tid) og kwh. Gir ValueError med forklaring ved feil."""
    try:
        tekst = innhold.decode("utf-8-sig")
    except UnicodeDecodeError:
        tekst = innhold.decode("cp1252")
    linje = tekst.split("\n", 1)[0]
    skille = max(";\t,", key=linje.count)
    d = pd.read_csv(io.StringIO(tekst), sep=skille, dtype=str)
    d.columns = [str(k).strip() for k in d.columns]
    tid = next((k for k in d if k.lower() in ("fra", "tid", "dato", "time", "from", "start")), None)
    kwh = next((k for k in d if "kwh" in k.lower() and "prod" not in k.lower()),
               next((k for k in d if "forbruk" in k.lower()), None))
    if tid is None or kwh is None:
        raise ValueError("Fant ikke kolonnene. Filen må ha én kolonne «Fra» eller «Tid» og én "
                         "med «kWh» i navnet.")
    d = d[[tid, kwh]].dropna()
    s = d[tid].str.strip()
    har_sone = s.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$").all()
    try:
        t = pd.to_datetime(s, utc=True) if har_sone else pd.to_datetime(
            s, dayfirst=not s.str.match(r"^\d{4}-").all())
        verdi = d[kwh].str.replace("\u00a0", "").str.replace(" ", "").str.replace(",", ".")
        verdi = verdi.astype(float)
    except (ValueError, TypeError):
        raise ValueError("Klarte ikke å lese datoene eller tallene i filen.") from None
    if har_sone:
        t = t.dt.tz_convert("Europe/Oslo")
    else:
        try:
            t = t.dt.tz_localize("Europe/Oslo", ambiguous="infer")
        except Exception:
            raise ValueError("Tidene stemmer ikke med norsk sommertid og vintertid.") from None
    if (t.dt.minute != 0).any():
        raise ValueError("Filen må ha én verdi per hele time.")
    return pd.DataFrame({"tid": t, "kwh": verdi}).reset_index(drop=True)
