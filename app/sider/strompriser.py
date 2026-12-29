import pandas as pd
import streamlit as st
from felles import SONER, bunntekst, datoakse, farger, figur, kall, mva_valg, tall, tidsakse, vis

VISNING = {"time": "Timer", "dogn": "Døgnsnitt", "maaned": "Månedssnitt"}
status = kall("/status")
if status["siste_prisdag"] is None:
    st.info("Ingen priser er hentet ennå.")
    st.stop()
forste, siste = (pd.Timestamp(status[k]).date() for k in ("forste_prisdag", "siste_prisdag"))

st.title("Strømpriser")
soner = st.pills("Prisområder", list(SONER), selection_mode="multi", default=list(SONER))
a, b, c = st.columns([2, 2, 2], vertical_alignment="bottom")
periode = a.date_input("Periode", format="DD.MM.YYYY", min_value=forste, max_value=siste,
                       value=(max(forste, siste - pd.Timedelta(days=364)), siste))
visning = b.segmented_control("Visning", VISNING, format_func=VISNING.get, default="dogn")
with c:
    mva = mva_valg("mva_priser")
if not soner:
    st.info("Velg minst ett prisområde.")
    st.stop()
if len(periode) < 2 or not visning:
    st.info("Velg både startdato, sluttdato og visning.")
    st.stop()

soner = [z for z in SONER if z in soner]
p = kall("/priser", soner=soner, fra=periode[0], til=periode[1], visning=visning, mva=mva)
f, fig = farger(), figur(440)
x = tidsakse(p["tid"])
for z in soner:
    fig.add_scatter(x=x, y=p["serier"][z], name=z, mode="lines", connectgaps=False,
                    line={"color": f[z], "width": 1.5 if visning == "time" else 2},
                    hovertemplate="%{y:.1f}")
fig.update_xaxes(hoverformat={"time": "%d.%m.%Y %H:%M", "dogn": "%d.%m.%Y",
                              "maaned": "%m.%Y"}[visning])
datoakse(fig)
vis(fig, "priser")

d = pd.DataFrame(p["serier"], index=x, dtype=float)
st.subheader("Oppsummert")
st.dataframe(pd.DataFrame([{
    "Område": SONER[z], "Snitt": tall(d[z].mean(), 1), "Median": tall(d[z].median(), 1),
    "Lavest": tall(d[z].min(), 1), "Høyest": tall(d[z].max(), 1),
    "Timer uten pris": tall(p["timer_mangler"][z])} for z in soner]),
    hide_index=True, width="stretch")
st.caption(f"Øre/kWh {'med' if mva else 'uten'} mva. Tallene er regnet ut fra visningen "
           f"«{VISNING[visning].lower()}».")
st.download_button("Last ned som CSV", d.rename_axis("norsk_tid").to_csv(sep=";", decimal=",")
                   .encode("utf-8-sig"), "strompriser.csv", "text/csv",
                   icon=":material/download:")
bunntekst()
