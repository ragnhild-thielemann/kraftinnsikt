import pandas as pd
import streamlit as st
from felles import dato, kall, klokke, prosent, tall

KILDER = [
    ("ENTSO-E Transparency Platform", "Priser, kraftflyt, last og produksjon", "EUR/MWh og MW",
     "15 eller 60 min", "https://transparency.entsoe.eu/"),
    ("Norges Bank", "Valutakurs EUR/NOK", "NOK per euro", "Virkedager",
     "https://data.norges-bank.no/"),
    ("NVE", "Magasinfylling per elspotområde", "Andel og TWh", "Uke",
     "https://biapi.nve.no/magasinstatistikk/swagger/index.html"),
    ("Regjeringen", "Satser for Norgespris og strømstøtte", "øre/kWh uten mva.", "Per periode",
     "https://www.regjeringen.no/no/tema/energi/strom/regjeringens-stromtiltak/id2900232/"),
]
st.title("Datakilder")
st.dataframe(pd.DataFrame(KILDER, columns=["Kilde", "Innhold", "Enhet", "Oppløsning", "Lenke"]),
             hide_index=True, width="stretch",
             column_config={"Lenke": st.column_config.LinkColumn(display_text="Åpne")})
d = kall("/datakilder")


def tid(t):
    return f"{dato(t)} kl. {klokke(t)}" if t else "mangler"


st.subheader("Prisdekning per område")
st.dataframe(pd.DataFrame([{
    "Område": x["sone"], "Første time": tid(x["forste"]), "Siste time": tid(x["siste"]),
    "Timer": tall(x["timer"]), "Timer som mangler": tall(x["mangler"]),
    "Ufullstendige timer": tall(x["ufullstendige"])} for x in d["prisdekning"]]),
    hide_index=True, width="stretch")
st.subheader("Hentinger")
st.dataframe(pd.DataFrame([{
    "Kilde": x["kilde"], "Datasett": x["datasett"], "API-svar lagret": tall(x["svar"]),
    "Sist hentet": tid(x["sist_hentet"])} for x in d["hentinger"]]),
    hide_index=True, width="stretch")
st.subheader("Registrerte satser")
for navn, tittel in (("norgespris", "Norgespris"), ("stromstotte", "Strømstøtte")):
    st.markdown(f"**{tittel}**")
    st.dataframe(pd.DataFrame([{
        "Fra": dato(x["gyldig_fra"]), "Til": dato(x["gyldig_til"]),
        **({"Referansepris, øre/kWh": x["referansepris"]} if navn == "norgespris" else
           {"Terskel, øre/kWh": x["terskel"], "Dekningsgrad": prosent(x["dekningsgrad"]),
            "Følger": "timepris" if x["grunnlag"] == "time" else "månedssnitt"}),
        "Kilde": x["kilde"]} for x in d["satser"][navn]]), hide_index=True, width="stretch",
        column_config={"Kilde": st.column_config.LinkColumn(display_text="Åpne")})
st.subheader("Slik behandles dataene")
st.markdown("""
- Alle API-svar lagres uendret, med tidspunkt og sjekksum.
- Tid lagres i UTC. Døgn og måneder beregnes i norsk tid, også ved overgang til sommertid.
- Kvarterspriser regnes om til timespris som snittet av fire kvarter.
- ENTSO-E utelater noen ganger verdier som er like den forrige. De gjenopprettes og merkes.
- Andre hull fylles ikke. De vises som manglende.
""")
