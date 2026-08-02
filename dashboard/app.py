#!/usr/bin/env python3
# ---------- Description ----------

"""
Crypto Markets Dashboard -- entry point.

Runs against the project's Postgres (see docker-compose.yml / db/init/).
Three pages - see each view's own module docstring for what it covers.

Run:
    streamlit run app.py
"""

# ---------- Imports ----------

import streamlit as st

st.set_page_config(page_title="Crypto Markets Dashboard", layout="wide")

home = st.Page("views/home.py", title="Overview", icon=":material/home:", default=True)
normalized = st.Page("views/normalized.py", title="Normalized comparison", icon=":material/balance:")
calibration = st.Page("views/calibration.py", title="Market efficiency", icon=":material/analytics:")

pg = st.navigation([home, normalized, calibration])
pg.run()
