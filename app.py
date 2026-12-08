"""Market Pulse: Streamlit front end. Run with:  streamlit run app.py"""
from __future__ import annotations

import calendar
import datetime as dt
import re

import numpy as np
import pandas as pd
import streamlit as st

from backend import analytics as A
from backend.config import CACHE_DIR, PLAN_DIR, get_api_keys, load_config
from backend.keyword_generator import clean_term, generate_keyword_plan
from backend.pipeline import estimate_calls, run_research
from backend.report import build_excel, build_html
from backend.trends_client import SerpApiError, TrendsClient
from frontend import charts as C
from frontend.styles import card, chips, hero, inject_css, insights_card, note

cfg = load_config()
env_keys = get_api_keys()
tcfg, lcfg, acfg, rcfg = cfg["trends"], cfg["llm"], cfg["analytics"], cfg["research"]
ROLES = rcfg["keyword_roles"]
ROLE_IDS = [r["id"] for r in ROLES]
LABEL = {r["id"]: r["label"] for r in ROLES}

st.set_page_config(page_title=cfg["app"]["title"], page_icon="📈", layout="wide")
inject_css()


def pct(x, f="{:+.0f}%") -> str:
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f.format(x)


def idx_of(options: list[str], value: str) -> int:
    return options.index(value) if value in options else 0


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.markdown(f"### {cfg['app']['title']}")
    with st.expander("API keys", expanded=not (env_keys["gemini"] and env_keys["serpapi"])):
        gem_in = st.text_input("Gemini API key", type="password", placeholder="Loaded from .env" if env_keys["gemini"] else "")
        ser_in = st.text_input("SerpApi key", type="password", placeholder="Loaded from .env" if env_keys["serpapi"] else "")
    gemini_key, serp_key = gem_in.strip() or env_keys["gemini"], ser_in.strip() or env_keys["serpapi"]

    st.markdown("### Market")
    locs = list(cfg["locations"]) + ["Custom code…"]
    loc_name = st.selectbox("Location", locs, index=idx_of(locs, tcfg["default_location"]))
    if loc_name == "Custom code…":
        geo = st.text_input("Geo code", value="IN", help="Country (US) or region (US-CA, IN-MH). Empty = worldwide.").strip().upper()
        loc_label = geo or "Worldwide"
    else:
        geo, loc_label = cfg["locations"][loc_name], loc_name

    tfs = list(cfg["timeframes"]) + ["Custom range…"]
    tf_name = st.selectbox("Timeframe", tfs, index=idx_of(tfs, tcfg["default_timeframe"]),
                           help="Use 5 years or more for statistically valid trends and seasonality.")
    if tf_name == "Custom range…":
        today = dt.date.today()
        rng = st.date_input("Date range", value=(today - dt.timedelta(days=5 * 365), today), max_value=today)
        if isinstance(rng, tuple) and len(rng) == 2:
            date_param, tf_label = f"{rng[0]:%Y-%m-%d} {rng[1]:%Y-%m-%d}", f"{rng[0]:%d %b %Y} to {rng[1]:%d %b %Y}"
        else:
            date_param, tf_label = cfg["timeframes"]["Past 5 years"], "Past 5 years"
    else:
        date_param, tf_label = cfg["timeframes"][tf_name], tf_name

    cats = list(cfg["categories"])
    cat_name = st.selectbox("Google category", cats, index=idx_of(cats, tcfg["default_category"]),
                            help="Narrowing the category removes ambiguous meanings of a keyword.")
    props = list(cfg["properties"])
    prop_name = st.selectbox("Search channel", props, index=idx_of(props, tcfg["default_property"]))

    st.markdown("### Research depth")
    n_kw = st.radio("Keyword set", [5, 4], format_func=lambda n: "5 keywords (full)" if n == 5 else "4 keywords (no substitute)", horizontal=False)
    related_roles = st.multiselect("Related searches for", ROLE_IDS, default=tcfg["related_roles"], format_func=LABEL.get)
    intensity_roles = st.multiselect("Regional interest for", ROLE_IDS, default=tcfg["regional_intensity_roles"], format_func=LABEL.get)
    smooth = st.select_slider("Chart smoothing (periods)", options=[1, 2, 4, 8], value=1)
    st.caption(f"About {estimate_calls(related_roles, intensity_roles)} SerpApi searches per run (all keywords share one time-series "
               f"search and one regional search). Cached for {tcfg['cache_ttl_hours']} h, so repeats are free.")

params = {"geo": geo, "date": date_param, "cat": cfg["categories"][cat_name], "gprop": cfg["properties"][prop_name]}
active_roles = [r for r in ROLES if not (n_kw == 4 and r["optional"])]


