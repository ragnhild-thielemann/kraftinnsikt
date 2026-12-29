"""Dekningsgrad: hvor mye av en periode som faktisk har data."""

from __future__ import annotations

import pandas as pd


def forventede_timer(start: pd.Timestamp, slutt: pd.Timestamp) -> pd.DatetimeIndex:
    """Alle timer i [start, slutt) i UTC. Et norsk døgn gir 23, 24 eller 25 timer."""
    return pd.date_range(start.tz_convert("UTC"), slutt.tz_convert("UTC"), freq="h",
                         inclusive="left")


def dekning(tabell: pd.DataFrame, start, slutt) -> list[dict]:
    """Én rad per sekvens og oppløsning. Tom tabell gir én rad med status 'ingen data'."""
    timer = forventede_timer(start, slutt)
    if len(tabell):
        t = pd.to_datetime(tabell["start_utc"], utc=True)
        tabell = tabell[(t >= timer[0]) & (t <= timer[-1] + pd.Timedelta(minutes=59))]
    if not len(tabell):
        return [{"status": "ingen data", "timer_forventet": len(timer), "timer_mangler": len(timer)}]
    ut = []
    for (sekvens, minutter), g in tabell.groupby(["sekvens", "opplosning_min"]):
        # Produksjon har flere serier per tidspunkt; dekning måles på tidspunktet.
        tid = pd.DatetimeIndex(pd.to_datetime(g["start_utc"], utc=True).unique())
        per_time = pd.Series(1, index=tid).groupby(tid.floor("h")).sum().reindex(timer).fillna(0)
        ut.append({
            "status": "ok", "sekvens": sekvens, "opplosning_min": minutter,
            "timer_forventet": len(timer),
            "timer_mangler": int((per_time == 0).sum()),
            "timer_ufullstendige": int(((per_time > 0) & (per_time * minutter < 60)).sum()),
            "gjentatt_a03": int((g["kvalitet"] == "gjentatt_a03").sum()),
            "min": g["verdi"].min(), "snitt": round(g["verdi"].mean(), 2), "maks": g["verdi"].max(),
            "valuta": g["valuta"].iloc[0], "enhet": g["enhet"].iloc[0],
        })
        if minutter > 60:
            ut[-1].update(timer_mangler=None, timer_ufullstendige=None)
    return ut
