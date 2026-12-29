import pandas as pd
import streamlit as st
from felles import (
    SONER,
    bunntekst,
    dato,
    datoakse,
    farger,
    figur,
    kall,
    maaned,
    mva_valg,
    prosent,
    tall,
    tidsakse,
    vis,
)
from forbruksfil import les

status = kall("/status")
if status["siste_prisdag"] is None:
    st.info("Ingen priser er hentet ennå.")
    st.stop()
siste = pd.Timestamp(status["siste_prisdag"])
forste = max(pd.Timestamp(status["forste_prisdag"]) + pd.offsets.MonthBegin(0),
             pd.Timestamp("2021-12-01"))
alle_mnd = [m.strftime("%Y-%m") for m in pd.date_range(forste, siste, freq="MS")]

st.title("Lønner Norgespris seg?")
st.write("Sammenlign Norgespris med vanlig spotpris og strømstøtte, time for time. "
         "Kalkulatoren gjelder bare kraftprisen.")

a, b, c = st.columns([2, 2, 2], vertical_alignment="bottom")
sone = a.selectbox("Prisområde", SONER, format_func=SONER.get)
bolig = b.segmented_control("Boligtype", {"bolig": "Bolig", "fritidsbolig": "Fritidsbolig"},
                            format_func={"bolig": "Bolig", "fritidsbolig": "Fritidsbolig"}.get,
                            default="bolig") or "bolig"
with c:
    mva = mva_valg("mva_norgespris")

faner = st.tabs(["Kalkulator", "Måned for måned siden 2021", "Slik er det beregnet"])

with faner[0]:
    maate = st.radio("Forbruk", ["Skriv inn", "Last opp timesforbruk"], horizontal=True)
    sporring = {"sone": sone, "bolig": bolig, "mva": mva}
    if maate == "Skriv inn":
        a, b = st.columns([2, 1], vertical_alignment="bottom")
        standard = [m for m in alle_mnd if m >= f"{siste.year}-01"]
        fra, til = a.select_slider("Måneder", alle_mnd, value=(standard[0], standard[-1]),
                                   format_func=maaned)
        kwh = b.number_input("Forbruk per måned, kWh", 0, 50000, 1300, 100)
        mnd = [m for m in alle_mnd if fra <= m <= til]
        forbruk = pd.DataFrame({"Måned": [maaned(m) for m in mnd], "kWh": [float(kwh)] * len(mnd)})
        with st.expander("Juster forbruket per måned"):
            forbruk = st.data_editor(
                forbruk, hide_index=True, disabled=["Måned"], key=f"forbruk_{fra}_{til}_{kwh}",
                column_config={"kWh": st.column_config.NumberColumn(min_value=0, max_value=50000,
                                                                    required=True)})
        sporring["kwh_per_maaned"] = dict(zip(mnd, forbruk["kWh"], strict=True))
        fordeling = "Forbruket er fordelt jevnt på alle timer i måneden."
    else:
        fil = st.file_uploader("CSV med én rad per time", type=["csv"],
                               help="Kolonnene «Fra» og «kWh», for eksempel eksport fra Elhub.")
        if fil is None:
            st.info("Med eget timesforbruk tar beregningen hensyn til når på døgnet du bruker "
                    "strøm. Filen behandles bare på denne maskinen.")
            st.stop()
        try:
            d = les(fil.getvalue())
        except ValueError as e:
            st.error(str(e))
            st.stop()
        sporring["timer"] = [{"tid": t.isoformat(), "kwh": k}
                             for t, k in zip(d["tid"], d["kwh"], strict=True)]
        fra = d["tid"].min().strftime("%Y-%m")
        fordeling = "Beregningen bruker timesforbruket i filen."
        if d["tid"].min().day != 1:
            st.warning("Filen starter midt i en måned. Månedstaket regnes da bare fra første time "
                       "i filen.")

    sporring["kontrafaktisk"] = fra < "2025-10"
    r = kall("/norgespris", json=sporring)
    s = r["sammendrag"]
    ord_ = "Spot med strømstøtte" if bolig == "bolig" else "Spotpris"
    spart = s["kr_spart_med_norgespris"]
    if r["kontrafaktisk"]:
        st.warning("Perioden starter før Norgespris ble innført 1. oktober 2025. For den delen "
                   "er resultatet kontrafaktisk: Vi later som om 40 øre/kWh uten mva. gjaldt da.")
    vinner = "Norgespris" if spart > 0 else ord_
    st.subheader(f"{vinner} ble {tall(abs(spart))} kr billigere")
    k = st.columns(4)
    k[0].metric("Spotpris uten støtte", f"{tall(s['kr_spot'])} kr", border=True)
    k[1].metric(ord_, f"{tall(s['kr_spot_med_stotte'])} kr", border=True)
    k[2].metric("Norgespris", f"{tall(s['kr_norgespris'])} kr", border=True)
    k[3].metric("Forbruk", f"{tall(s['kwh'])} kWh", border=True)
    if s["timer_uten_data"]:
        st.warning(f"{tall(s['timer_uten_data'])} timer mangler pris eller forbruk og er holdt "
                   "utenfor.")

    f = farger()
    m = pd.DataFrame(r["maaneder"])
    fig = figur(340, "kr per måned")
    x = [maaned(v) for v in m["maaned"]]
    fig.add_bar(x=x, y=m["kr_spot_med_stotte"], name=ord_, marker_color=f["stotte"],
                hovertemplate="%{y:,.0f} kr")
    fig.add_bar(x=x, y=m["kr_norgespris"], name="Norgespris", marker_color=f["norgespris"],
                hovertemplate="%{y:,.0f} kr")
    fig.update_layout(bargap=0.3, bargroupgap=0.08)
    st.subheader("Kostnad per måned")
    vis(fig, "mnd")

    st.subheader("Spotpris mot Norgespris, time for time")
    t = pd.DataFrame(r["timer"])
    k = st.columns(4)
    k[0].metric("Timer med spot over Norgespris", tall(s["timer_over"]))
    k[1].metric("Timer med spot under Norgespris", tall(s["timer_under"]))
    k[2].metric("Snitt spotpris uten mva.", f"{tall(s['snitt_spot_ore'], 1)} øre")
    k[3].metric("Snitt differanse uten mva.", f"{tall(s['snitt_differanse_ore'], 1, True)} øre")
    fig = figur(320, "øre/kWh uten mva.")
    x = tidsakse(t["time_utc"])
    fig.add_scattergl(x=x, y=t["spot_ore"], name="Spotpris", mode="lines",
                      line={"color": f["spot"], "width": 1}, hovertemplate="%{y:.1f}")
    fig.add_scattergl(x=x, y=t["referansepris"], name="Norgespris", mode="lines",
                      line={"color": f["norgespris"], "width": 2.5}, hovertemplate="%{y:.1f}")
    fig.update_xaxes(hoverformat="%d.%m.%Y %H:%M")
    datoakse(fig)
    vis(fig, "timer")
    st.caption(f"{fordeling} Beregnet for {dato(s['forste_time'])} til {dato(s['siste_time'])}, "
               f"{'med' if mva else 'uten'} mva.")

