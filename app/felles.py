"""Felles for alle sidene: API-kall, tallformat og grafstil."""

from __future__ import annotations

import os

import httpx
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

API = os.getenv("KRAFTINNSIKT_API", "http://127.0.0.1:8765")
SONER = {"NO1": "NO1 Sørøst-Norge", "NO2": "NO2 Sørvest-Norge", "NO3": "NO3 Midt-Norge",
         "NO4": "NO4 Nord-Norge", "NO5": "NO5 Vest-Norge"}
MND = ["jan.", "feb.", "mars", "april", "mai", "juni", "juli", "aug.", "sep.", "okt.", "nov.",
       "des."]
_LYS = {"NO1": "#257de0", "NO2": "#f47230", "NO3": "#00b894", "NO4": "#f2a600", "NO5": "#ee7fac",
        "spot": "#257de0", "norgespris": "#f47230", "stotte": "#00b894",
        "tekst": "#191919", "dempet": "#666666", "rutenett": "#e7e7e7", "akse": "#c2c2c2",
        "flate": "#ffffff"}
_MORK = {"NO1": "#338ced", "NO2": "#e76624", "NO3": "#00a888", "NO4": "#d28e05", "NO5": "#e24d8b",
         "spot": "#338ced", "norgespris": "#e76624", "stotte": "#00a888",
         "tekst": "#efefef", "dempet": "#9c9c9c", "rutenett": "#303030", "akse": "#474747",
         "flate": "#121417"}


def farger() -> dict:
    return _MORK if st.context.theme.type == "dark" else _LYS


def kall(sti: str, json=None, **parametere):
    """Kaller API-et. Ved feil vises årsaken, og siden stopper."""
    try:
        with httpx.Client(base_url=API, timeout=60) as k:
            r = k.post(sti, json=json) if json is not None else k.get(sti, params=parametere)
    except httpx.TransportError:
        st.error("Får ikke kontakt med API-et. Start appen med `python -m kraftinnsikt start`.")
        st.stop()
    if r.status_code != 200:
        detalj = r.json().get("detail", r.text) if "json" in r.headers.get(
            "content-type", "") else r.text
        st.error(detalj if isinstance(detalj, str) else "Ugyldig valg. Kontroller feltene.")
        st.stop()
    return r.json()


def tall(x, desimaler: int = 0, fortegn: bool = False) -> str:
    """Norsk tallformat. Manglende verdi vises som «mangler»."""
    if x is None or pd.isna(x):
        return "mangler"
    if round(x, desimaler) == 0:
        x = 0.0
    s = f"{x:{'+' if fortegn and x else ''},.{desimaler}f}"
    return s.replace(",", "\u00a0").replace(".", ",").replace("-", "\u2212")


def prosent(x: float) -> str:
    return f"{x * 100:.0f}\u00a0%"


def dato(d) -> str:
    d = pd.Timestamp(d)
    return f"{d.day}. {MND[d.month - 1]} {d.year}"


def klokke(t) -> str:
    return pd.Timestamp(t).strftime("%H:%M")


def maaned(m: str) -> str:
    d = pd.Timestamp(m)
    return f"{MND[d.month - 1]} {d.year}"


def tidsakse(tid) -> pd.Series:
    """Norsk klokketid uten sone, som er det Plotly viser riktig."""
    return pd.to_datetime(pd.Series(tid), utc=True).dt.tz_convert("Europe/Oslo").dt.tz_localize(None)


def figur(hoyde: int = 380, enhet: str = "øre/kWh") -> go.Figure:
    f = farger()
    fig = go.Figure()
    fig.update_layout(
        height=hoyde, margin={"l": 8, "r": 8, "t": 36, "b": 8}, hovermode="x unified",
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font={"color": f["dempet"], "size": 13}, separators=", ",
        legend={"orientation": "h", "y": 1.02, "yanchor": "bottom", "x": 0},
        hoverlabel={"bgcolor": f["flate"], "font": {"color": f["tekst"]},
                    "bordercolor": f["akse"]},
        yaxis={"title": enhet, "gridcolor": f["rutenett"], "zerolinecolor": f["akse"],
               "automargin": True},
        xaxis={"showgrid": False, "linecolor": f["akse"], "automargin": True})
    return fig


def datoakse(fig: go.Figure):
    """Tall i stedet for månedsnavn, siden Plotly ellers skriver dem på engelsk."""
    fig.update_xaxes(tickformatstops=[
        {"dtickrange": [None, 86400000 - 1], "value": "%H:%M\n%d.%m"},
        {"dtickrange": [86400000, "M1"], "value": "%d.%m\n%Y"},
        {"dtickrange": ["M1", None], "value": "%m.%Y"}])


def vis(fig: go.Figure, nokkel: str):
    st.plotly_chart(fig, width="stretch", theme=None, key=nokkel,
                    config={"displaylogo": False,
                            "modeBarButtonsToRemove": ["lasso2d", "select2d"]})


def bunntekst():
    s = kall("/status")
    if s["pris_hentet"] is None:
        return
    t = pd.Timestamp(s["pris_hentet"])
    st.caption(
        f"Priser til og med {dato(s['siste_prisdag'])}. Sist hentet {dato(t)} kl. {klokke(t)}. "
        "Kilder: ENTSO-E (day-ahead-pris) og Norges Bank (EUR/NOK). Omregningen til øre er "
        "beregnet og kan avvike litt fra prisen kraftbørsen oppgir.")


def mva_valg(nokkel: str) -> bool:
    return st.toggle("Vis med mva.", value=True, key=nokkel,
                     help="Husholdninger i Nordland, Troms og Finnmark betaler ikke mva. på strøm.")
