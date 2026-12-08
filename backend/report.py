"""Stakeholder deliverables: a self-contained HTML report (print to PDF) and an Excel data pack."""
from __future__ import annotations

import calendar
import html
import io
import json

import numpy as np
import pandas as pd

from frontend import charts as C

LABELS = C.ROLE_LABELS


def _e(x) -> str:
    return html.escape("" if x is None else str(x))


def _fmt(x, f="{:.0f}", suffix=""):
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f.format(x) + suffix


def metrics_frame(M: dict[str, dict]) -> pd.DataFrame:
    rows = []
    for r, m in M.items():
        rows.append({
            "Role": LABELS.get(r, r), "Keyword": m["term"], "Demand score": m["score"], "Rating": m["rating"],
            "Avg interest index": m["avg"], "% of category interest": m["penetration_pct"],
            "Growth vs prior year %": m["growth_pct"], "Growth basis": m["growth_basis"],
            "Trend": m["trend_direction"], "Trend p-value": m["trend_p"], "Trend test": m["trend_method"],
            "Regional breadth %": m["breadth_pct"], "Seasonal range (index pts)": m["seasonal_range"],
            "Peak months": ", ".join(calendar.month_abbr[x] for x in m["peak_months"]),
            "Variation (CV)": m["cv"], "Active periods %": m["active_pct"],
        })
    return pd.DataFrame(rows)


def related_frame(related: dict[str, dict], terms: dict[str, str]) -> pd.DataFrame:
    rows = []
    for role, rel in related.items():
        for kind in ("top", "rising"):
            df = rel.get(kind)
            if df is None or df.empty:
                continue
            for r in df.itertuples():
                rows.append({"Role": LABELS.get(role, role), "Keyword": terms.get(role), "Type": kind.capitalize(),
                             "Related search": r.query, "Value": r.growth if kind == "rising" else r.score})
    return pd.DataFrame(rows, columns=["Role", "Keyword", "Type", "Related search", "Value"])


# ============================================================================ HTML
CSS = """
:root{--ink:#14201F;--muted:#5E6D6B;--line:#D5DDDB;--ultra:#3547E0;--bg:#F4F6F5}
*{box-sizing:border-box} body{font-family:'IBM Plex Sans',system-ui,sans-serif;color:var(--ink);background:var(--bg);margin:0;line-height:1.55}
.wrap{max-width:1050px;margin:0 auto;padding:2.2rem 1.4rem 4rem}
header{border-left:6px solid var(--ultra);padding-left:1.1rem;margin-bottom:1.6rem}
header .k{color:var(--ultra);font-weight:600;margin:0} h1{font-size:2rem;line-height:1.15;margin:.2rem 0 .4rem}
.meta{color:var(--muted);font-size:.93rem}
h2{font-size:1.35rem;margin:2.4rem 0 .6rem;padding-top:.8rem;border-top:1px solid var(--line)} h3{font-size:1.05rem;margin:1.2rem 0 .3rem}
.verdict{display:inline-block;padding:.35rem .8rem;border-radius:4px;font-weight:600;color:#fff;margin:.2rem 0 .6rem}
.v-Favourable{background:#2F8F6B}.v-Mixed{background:#C98A00}.v-Challenged{background:#D6455D}.v-Insufficient{background:#6B7A78}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:.8rem;margin:1rem 0}
.kpi{background:#fff;border:1px solid var(--line);border-radius:6px;padding:.8rem 1rem}.kpi .l{color:var(--muted);font-size:.83rem}.kpi .n{font-size:1.6rem;font-weight:700}.kpi .s{color:var(--muted);font-size:.83rem}
table.t{border-collapse:collapse;width:100%;background:#fff;font-size:.86rem;margin:.6rem 0 1rem}
table.t th{background:#E9EEEC;text-align:left;padding:.45rem .55rem;border-bottom:1px solid var(--line)}table.t td{padding:.4rem .55rem;border-bottom:1px solid #E8EDEB;vertical-align:top}
.scroll{overflow-x:auto}.note{border-left:3px solid #F2A900;background:#FFF7E0;padding:.6rem .9rem;margin:.8rem 0;font-size:.9rem}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:1rem}@media(max-width:800px){.grid2{grid-template-columns:1fr}}
ul{padding-left:1.2rem}.small{font-size:.84rem;color:var(--muted)}
@media print{body{background:#fff}.wrap{max-width:none;padding:0}h2{break-after:avoid}.kpi,table.t,.plot{break-inside:avoid}}
"""