def get_client() -> TrendsClient:
    return TrendsClient(serp_key, CACHE_DIR, tcfg["cache_ttl_hours"], tcfg["request_pause_seconds"])


# ------------------------------------------------------------------ step 1: keywords
product = st.text_input("Product", value=st.session_state.get("product", cfg["app"]["default_product"]),
                        placeholder="A product name or a full listing title")

if "plan" not in st.session_state:
    hero(cfg["app"]["title"], product or "Enter a product", cfg["app"]["tagline"])

b1, b2 = st.columns([1, 2.2])
force = b2.checkbox("Ignore the saved keyword plan and generate a new one", value=False,
                    help="The same product and market normally reuse the saved plan, so results stay identical between runs.")
if b1.button("Generate keywords", type="primary", disabled=not product.strip()):
    try:
        with st.spinner("Designing the keyword set…"):
            out = generate_keyword_plan(product.strip(), gemini_key, loc_label, active_roles, PLAN_DIR, lcfg["model"],
                                        lcfg.get("fallback_models", []), lcfg["temperature"], lcfg["seed"],
                                        lcfg["cache_plans"], force)
        plan = out["plan"]
        st.session_state.update(
            product=product.strip(), plan=plan, plan_model=out["model"], plan_created=out["created"], plan_cached=out["from_cache"],
            kw_df=pd.DataFrame([{"role": k.role, "keyword": k.term, "why": k.rationale} for k in plan.keywords]),
        )
        st.session_state.pop("results", None)
        st.session_state.pop("reports", None)
        st.session_state.pop("kw_editor", None)
        st.rerun()
    except Exception as e:
        st.error(str(e))

if "plan" in st.session_state:
    plan = st.session_state.plan
    p = plan.profile
    hero(cfg["app"]["title"], st.session_state.product, f"{loc_label}  |  {tf_label}  |  {cat_name}  |  {prop_name}")
    chips([("Type", p.product_type), ("Category", p.category), ("Ingredients", ", ".join(p.key_ingredients)),
           ("Need", p.primary_need), ("Form", p.form_factor), ("Audience", p.target_audience)])
    st.markdown("#### Keyword set")
    src = "Saved plan reused" if st.session_state.plan_cached else "New plan"
    st.caption(f"{src} (created {st.session_state.plan_created}, {st.session_state.plan_model}). One keyword per role. "
               "Edit a term if you know a better phrase; avoid + , and quotes.")
    edited = st.data_editor(
        st.session_state.kw_df, key="kw_editor", num_rows="fixed", hide_index=True, width="stretch",
        disabled=["role", "why"],
        column_config={"role": st.column_config.TextColumn("Role", width="small"),
                       "keyword": st.column_config.TextColumn("Keyword", width="medium"),
                       "why": st.column_config.TextColumn("What it measures", width="large")},
    )
    terms = {r: clean_term(k) for r, k in zip(edited["role"], edited["keyword"]) if isinstance(k, str) and clean_term(k)}

    if st.button(f"Fetch Google Trends data ({len(terms)} keywords)", type="primary", disabled=len(terms) < 2):
        if not serp_key:
            st.error("Add a SerpApi key in the sidebar or in .env.")
        else:
            try:
                client = get_client()
                with st.status("Collecting Google Trends data…", expanded=True) as status:
                    res = run_research(client, terms, params, related_roles, intensity_roles, say=lambda m: st.write(m))
                    status.update(label=f"Done: {client.live_calls} live searches, {client.cache_hits} from cache.", state="complete")
                res.update(loc_label=loc_label, tf_label=tf_label, cat_name=cat_name, prop_name=prop_name)
                st.session_state.results = res
                st.session_state.pop("reports", None)
            except (SerpApiError, ValueError) as e:
                st.error(str(e))

