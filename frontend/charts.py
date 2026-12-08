"""Plotly figures in the chalk-and-ink theme. Pure functions: also used by the report builder."""
from __future__ import annotations

import calendar

import numpy as np
import pandas as pd
import plotly.graph_objects as go

INK, MUTED, GRID = "#14201F", "#5E6D6B", "rgba(20,32,31,.08)"
ROLE_COLORS = {"category": "#0E7C86", "product": "#3547E0", "ingredient": "#2F8F6B", "substitute": "#F2A900", "need": "#D6455D"}
ROLE_LABELS = {"category": "Category", "product": "Product", "ingredient": "Key ingredient", "substitute": "Substitute", "need": "Underlying need"}


def _style(fig: go.Figure, height: int = 400, hover: str | None = None) -> go.Figure:
    fig.update_layout(
        height=height, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="IBM Plex Sans, sans-serif", color=INK, size=13),
        margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=-0.2, font=dict(size=12)), hovermode=hover,
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False, linecolor=GRID)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, linecolor=GRID)
    return fig


def gauge(value: float, title: str) -> go.Figure:
    v = 0 if value is None or np.isnan(value) else value
    color = "#2F8F6B" if v >= 65 else "#F2A900" if v >= 40 else "#D6455D"
    fig = go.Figure(go.Indicator(
        mode="gauge+number", value=v, number=dict(font=dict(family="Bricolage Grotesque, sans-serif", size=46, color=INK)),
        title=dict(text=title, font=dict(size=14, color=MUTED)),
        gauge=dict(axis=dict(range=[0, 100], tickcolor=GRID, tickfont=dict(size=10, color=MUTED)),
                   bar=dict(color=color, thickness=0.3), bgcolor="rgba(20,32,31,.05)", borderwidth=0,
                   steps=[dict(range=[0, 40], color="rgba(214,69,93,.10)"), dict(range=[40, 65], color="rgba(242,169,0,.12)"),
                          dict(range=[65, 100], color="rgba(47,143,107,.12)")]),
    ))
    fig.update_layout(height=230, margin=dict(l=25, r=25, t=55, b=5), paper_bgcolor="rgba(0,0,0,0)",
                      font=dict(family="IBM Plex Sans, sans-serif"))
    return fig


def trend_lines(df: pd.DataFrame, role_of: dict[str, str], smooth: int = 1) -> go.Figure:
    fig = go.Figure()
    for term in df.columns:
        role = role_of.get(term, "category")
        s = df[term].rolling(smooth, min_periods=1, center=True).mean() if smooth > 1 else df[term]
        fig.add_trace(go.Scatter(x=s.index, y=s, name=f"{term} ({ROLE_LABELS.get(role, role).lower()})", mode="lines",
                                 line=dict(width=3 if role == "product" else 2, color=ROLE_COLORS.get(role),
                                           dash="dot" if role == "category" else "solid")))
    fig.update_yaxes(title="Relative interest (highest point of all keywords = 100)")
    return _style(fig, 430, "x unified")


def share_over_time(df: pd.DataFrame, terms: dict[str, str]) -> go.Figure | None:
    cat = terms.get("category")
    if cat not in df or df[cat].mean() <= 0:
        return None
    m = df.resample("MS").mean() if (df.index.max() - df.index.min()).days > 330 else df
    fig = go.Figure()
    for role in ("product", "ingredient", "substitute", "need"):
        t = terms.get(role)
        if t in m:
            fig.add_trace(go.Scatter(x=m.index, y=(m[t] / m[cat].replace(0, np.nan) * 100), name=t, mode="lines",
                                     line=dict(width=2.4, color=ROLE_COLORS[role])))
    fig.update_yaxes(title="Interest as % of category keyword")
    return _style(fig, 360, "x unified")


def growth_bars(M: dict[str, dict]) -> go.Figure:
    roles = [r for r in ROLE_COLORS if r in M]
    vals = [M[r]["growth_pct"] for r in roles]
    fig = go.Figure(go.Bar(
        x=[M[r]["term"] for r in roles], y=[0 if np.isnan(v) else v for v in vals],
        marker_color=[ROLE_COLORS[r] for r in roles],
        text=["n/a" if np.isnan(v) else f"{v:+.0f}%" for v in vals], textposition="outside",
        customdata=[M[r]["trend_direction"] for r in roles], hovertemplate="%{x}: %{y:+.1f}%<br>trend: %{customdata}<extra></extra>"))
    fig.add_hline(y=0, line_color=MUTED)
    fig.update_yaxes(title="Change vs prior year (%)")
    return _style(fig, 340)