def _table(df: pd.DataFrame) -> str:
    if df is None or df.empty:
        return '<p class="small">No data returned.</p>'
    return '<div class="scroll">' + df.to_html(index=False, border=0, classes="t", escape=True, na_rep="n/a",
                                               float_format=lambda x: f"{x:,.1f}") + "</div>"


def build_html(ctx: dict) -> bytes:
    M, terms, verdict = ctx["M"], ctx["terms"], ctx["verdict"]
    series, a = ctx["series"], ctx["acfg"]
    first = {"v": True}

    def fig(f, caption=""):
        if f is None:
            return ""
        inc = (True if ctx["rcfg"].get("embed_plotly", True) else "cdn") if first["v"] else False
        first["v"] = False
        body = f.to_html(full_html=False, include_plotlyjs=inc, config={"displaylogo": False, "responsive": True})
        return f'<div class="plot">{body}</div>' + (f'<p class="small">{_e(caption)}</p>' if caption else "")

    role_of = {t: r for r, t in terms.items()}
    p, i, c = M.get("product"), M.get("ingredient"), M.get("category")

    def kpi(label, m, extra=""):
        if not m:
            return ""
        return (f'<div class="kpi"><div class="l">{_e(label)}: {_e(m["term"])}</div><div class="n">{_fmt(m["score"])}/100</div>'
                f'<div class="s">{_e(m["rating"])} | growth {_fmt(m["growth_pct"], "{:+.0f}", "%")}{_e(extra)}</div></div>')

    vclass = verdict["label"].split()[0]
    prof = ctx["profile"]
    summary = "".join(f"<li>{_e(x)}</li>" for x in ctx["summary"])
    notes = "".join(f'<div class="note">{_e(n)}</div>' for n in ctx["notes"])

    usp_df = pd.DataFrame([{"USP": r["usp"], "Measured by": r["measured_by"], "Demand score": r["score"],
                            "Growth vs prior year %": r["growth_pct"], "Reading": r["read"]} for r in ctx["usp_rows"]])
    sc_df = pd.DataFrame([{"Criterion": r["criterion"], "Actual": r["actual"], "Weight": r["weight"], "Result": r["result"]}
                          for r in verdict["rows"]])
    sim = ctx["similar"]
    rel = ctx["related"]

    def rel_block(role):
        r = rel.get(role)
        if not r:
            return ""
        def t(df, kind):
            if df is None or df.empty:
                return _table(df)
            if kind == "top":
                return _table(df[["query", "score"]].rename(columns={"query": "Search", "score": "Index (0-100)"}))
            return _table(df[["query", "growth"]].rename(columns={"query": "Search", "growth": "Growth"}))
        return (f'<h3>{_e(LABELS[role])}: {_e(terms[role])}</h3><div class="grid2"><div><b>Top searches</b>{t(r["top"], "top")}</div>'
                f'<div><b>Rising searches</b>{t(r["rising"], "rising")}</div></div>')

    reg = ""
    for role, df in ctx["intensity"].items():
        if not df.empty:
            reg += f"<h3>Where '{_e(terms[role])}' is searched most</h3>" + fig(C.region_intensity(df, ctx["params"]["geo"], C.ROLE_COLORS[role]))
    mixfig = C.region_mix(ctx["mix"], terms)
    sea = ""
    for role in ("product", "ingredient"):
        m = M.get(role)
        if m and m["season_index"] is not None:
            sea += f"<h3>{_e(m['term'])}</h3>" + fig(C.seasonality_bar(m["season_index"], C.ROLE_COLORS[role]))
    sea += fig(C.seasonality_heatmap(M))

    share = C.share_over_time(series, terms)
    cal = a["calibration"]
    w = a["score_weights"]
    rationale = pd.DataFrame([{"Role": LABELS.get(r, r), "Keyword": t, "Why this keyword": ctx["rationale"].get(r, "")} for r, t in terms.items()])

    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Market demand report: {_e(ctx['product'])}</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>{CSS}</style></head><body><div class="wrap">