# ------------------------------------------------------------------ step 2: dashboard
res = st.session_state.get("results")
if res:
    series, terms, params_r = res["series"], res["terms"], res["params"]
    role_of = {t: r for r, t in terms.items()}
    M = A.analyze(series, terms, res["intensity"], acfg)
    verdict = A.scorecard(M, acfg)
    usp_rows = A.usp_table(st.session_state.plan.profile.usps, M, acfg)
    notes, confidence = A.data_quality(M, acfg)
    prod, ing, cat = M.get("product"), M.get("ingredient"), M.get("category")

    top_region = ""
    pr = res["intensity"].get("product")
    if pr is not None and not pr.empty:
        top_region = f"{pr.iloc[0]['location']} (then {', '.join(pr['location'].iloc[1:3])})"
    summary = A.executive_summary(M, verdict, acfg, {"top_region": top_region})
    similar = A.similar_searches(res["related"], terms)

    st.divider()
    g1, g2, g3 = st.columns([1, 1, 1.6])
    with g1:
        if prod:
            st.plotly_chart(C.gauge(prod["score"], "Product demand score"), width="stretch")
            st.caption(f"{prod['rating']}. '{prod['term']}'")
    with g2:
        if ing:
            st.plotly_chart(C.gauge(ing["score"], "Key-ingredient demand score"), width="stretch")
            st.caption(f"{ing['rating']}. '{ing['term']}'")
    with g3:
        title = f"{verdict['label']}: {verdict['passed']} of {verdict['evaluated']} criteria met" if verdict["evaluated"] else "Not enough data for a verdict"
        st.markdown(insights_card(title, summary[1:] if verdict["evaluated"] else summary), unsafe_allow_html=True)

    k = st.columns(5)
    k[0].markdown(card("Product growth", pct(prod["growth_pct"]) if prod else "n/a",
                       f"{prod['trend_direction']} (vs prior year)" if prod else "", "up" if prod and prod["growth_pct"] > 0 else "down" if prod and prod["growth_pct"] < 0 else ""), unsafe_allow_html=True)
    k[1].markdown(card("Ingredient growth", pct(ing["growth_pct"]) if ing else "n/a",
                       f"{ing['trend_direction']} (vs prior year)" if ing else "", "up" if ing and ing["growth_pct"] > 0 else "down" if ing and ing["growth_pct"] < 0 else ""), unsafe_allow_html=True)
    k[2].markdown(card("Product share of category", pct(prod["penetration_pct"], "{:.0f}%") if prod else "n/a",
                       f"of '{cat['term']}' interest" if cat else "", "accent"), unsafe_allow_html=True)
    seasonal = prod and prod["peak_months"] and not np.isnan(prod["seasonal_range"]) and prod["seasonal_range"] > 40
    k[3].markdown(card("Product peak season", " & ".join(calendar.month_abbr[m] for m in prod["peak_months"]) if seasonal else "No clear season",
                       f"range {prod['seasonal_range']:.0f} index pts" if prod and not np.isnan(prod["seasonal_range"]) else "needs 12+ months", "accent"), unsafe_allow_html=True)
    k[4].markdown(card("Top region for product", pr.iloc[0]["location"] if pr is not None and not pr.empty else "n/a",
                       "regional interest" if pr is not None and not pr.empty else "enable regional interest", "accent"), unsafe_allow_html=True)

    for n in notes:
        note(n)

    tabs = st.tabs(["Overview", "Product and ingredient", "USP analysis", "Market and similar products",
                    "Related searches", "Regions", "Seasonality", "Scorecard and method", "Report"])
    t_over, t_pi, t_usp, t_mkt, t_rel, t_reg, t_sea, t_sc, t_rep = tabs

    def metric_table(roles):
        rows = [{"Role": LABEL[r], "Keyword": M[r]["term"], "Score": M[r]["score"], "Rating": M[r]["rating"],
                 "Avg index": M[r]["avg"], "% of category": M[r]["penetration_pct"], "Growth %": M[r]["growth_pct"],
                 "Trend": M[r]["trend_direction"], "p-value": M[r]["trend_p"], "Breadth %": M[r]["breadth_pct"]}
                for r in roles if r in M]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
            "Score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%.0f"),
            "Avg index": st.column_config.NumberColumn(format="%.1f"), "% of category": st.column_config.NumberColumn(format="%.0f"),
            "Growth %": st.column_config.NumberColumn(format="%+.1f"), "p-value": st.column_config.NumberColumn(format="%.3f"),
            "Breadth %": st.column_config.NumberColumn(format="%.0f")})

    with t_over:
        st.markdown("#### Demand over time, all keywords on one scale")
        st.plotly_chart(C.trend_lines(series, role_of, smooth), width="stretch")
        a1, a2 = st.columns(2)
        with a1:
            st.markdown("#### Change versus prior year")
            st.plotly_chart(C.growth_bars(M), width="stretch")
        with a2:
            sh = C.share_over_time(series, terms)
            if sh:
                st.markdown("#### Share of category interest")
                st.plotly_chart(sh, width="stretch")

    with t_pi:
        st.markdown("#### Product and key ingredient")
        metric_table(["product", "ingredient"])
        st.plotly_chart(C.score_breakdown(M, ("product", "ingredient")), width="stretch")
        st.caption("Scale: share of category interest. Growth: change vs prior year. Breadth: share of regions with meaningful interest "
                   "(product only unless regional interest is enabled for the ingredient). Evenness: stability over time.")

    with t_usp:
        st.markdown("#### What makes this product a candidate")
        if usp_rows:
            st.dataframe(pd.DataFrame(usp_rows).rename(columns={"usp": "USP", "measured_by": "Measured by", "score": "Demand score",
                                                                "growth_pct": "Growth %", "read": "Reading"}),
                         hide_index=True, width="stretch", column_config={
                "Demand score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f"),
                "Growth %": st.column_config.NumberColumn(format="%+.1f")})
            st.caption("USPs come from the listing text. Each is tied to the keyword that best captures demand for that claim.")
        else:
            st.info("No USPs were extracted from this listing.")

    with t_mkt:
        st.markdown("#### Demand for the category and similar routes")
        metric_table(["category", "substitute", "need"])
        sim_view = similar[similar["kind"] == "rising"].head(15) if not similar.empty else similar
        if not similar.empty:
            c1, c2 = st.columns(2)
            c1.markdown("#### Similar products and searches (top)")
            c1.dataframe(similar[similar["kind"] == "top"][["query", "from", "score"]].rename(columns={"query": "Search", "from": "Surfaced by", "score": "Index"}).head(20),
                         hide_index=True, width="stretch")
            c2.markdown("#### Emerging similar searches (rising)")
            c2.dataframe(sim_view[["query", "from", "growth"]].rename(columns={"query": "Search", "from": "Surfaced by", "growth": "Growth"}),
                         hide_index=True, width="stretch")
        else:
            st.info("Enable related searches for the category and product in the sidebar to see similar products.")

    with t_rel:
        st.markdown("#### Top and rising searches for the product and its category")
        cc = st.columns(2)
        for col, role in zip(cc, ("product", "category")):
            r = res["related"].get(role)
            col.markdown(f"##### {LABEL[role]}: {terms.get(role, '')}")
            if r is None:
                col.caption("Not fetched. Enable it under 'Related searches for' in the sidebar.")
                continue
            col.markdown("**Top searches**")
            if r["top"].empty:
                col.caption("None returned.")
            else:
                col.dataframe(r["top"][["query", "score"]].rename(columns={"query": "Search", "score": "Index (0-100)"}), hide_index=True, width="stretch")
            col.markdown("**Rising searches**")
            if r["rising"].empty:
                col.caption("None returned.")
            else:
                col.dataframe(r["rising"][["query", "growth"]].rename(columns={"query": "Search", "growth": "Growth"}), hide_index=True, width="stretch")
        with st.expander("Other keywords"):
            other = st.selectbox("Keyword", [r for r in terms if r not in ("product", "category")], format_func=lambda r: f"{LABEL[r]}: {terms[r]}")
            if other:
                if other not in res["related"]:
                    if st.button("Fetch related searches (1 search)", key="rel_btn"):
                        try:
                            res["related"][other] = get_client().related_queries(terms[other], params_r)
                            st.rerun()
                        except SerpApiError as e:
                            st.error(str(e))
                else:
                    r = res["related"][other]
                    x1, x2 = st.columns(2)
                    x1.dataframe(r["top"], hide_index=True, width="stretch")
                    x2.dataframe(r["rising"], hide_index=True, width="stretch")

    with t_reg:
        if res["intensity"]:
            role_sel = st.selectbox("Regional interest for", list(res["intensity"]), format_func=lambda r: f"{LABEL[r]}: {terms[r]}")
            rdf = res["intensity"][role_sel]
            if rdf.empty:
                note("Google returned no regional breakdown for this keyword.")
            else:
                st.plotly_chart(C.region_intensity(rdf, params_r["geo"], C.ROLE_COLORS[role_sel]), width="stretch")
        mixfig = C.region_mix(res["mix"], terms)
        st.markdown("#### What each region searches for (all keywords, one search)")
        if mixfig:
            st.plotly_chart(mixfig, width="stretch")
            st.caption("Each bar is 100% of the region's searches across these keywords. It shows the mix, not the size of demand.")
            with st.expander("Table"):
                st.dataframe(res["mix"], hide_index=True, width="stretch")
        else:
            note("Google returned no regional mix for this location level.")

    with t_sea:
        if prod and prod["season_index"] is not None:
            s1, s2 = st.columns(2)
            s1.markdown(f"#### {terms['product']}")
            s1.plotly_chart(C.seasonality_bar(prod["season_index"], C.ROLE_COLORS["product"]), width="stretch")
            if ing and ing["season_index"] is not None:
                s2.markdown(f"#### {terms['ingredient']}")
                s2.plotly_chart(C.seasonality_bar(ing["season_index"], C.ROLE_COLORS["ingredient"]), width="stretch")
            hm = C.seasonality_heatmap(M)
            if hm:
                st.markdown("#### All keywords")
                st.plotly_chart(hm, width="stretch")
        else:
            note("Seasonality needs at least one year of data. Choose 'Past 5 years' and fetch again.")

    with t_sc:
        st.markdown("#### Scorecard")
        sc = pd.DataFrame(verdict["rows"]).rename(columns={"criterion": "Criterion", "actual": "Actual", "weight": "Weight", "result": "Result"})
        st.dataframe(sc, hide_index=True, width="stretch", column_config={"Actual": st.column_config.NumberColumn(format="%.1f")})
        st.caption(f"Verdict: {verdict['label']}. Favourable at {acfg['scorecard']['verdict_bands']['favourable']:.0%}+ of weighted criteria, "
                   f"Mixed at {acfg['scorecard']['verdict_bands']['mixed']:.0%}+. Criteria without data are excluded. Thresholds are set in config.yaml.")
        st.markdown("#### Score components")
        comp_rows = []
        for r, m in M.items():
            comp_rows.append({"Keyword": m["term"], **{k.capitalize(): v for k, v in m["components"].items()},
                              "Score": m["score"], "Coverage": m["score_coverage"] * 100})
        st.dataframe(pd.DataFrame(comp_rows), hide_index=True, width="stretch", column_config={
            c: st.column_config.NumberColumn(format="%.0f") for c in ["Scale", "Growth", "Breadth", "Evenness", "Score", "Coverage"]})
        w, cal = acfg["score_weights"], acfg["calibration"]
        st.markdown(f"""
**Method**
- Data confidence: **{confidence}**. Google Trends values are relative (0-100), not search counts, so scores compare keywords with each other.
- All keywords are fetched in **one** comparison, so they share a single scale. The keyword plan is saved, so the same product and market always use the same keywords.
- **Growth**: last 12 months versus the 12 months before. **Trend significance**: (seasonal) Mann-Kendall on monthly means at alpha {acfg['trend_alpha']}.
- **Score** = scale {w['scale']:.0%} (full marks at {cal['penetration_full_marks_pct']}% of category interest) + growth {w['growth']:.0%} ({cal['growth_floor_pct']}% scores 0, +{cal['growth_cap_pct']}% scores 100)
  + breadth {w['breadth']:.0%} (regions at index {cal['breadth_region_threshold']}+; full marks at {cal['breadth_full_marks_pct']}%) + evenness {w['evenness']:.0%}. Missing components are dropped and weights re-normalised.
- Searches this run: {res['usage']['live']} live, {res['usage']['cached']} cached.
""")

    with t_rep:
        st.markdown("#### Stakeholder report")
        st.caption("The HTML report is self-contained and opens in any browser (use Print > Save as PDF for a PDF). "
                   "The Excel pack holds every table behind the charts.")
        if st.button("Build report", type="primary"):
            plan_obj = st.session_state.plan
            ctx = {
                "product": st.session_state.product, "profile": plan_obj.profile, "terms": terms,
                "rationale": {k.role: k.rationale for k in plan_obj.keywords},
                "series": series, "mix": res["mix"], "intensity": res["intensity"], "related": res["related"],
                "params": params_r, "M": M, "verdict": verdict, "usp_rows": usp_rows, "summary": summary,
                "notes": notes, "confidence": confidence, "similar": similar, "acfg": acfg, "rcfg": cfg["report"],
                "loc_label": res["loc_label"], "tf_label": res["tf_label"], "cat_name": res["cat_name"], "prop_name": res["prop_name"],
                "generated": dt.datetime.now().strftime("%d %b %Y %H:%M"),
                "plan_created": st.session_state.plan_created, "plan_model": st.session_state.plan_model,
            }
            with st.spinner("Building report…"):
                st.session_state.reports = {"html": build_html(ctx), "xlsx": build_excel(ctx)}
        rep = st.session_state.get("reports")
        if rep:
            slug = re.sub(r"[^a-z0-9]+", "-", st.session_state.product.lower()).strip("-")[:50]
            d1, d2 = st.columns(2)
            d1.download_button("Download report (HTML)", rep["html"], f"market-demand-{slug}.html", "text/html", type="primary")
            d2.download_button("Download data pack (Excel)", rep["xlsx"], f"market-demand-data-{slug}.xlsx",
                               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
