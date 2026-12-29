import pandas as pd
import streamlit as st
from felles import (
    SONER,
    bunntekst,
    dato,
    farger,
    figur,
    kall,
    klokke,
    mva_valg,
    tall,
    tidsakse,
    vis,
)

status = kall("/status")
if status["siste_prisdag"] is None:
    st.info("Ingen priser er hentet ennå. Kjør `python -m kraftinnsikt oppdater`.")
    st.stop()
i_dag = pd.Timestamp.now(tz="Europe/Oslo").date()
siste = pd.Timestamp(status["siste_prisdag"]).date()

st.title("Strømmarkedet nå")
a, b, c = st.columns([2, 2, 2], vertical_alignment="bottom")
sone = a.selectbox("Prisområde", SONER, format_func=SONER.get, index=0)
dag = b.date_input("Dag", value=min(i_dag, siste), min_value=status["forste_prisdag"],
                   max_value=siste, format="DD.MM.YYYY")
with c:
    mva = mva_valg("mva_oversikt")
if siste < i_dag:
    st.warning(f"Dagens priser er ikke hentet. Siste dag med priser er {dato(siste)}.")

o = kall("/oversikt", dag=dag, mva=mva)
rad = next(r for r in o["soner"] if r["sone"] == sone)

if rad["timer_med_pris"] < rad["timer_i_dognet"]:
    st.warning(f"{rad['timer_i_dognet'] - rad['timer_med_pris']} timer mangler pris denne dagen.")

k = st.columns(4)
if dag == i_dag:
    k[0].metric("Pris nå, øre/kWh", tall(rad["naa"], 1), border=True)
else:
    k[0].metric("Snitt siste 7 dager, øre/kWh", tall(rad["snitt_7"], 1), border=True)
k[1].metric("Snitt for dagen, øre/kWh", tall(rad["snitt"], 1), border=True)
k[2].metric(f"Lavest, kl. {klokke(rad['lavest_time'])}" if rad["lavest_time"] else "Lavest",
            tall(rad["lavest"], 1), border=True)
k[3].metric(f"Høyest, kl. {klokke(rad['hoyest_time'])}" if rad["hoyest_time"] else "Høyest",
            tall(rad["hoyest"], 1), border=True)

st.subheader(f"Pris gjennom døgnet, {dato(dag)}")
p = kall("/priser", soner=list(SONER), fra=dag, til=dag, visning="time", mva=mva)
f = farger()
fig = figur()
x = tidsakse(p["tid"])
x_slutt = [*x, x.iloc[-1] + pd.Timedelta(hours=1)]      # tegner siste time i full bredde
for z in [z for z in SONER if z != sone] + [sone]:
    valgt = z == sone
    fig.add_scatter(x=x_slutt, y=[*p["serier"][z], p["serier"][z][-1]], name=z, mode="lines",
                    line_shape="hv", legendrank=list(SONER).index(z),
                    line={"color": f[z], "width": 3.5 if valgt else 1.5},
                    opacity=1 if valgt else 0.55, hovertemplate="%{y:.1f}")
fig.update_xaxes(tickformat="%H", dtick=3 * 3600 * 1000, title="Klokken", range=[x_slutt[0], x_slutt[-1]],
                 hoverformat="kl. %H")
if dag == i_dag:
    fig.add_vline(x=pd.Timestamp.now(tz="Europe/Oslo").tz_localize(None), line_dash="dot",
                  line_color=f["dempet"])
vis(fig, "dogn")

if dag == i_dag and rad["neste"]:
    st.subheader("Neste timer")
    for kol, n in zip(st.columns(6), rad["neste"], strict=False):
        kol.metric(f"kl. {klokke(n['time'])}", tall(n["pris"], 1))

st.subheader("Alle prisområder")
st.dataframe(pd.DataFrame([{
    "Område": SONER[r["sone"]], "Snitt for dagen": tall(r["snitt"], 1),
    f"Forskjell mot {sone}": tall(None if r["snitt"] is None or rad["snitt"] is None
                                  else r["snitt"] - rad["snitt"], 1, fortegn=True),
    "Lavest": tall(r["lavest"], 1), "Høyest": tall(r["hoyest"], 1),
    "Snitt 7 dager": tall(r["snitt_7"], 1), "Snitt 30 dager": tall(r["snitt_30"], 1),
} for r in o["soner"]]), hide_index=True, width="stretch")
st.caption(f"Øre/kWh {'med' if mva else 'uten'} mva. Snitt for 7 og 30 dager slutter "
           f"{dato(dag)}.")
bunntekst()