<header><p class="k">Market demand report</p><h1>{_e(ctx['product'])}</h1>
<div class="meta">{_e(ctx['loc_label'])} | {_e(ctx['tf_label'])} | {_e(ctx['cat_name'])} | {_e(ctx['prop_name'])}<br>
Generated {_e(ctx['generated'])}{(' by ' + _e(ctx['rcfg']['prepared_by'])) if ctx['rcfg'].get('prepared_by') else ''} | Data confidence: {_e(ctx['confidence'])}</div></header>

<h2>Executive summary</h2>
<span class="verdict v-{_e(vclass)}">{_e(verdict['label'])}: {verdict['passed']} of {verdict['evaluated']} criteria met</span>
<ul>{summary}</ul>
<div class="kpis">{kpi('Product', p)}{kpi('Key ingredient', i)}{kpi('Category', c)}</div>
{notes}

<h2>Product and key-ingredient demand</h2>
<p>All keywords were retrieved in a single Google Trends comparison, so they share one scale (the highest point of any keyword is 100).</p>
{fig(C.trend_lines(series, role_of), "Dotted line: the broad category. Solid lines: product, ingredient, substitute and need.")}
{fig(C.growth_bars(M), "Change in average interest, last 12 months versus the 12 months before (or annualised slope when less than 2 years of data).")}
{fig(share, "Each keyword's interest as a percentage of the category keyword's interest, monthly.")}
{fig(C.score_breakdown(M), "Demand score components. Scores are relative to the category keyword; see Methodology.")}
{_table(metrics_frame(M))}

<h2>Product USPs and demand support</h2>
<p>USPs are extracted from the listing text. Each is linked to the keyword that best measures demand for that claim.</p>
{_table(usp_df)}

<h2>Market demand for similar products</h2>
<p>Category demand is measured by '{_e(terms.get('category', ''))}'. Substitute and need keywords show competing routes to the same outcome and the demand driving the purchase.
Related searches show which similar products, forms and questions people search alongside the category and product.</p>
{rel_block('category')}{rel_block('product')}{rel_block('ingredient')}
<h3>Similar and adjacent searches (category and product, combined)</h3>
{_table(sim.rename(columns={'query': 'Search', 'kind': 'Type', 'from': 'Surfaced by', 'score': 'Index', 'growth': 'Growth'})[['Search', 'Type', 'Surfaced by', 'Growth']].head(40) if not sim.empty else sim)}

<h2>Regional view</h2>
{reg}
<h3>Search mix by region (all keywords)</h3>
{fig(mixfig, "How each region's searches split across the keywords. This shows what a region searches for, not how large demand is.") if mixfig else '<p class="small">No regional mix returned.</p>'}

<h2>Seasonality</h2>
{sea if sea else '<p class="small">Seasonality needs at least one year of data.</p>'}

<h2>Scorecard</h2>
{_table(sc_df)}
<p class="small">Verdict bands: Favourable at or above {a['scorecard']['verdict_bands']['favourable']:.0%} of weighted criteria met, Mixed at or above {a['scorecard']['verdict_bands']['mixed']:.0%}, otherwise Challenged. Criteria with no data are excluded.</p>