def score_breakdown(M: dict[str, dict], roles=("product", "ingredient", "category")) -> go.Figure:
    names = {"scale": "Scale (share of category)", "growth": "Growth", "breadth": "Regional breadth", "evenness": "Evenness over time"}
    fig = go.Figure()
    for r in roles:
        if r in M:
            fig.add_trace(go.Bar(name=M[r]["term"], x=list(names.values()),
                                 y=[0 if np.isnan(M[r]["components"][k]) else M[r]["components"][k] for k in names],
                                 marker_color=ROLE_COLORS[r],
                                 text=["n/a" if np.isnan(M[r]["components"][k]) else f"{M[r]['components'][k]:.0f}" for k in names],
                                 textposition="outside"))
    fig.update_layout(barmode="group")
    fig.update_yaxes(title="Component score (0-100)", range=[0, 115])
    return _style(fig, 360)


def seasonality_bar(idx: pd.Series, color: str) -> go.Figure:
    labels = [calendar.month_abbr[m] for m in idx.index]
    fig = go.Figure(go.Bar(x=labels, y=idx, marker_color=[color if v >= 100 else "#C5CFCD" for v in idx.fillna(100)],
                           hovertemplate="%{x}: %{y:.0f}<extra></extra>"))
    fig.add_hline(y=100, line_dash="dot", line_color=MUTED, annotation_text="average month")
    fig.update_yaxes(title="Seasonality index (100 = average month)")
    return _style(fig, 320)


def seasonality_heatmap(M: dict[str, dict]) -> go.Figure | None:
    rows = {f"{m['term']}": m["season_index"] for m in M.values() if m["season_index"] is not None}
    if not rows:
        return None
    mat = pd.DataFrame(rows).T
    mat.columns = [calendar.month_abbr[c] for c in range(1, 13)]
    fig = go.Figure(go.Heatmap(z=mat.values, x=list(mat.columns), y=list(mat.index), zmin=40, zmax=180,
                               colorscale=[[0, "#FFFFFF"], [0.5, "#B9DEDA"], [1, "#0E7C86"]],
                               hovertemplate="%{y}, %{x}: %{z:.0f}<extra></extra>", colorbar=dict(title="Index")))
    fig.update_yaxes(autorange="reversed")
    return _style(fig, 80 + 48 * len(mat))


def region_intensity(df: pd.DataFrame, geo: str, color: str = "#3547E0") -> go.Figure:
    if geo == "":
        import plotly.express as px
        fig = px.choropleth(df, locations="location", locationmode="country names", color="value",
                            color_continuous_scale=["#EEF1F0", "#9FB3F5", color])
        fig.update_geos(showframe=False, bgcolor="rgba(0,0,0,0)", showcountries=True, countrycolor="#D5DDDB")
        return _style(fig, 440)
    top = df.head(15).sort_values("value")
    fig = go.Figure(go.Bar(x=top["value"], y=top["location"], orientation="h", marker_color=color))
    fig.update_xaxes(title="Relative interest (top region = 100)")
    return _style(fig, 460)


def region_mix(mix: pd.DataFrame, terms: dict[str, str], top: int = 12) -> go.Figure | None:
    """100%-stacked: how each region's searches split across the keywords (all keywords, one search)."""
    if mix.empty:
        return None
    cols = [t for t in terms.values() if t in mix]
    sort_col = terms.get("product") if terms.get("product") in mix else cols[0]
    m = mix.sort_values(sort_col, ascending=False).head(top).iloc[::-1]
    role_of = {t: r for r, t in terms.items()}
    fig = go.Figure()
    for t in cols:
        fig.add_trace(go.Bar(y=m["location"], x=m[t], name=t, orientation="h", marker_color=ROLE_COLORS.get(role_of.get(t))))
    fig.update_layout(barmode="stack")
    fig.update_xaxes(title="Share of the region's searches across these keywords (%)")
    return _style(fig, 90 + 36 * len(m))