with faner[1]:
    h = pd.DataFrame(kall("/norgespris/historikk", sone=sone, bolig=bolig, mva=mva))
    h["kontrafaktisk"] = h["kontrafaktisk"].astype(bool)
    f, fig = farger(), figur(400)
    x = pd.to_datetime(h["maaned"])
    ord_ = "Spot med strømstøtte" if bolig == "bolig" else "Spotpris"
    if bolig == "bolig":
        fig.add_scatter(x=x, y=h["spot"], name="Spotpris uten støtte", mode="lines",
                        line={"color": f["spot"], "width": 1.5}, hovertemplate="%{y:.1f}")
    fig.add_scatter(x=x, y=h["spot_med_stotte"], name=ord_, mode="lines",
                    line={"color": f["stotte"], "width": 2.5}, hovertemplate="%{y:.1f}")
    kf = h["kontrafaktisk"]
    overgang = kf | kf.shift(fill_value=True)
    fig.add_scatter(x=x[overgang], y=h["norgespris"][overgang], name="Norgespris, tenkt",
                    mode="lines", line={"color": f["norgespris"], "width": 2, "dash": "dot"},
                    hovertemplate="%{y:.1f}")
    fig.add_scatter(x=x[~kf], y=h["norgespris"][~kf], name="Norgespris", mode="lines",
                    line={"color": f["norgespris"], "width": 2.5}, hovertemplate="%{y:.1f}")
    fig.update_xaxes(hoverformat="%m.%Y")
    st.subheader(f"Snittpris per kWh i {sone}")
    datoakse(fig)
    vis(fig, "historikk")
    dyrere = int((h["spot_med_stotte"] > h["norgespris"]).sum())
    st.write(f"Norgespris hadde vært billigst i {dyrere} av {len(h)} måneder ved jevnt forbruk "
             "under månedstaket.")
    st.caption("Stiplet linje er kontrafaktisk: Norgespris fantes ikke før 1. oktober 2025. "
               "Siste måned kan være ufullstendig. Historikken sier ikke hva som lønner seg "
               "framover.")

with faner[2]:
    st.markdown("""
**Hva er med?**

| Del av strømregningen | I kalkulatoren? | Forklaring |
| --- | --- | --- |
| Spotpris | Ja | Day-ahead-pris per time i prisområdet, regnet om fra euro |
| Norgespris | Ja | Fast referansepris for forbruk under månedstaket |
| Strømstøtte | Ja, for bolig | Kan ikke kombineres med Norgespris |
| Mva. | Valgfritt | 25 %, med unntak for husholdninger i nord |
| Påslag og månedsbeløp til leverandør | Nei | Likt i begge alternativer hvis strømavtalen er den samme |
| Nettleie og elavgift | Nei | Likt i begge alternativer |

**Beregning per time**

- Spot med strømstøtte er spotprisen minus støtten for den delen som er over terskelen.
- Norgespris er referanseprisen for forbruk under taket. Forbruk over taket koster spotpris.
- Taket brukes kronologisk fra den første timen i måneden.
""")
    st.markdown("**Satser brukt i kalkulatoren (øre/kWh uten mva.)**")
    st.dataframe(pd.DataFrame([{
        "Fra": maaned(x["fra"]), "Til": maaned(x["til"]),
        "Norgespris": f"{x['norgespris']}{' (antatt)' if x['antatt'] else ''}",
        "Tak, kWh per måned": tall(x["tak_kwh"]),
        **({"Terskel for støtte": x["terskel"], "Dekningsgrad": prosent(x["dekningsgrad"]),
            "Støtten følger": "timepris" if x["grunnlag"] == "time" else "månedssnitt"}
           if bolig == "bolig" else {})} for x in r["satser"]]), hide_index=True, width="stretch")
    st.caption("Kildelenker til satsene står på siden Datakilder.")
bunntekst()