<h2>Methodology and limitations</h2>
<ul>
<li><b>Data source.</b> Google Trends via SerpApi. Values are relative (0 to 100), not search counts. Scores therefore compare keywords with each other, not absolute volumes.</li>
<li><b>Keyword design.</b> Role-based keywords chosen by an LLM under fixed rules and saved, so the same product and market always reuse the same keywords (plan created {_e(ctx['plan_created'])}, model {_e(ctx['plan_model'])}).</li>
<li><b>Growth.</b> Mean index of the last 12 months versus the prior 12 months. With under two years of data, the annualised Theil-Sen slope is used and labelled.</li>
<li><b>Trend significance.</b> Mann-Kendall test on monthly means (seasonal variant with 3 or more years), significance level {a['trend_alpha']}.</li>
<li><b>Demand score (0 to 100).</b> Weighted mean of: scale {w['scale']:.0%} (share of category interest; full marks at {cal['penetration_full_marks_pct']}%), growth {w['growth']:.0%} (0 at {cal['growth_floor_pct']}%, 100 at +{cal['growth_cap_pct']}%),
regional breadth {w['breadth']:.0%} (share of regions with index of {cal['breadth_region_threshold']} or more; full marks at {cal['breadth_full_marks_pct']}%), evenness {w['evenness']:.0%} (variation over time). Components without data are dropped and weights re-normalised. Strong at {a['rating_bands']['strong']} or more, Moderate at {a['rating_bands']['moderate']} or more.</li>
<li><b>Sampling.</b> Google Trends is sampled, so small differences can appear between pulls on different days. Results in this report are frozen at the time of generation.</li>
<li><b>What search data cannot show.</b> Purchase intent, revenue, price sensitivity or competitor sales. Use alongside sales and survey data.</li>
</ul>
<h3>Keywords used</h3>{_table(rationale)}
<h3>Profile</h3><p class="small">Brand: {_e(prof.brand)} | Type: {_e(prof.product_type)} | Category: {_e(prof.category)} | Ingredients: {_e(', '.join(prof.key_ingredients))} | Need: {_e(prof.primary_need)} | Form: {_e(prof.form_factor)} | Audience: {_e(prof.target_audience)}</p>
</div></body></html>"""
    return doc.encode("utf-8")


# ============================================================================ Excel
def build_excel(ctx: dict) -> bytes:
    M, terms, verdict = ctx["M"], ctx["terms"], ctx["verdict"]
    buf = io.BytesIO()
    summary = pd.DataFrame(
        [("Product", ctx["product"]), ("Market", ctx["loc_label"]), ("Timeframe", ctx["tf_label"]), ("Google category", ctx["cat_name"]),
         ("Search channel", ctx["prop_name"]), ("Generated", ctx["generated"]), ("Data confidence", ctx["confidence"]),
         ("Verdict", f"{verdict['label']} ({verdict['passed']}/{verdict['evaluated']} criteria)")]
        + [("Finding", s) for s in ctx["summary"]] + [("Data note", n) for n in ctx["notes"]], columns=["Item", "Value"])
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        summary.to_excel(xw, sheet_name="Summary", index=False)
        metrics_frame(M).to_excel(xw, sheet_name="Keyword metrics", index=False)
        pd.DataFrame(verdict["rows"]).to_excel(xw, sheet_name="Scorecard", index=False)
        pd.DataFrame(ctx["usp_rows"]).to_excel(xw, sheet_name="USPs", index=False)
        ctx["series"].reset_index().to_excel(xw, sheet_name="Time series", index=False)
        related_frame(ctx["related"], terms).to_excel(xw, sheet_name="Related searches", index=False)
        if not ctx["mix"].empty:
            ctx["mix"].to_excel(xw, sheet_name="Regional mix", index=False)
        for role, df in ctx["intensity"].items():
            if not df.empty:
                df.to_excel(xw, sheet_name=f"Regions - {role}"[:31], index=False)
        pd.DataFrame([{"Setting": "analytics config", "Value": json.dumps(ctx["acfg"], indent=1)}]).to_excel(xw, sheet_name="Method config", index=False)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                width = max((len(str(c.value)) for c in col[:60] if c.value is not None), default=8)
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 70)
    return buf.getvalue()
