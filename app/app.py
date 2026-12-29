import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))

st.set_page_config(page_title="Kraftinnsikt", page_icon=":material/bolt:", layout="wide")
st.markdown("""<style>
  .block-container {max-width: 1240px; padding-top: 3.5rem}
  [data-testid="stMetricValue"] {font-size: 1.7rem; font-variant-numeric: tabular-nums}
  h1 {font-size: 1.9rem !important; font-weight: 650 !important; letter-spacing: -0.01em}
  h3 {font-size: 1.15rem !important; font-weight: 600 !important}
</style>""", unsafe_allow_html=True)

side = st.navigation([
    st.Page("sider/oversikt.py", title="Oversikt", icon=":material/dashboard:", default=True),
    st.Page("sider/strompriser.py", title="Strømpriser", icon=":material/show_chart:"),
    st.Page("sider/norgespris.py", title="Norgespris", icon=":material/calculate:"),
    st.Page("sider/datakilder.py", title="Datakilder", icon=":material/database:"),
])
side.run()
