"""Visual identity: chalk background, ink text, ultramarine + saffron accents."""
from __future__ import annotations

import html

import streamlit as st

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,500;12..96,700&family=IBM+Plex+Sans:wght@400;500;600&display=swap');

:root {
  --chalk: #F4F6F5; --paper: #FFFFFF; --ink: #14201F; --muted: #5E6D6B; --line: #D5DDDB;
  --ultra: #3547E0; --saffron: #F2A900; --moss: #2F8F6B; --rose: #D6455D;
}
html, body, .stApp, [class*="css"] { font-family: 'IBM Plex Sans', system-ui, sans-serif; color: var(--ink); }
.stApp { background: var(--chalk); }
#MainMenu, footer, header[data-testid="stHeader"] { visibility: hidden; height: 0; }
.block-container { padding-top: 2.2rem; max-width: 1280px; }

/* Hero: the product name is the headline */
.hero { border-left: 6px solid var(--ultra); padding: .2rem 0 .2rem 1.2rem; margin-bottom: 1.4rem; }
.hero .app { font-family: 'Bricolage Grotesque', sans-serif; font-weight: 500; font-size: 1rem; color: var(--ultra); margin: 0 0 .35rem 0; }
.hero h1 { font-family: 'Bricolage Grotesque', sans-serif; font-weight: 700; font-size: clamp(1.7rem, 3.4vw, 2.7rem);
           line-height: 1.12; letter-spacing: -0.02em; margin: 0; max-width: 24ch; }
.hero .meta { color: var(--muted); font-size: .95rem; margin-top: .6rem; }

h2, h3, h4 { font-family: 'Bricolage Grotesque', sans-serif !important; letter-spacing: -0.01em; }

/* Cards */
.card { background: var(--paper); border: 1px solid var(--line); border-radius: 6px; padding: 1rem 1.15rem; height: 100%; }
.card .k { color: var(--muted); font-size: .85rem; margin-bottom: .25rem; }
.card .v { font-family: 'Bricolage Grotesque', sans-serif; font-weight: 700; font-size: 1.55rem; line-height: 1.15; }
.card .s { color: var(--muted); font-size: .85rem; margin-top: .3rem; }
.card.accent { border-top: 3px solid var(--ultra); }
.card.up .v { color: var(--moss); } .card.down .v { color: var(--rose); }

.insights { background: var(--ink); color: #E8EFED; border-radius: 6px; padding: 1.1rem 1.3rem; height: 100%; }
.insights h4 { color: #fff; margin: 0 0 .6rem 0; font-size: 1.05rem; }
.insights ul { margin: 0; padding-left: 1.1rem; } .insights li { margin-bottom: .45rem; line-height: 1.45; font-size: .93rem; }

.chips { display: flex; flex-wrap: wrap; gap: .5rem; margin: .4rem 0 1rem 0; }
.chip { background: var(--paper); border: 1px solid var(--line); border-radius: 4px; padding: .3rem .6rem; font-size: .85rem; }
.chip b { color: var(--muted); font-weight: 500; margin-right: .35rem; }

.note { border-left: 3px solid var(--saffron); background: #FFF7E0; padding: .6rem .9rem; font-size: .9rem; border-radius: 0 4px 4px 0; }

/* Sidebar */
[data-testid="stSidebar"] { background: var(--paper); border-right: 1px solid var(--line); }
[data-testid="stSidebar"] h3 { font-size: 1.05rem; margin-top: .6rem; }

/* Buttons */
.stButton > button[kind="primary"] { background: var(--ultra); border: none; border-radius: 4px; font-weight: 600; }
.stButton > button[kind="primary"]:hover { background: #2938B8; }
.stButton > button { border-radius: 4px; }

/* Tabs */
.stTabs [data-baseweb="tab-list"] { gap: 1.4rem; border-bottom: 1px solid var(--line); }
.stTabs [data-baseweb="tab"] { padding: .5rem 0; font-weight: 500; }
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def hero(app: str, product: str, meta: str) -> None:
    st.markdown(
        f'<div class="hero"><p class="app">{html.escape(app)}</p><h1>{html.escape(product)}</h1>'
        f'<div class="meta">{html.escape(meta)}</div></div>',
        unsafe_allow_html=True,
    )


def card(label: str, value: str, sub: str = "", tone: str = "") -> str:
    return (f'<div class="card {tone}"><div class="k">{html.escape(label)}</div>'
            f'<div class="v">{html.escape(value)}</div><div class="s">{html.escape(sub)}</div></div>')


def insights_card(title: str, items: list[str]) -> str:
    lis = "".join(f"<li>{html.escape(i)}</li>" for i in items) or "<li>Not enough data for insights.</li>"
    return f'<div class="insights"><h4>{html.escape(title)}</h4><ul>{lis}</ul></div>'


def chips(pairs: list[tuple[str, str]]) -> None:
    body = "".join(f'<span class="chip"><b>{html.escape(k)}</b>{html.escape(v)}</span>' for k, v in pairs if v)
    st.markdown(f'<div class="chips">{body}</div>', unsafe_allow_html=True)


def note(text: str) -> None:
    st.markdown(f'<div class="note">{html.escape(text)}</div>', unsafe_allow_html=True)
