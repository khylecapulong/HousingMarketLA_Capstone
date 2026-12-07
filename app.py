"""
Streamlit wrapper for the LA Short-Term Rentals dashboard.
Run locally:  streamlit run app.py
"""
import base64
import json
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

HERE = Path(__file__).parent

st.set_page_config(page_title="LA Short-Term Rentals", layout="wide", initial_sidebar_state="collapsed")

# Hide Streamlit's own header, menu and page padding so the dashboard fills the screen
st.markdown("""
<style>
header, footer, #MainMenu, [data-testid="stHeader"], [data-testid="stToolbar"] {display: none !important;}
[data-testid="stMainBlockContainer"], .block-container {padding: 0 !important; max-width: 100% !important;}
[data-testid="stVerticalBlock"] {gap: 0 !important;}
.stHtml, [data-testid="stElementContainer"]:has(style) {display: none;}
iframe {display: block;}
</style>
""", unsafe_allow_html=True)


@st.cache_data
def build_page() -> str:
    html = (HERE / "index.html").read_text(encoding="utf-8")
    data = (HERE / "data.json").read_text(encoding="utf-8")
    json.loads(data)  # fail early if data.json is broken
    img = base64.b64encode((HERE / "hero.webp").read_bytes()).decode()
    # Put the photo and the data inside the page, since Streamlit can't serve them as separate files
    html = html.replace('src="hero.webp"', f'src="data:image/webp;base64,{img}"')
    data = data.replace("</", "<\\/")
    # Works with old and new index.html: load the data from inside the page instead of fetching data.json
    html = html.replace("fetch('data.json').then(r => r.json())", "Promise.resolve(window.__DATA__)")
    html = html.replace("<head>", f"<head>\n<script>window.__DATA__ = {data};</script>", 1)
    return html


# The dashboard scrolls inside this frame; 900px fits most laptop screens
components.html(build_page(), height=900, scrolling=True)
