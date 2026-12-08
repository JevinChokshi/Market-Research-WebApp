"""
Demand analytics. Every threshold comes from config.yaml (analytics section).

Statistical choices (all standard, all documented in the report):
  * Growth     : last-12-months vs prior-12-months mean index (needs >= ~2 years). With less data the
                 annualised Theil-Sen slope is used and flagged.
  * Trend test : (Seasonal) Mann-Kendall on monthly means + Theil-Sen slope. Reports significance, not just a slope.
  * Seasonality: mean index by calendar month; "range" = peak minus trough in index points.
  * Score      : weighted, calibrated, transparent components (scale, growth, breadth, evenness).
"""
from __future__ import annotations

import calendar
import math

import numpy as np
import pandas as pd

NAN = float("nan")


def _isnan(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x)) or (isinstance(x, (np.floating,)) and np.isnan(x))


def _lin(x, lo, hi) -> float:
    if _isnan(x):
        return NAN
    return float(np.clip((x - lo) / (hi - lo), 0, 1) * 100)


def span_days(s: pd.Series) -> int:
    return int((s.index.max() - s.index.min()).days) if len(s) > 1 else 0


# ------------------------------------------------------------------ growth and trend
def yoy_growth(s: pd.Series, min_base: float) -> float:
    if span_days(s) < 700:
        return NAN
    end = s.index.max()
    recent = s[s.index > end - pd.Timedelta(days=365)]
    prior = s[(s.index > end - pd.Timedelta(days=730)) & (s.index <= end - pd.Timedelta(days=365))]
    if len(prior) < 0.8 * len(recent) or prior.mean() < min_base:
        return NAN
    return float((recent.mean() / prior.mean() - 1) * 100)


def _mk(x) -> tuple[float, float]:
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 3:
        return 0.0, 0.0
    s = float(np.triu(np.sign(x[None, :] - x[:, None]), 1).sum())
    _, counts = np.unique(x, return_counts=True)
    var = (n * (n - 1) * (2 * n + 5) - sum(c * (c - 1) * (2 * c + 5) for c in counts if c > 1)) / 18
    return s, float(var)


def _p_value(s: float, var: float) -> float:
    if var <= 0:
        return 1.0
    z = (s - np.sign(s)) / math.sqrt(var)
    return float(2 * (1 - 0.5 * (1 + math.erf(abs(z) / math.sqrt(2)))))


def trend_test(s: pd.Series, a: dict) -> dict:
    empty = {"method": "n/a", "p": NAN, "sen_pct_yr": NAN, "direction": "insufficient data"}
    if span_days(s) < a["min_days_for_trend"]:
        return empty
    m = s.resample("MS").mean().dropna()
    level = m.mean()
    if len(m) < 12 or level <= 0:
        return empty

    slopes: list[float] = []
    if m.index.year.nunique() >= 3 and len(m) >= 36:  # Hirsch seasonal Kendall: compare same calendar months only
        method, S, V = "Seasonal Mann-Kendall (monthly)", 0.0, 0.0
        for mo in range(1, 13):
            g = m[m.index.month == mo]
            if len(g) < 2:
                continue
            s_, v_ = _mk(g.values)
            S, V = S + s_, V + v_
            yrs, vals = g.index.year.values, g.values
            slopes += [(vals[j] - vals[i]) / (yrs[j] - yrs[i]) for i in range(len(g) - 1) for j in range(i + 1, len(g))]
    else:
        method = "Mann-Kendall (monthly)"
        S, V = _mk(m.values)
        t, v = np.arange(len(m)) / 12.0, m.values
        slopes = [(v[j] - v[i]) / (t[j] - t[i]) for i in range(len(m) - 1) for j in range(i + 1, len(m))]

    p = _p_value(S, V)
    sen = float(np.median(slopes)) if slopes else NAN
    sen_pct = sen / level * 100 if not _isnan(sen) else NAN
    direction = ("rising" if sen > 0 else "falling") if (p < a["trend_alpha"] and not _isnan(sen)) else "no significant trend"
    return {"method": method, "p": p, "sen_pct_yr": sen_pct, "direction": direction}


def seasonality(s: pd.Series, a: dict):
    if span_days(s) < a["min_days_for_trend"] or s.mean() <= 0:
        return None
    idx = (s.groupby(s.index.month).mean() / s.mean() * 100).reindex(range(1, 13))
    return idx, float(idx.max() - idx.min()), [int(m) for m in idx.nlargest(2).index]


# ------------------------------------------------------------------ per keyword analysis
def breadth_pct(df: pd.DataFrame | None, threshold: float) -> float:
    if df is None or df.empty:
        return NAN
    return float((df["value"] >= threshold).mean() * 100)


def score_components(m: dict, a: dict) -> tuple[dict, float, float]:
    cal, w = a["calibration"], a["score_weights"]
    comp = {
        "scale": NAN if m["role"] == "category" else _lin(m["penetration_pct"], 0, cal["penetration_full_marks_pct"]),
        "growth": _lin(m["growth_pct"], cal["growth_floor_pct"], cal["growth_cap_pct"]),
        "breadth": _lin(m["breadth_pct"], 0, cal["breadth_full_marks_pct"]),
        "evenness": NAN if _isnan(m["cv"]) else _lin(cal["cv_worst"] - m["cv"], 0, cal["cv_worst"] - cal["cv_best"]),
    }
    avail = {k: v for k, v in comp.items() if not _isnan(v)}
    tw = sum(w[k] for k in avail)
    score = sum(w[k] * v for k, v in avail.items()) / tw if tw else NAN
    return comp, float(score), float(tw / sum(w.values())) if tw else 0.0


def rating(score: float, a: dict) -> str:
    if _isnan(score):
        return "n/a"
    b = a["rating_bands"]
    return "Strong" if score >= b["strong"] else "Moderate" if score >= b["moderate"] else "Weak"


def analyze(series: pd.DataFrame, terms: dict[str, str], intensity: dict[str, pd.DataFrame], a: dict) -> dict[str, dict]:
    cat_term = terms.get("category")
    cat_avg = series[cat_term].mean() if cat_term in series else NAN
    out: dict[str, dict] = {}
    for role, term in terms.items():
        s = series[term]
        yoy = yoy_growth(s, a["min_baseline_index"])
        tt = trend_test(s, a)
        if not _isnan(yoy):
            growth, basis = yoy, "last 12 months vs prior 12 months"
        elif not _isnan(tt["sen_pct_yr"]):
            growth, basis = tt["sen_pct_yr"], "annualised trend slope (under 2 years of data)"
        else:
            growth, basis = NAN, "insufficient data"

        long_enough = span_days(s) >= a["min_days_for_trend"]
        base = s.resample("MS").mean() if long_enough else s
        cv = float(base.std() / base.mean()) if base.mean() > 0 else NAN
        sea = seasonality(s, a)
        m = {
            "role": role, "term": term, "avg": float(s.mean()), "peak": float(s.max()),
            "active_pct": float((s > 0).mean() * 100),
            "penetration_pct": 100.0 if role == "category" else (float(s.mean() / cat_avg * 100) if cat_avg and cat_avg > 0 else NAN),
            "yoy_pct": yoy, "growth_pct": growth, "growth_basis": basis,
            "trend_direction": tt["direction"], "trend_p": tt["p"], "trend_method": tt["method"], "sen_pct_yr": tt["sen_pct_yr"],
            "cv": cv,
            "seasonal_range": sea[1] if sea else NAN, "peak_months": sea[2] if sea else [],
            "season_index": sea[0] if sea else None,
            "breadth_pct": breadth_pct(intensity.get(role), a["calibration"]["breadth_region_threshold"]),
            "days": span_days(s),
        }
        comp, score, coverage = score_components(m, a)
        m.update(components=comp, score=score, score_coverage=coverage, rating=rating(score, a))
        out[role] = m
    return out


# ------------------------------------------------------------------ scorecard and verdict
_OPS = {">=": lambda x, y: x >= y, "<=": lambda x, y: x <= y, ">": lambda x, y: x > y, "<": lambda x, y: x < y}


def scorecard(M: dict[str, dict], a: dict) -> dict:
    rows, w_pass, w_total = [], 0.0, 0.0
    for c in a["scorecard"]["criteria"]:
        role, field = c["metric"].split(".")
        val = M.get(role, {}).get(field, NAN)
        label = c["label"].format(value=c["value"])
        if _isnan(val):
            rows.append({"criterion": label, "actual": NAN, "weight": c["weight"], "result": "n/a"})
            continue
        ok = bool(_OPS[c["op"]](val, c["value"]))
        w_total += c["weight"]
        w_pass += c["weight"] if ok else 0
        rows.append({"criterion": label, "actual": float(val), "weight": c["weight"], "result": "Pass" if ok else "Fail"})
    share = w_pass / w_total if w_total else NAN
    b = a["scorecard"]["verdict_bands"]
    label = "Insufficient data" if _isnan(share) else "Favourable" if share >= b["favourable"] else "Mixed" if share >= b["mixed"] else "Challenged"
    return {"rows": rows, "share": share, "label": label,
            "passed": sum(r["result"] == "Pass" for r in rows), "evaluated": sum(r["result"] != "n/a" for r in rows)}


def usp_table(usps, M: dict[str, dict], a: dict) -> list[dict]:
    band, rows = a["stable_band_pct"], []
    for u in usps:
        m = M.get(u.measured_by)
        if not m or _isnan(m["growth_pct"]):
            read = "Not measurable with search data" if not m else "Not enough history to judge"
        elif m["growth_pct"] >= band and m["trend_direction"] != "falling":
            read = "Demand rising: supports this USP"
        elif m["growth_pct"] <= -band:
            read = "Demand falling: weak support"
        else:
            read = "Demand stable: neutral support"
        rows.append({"usp": u.claim, "measured_by": f"{m['term']} ({u.measured_by})" if m else "none",
                     "score": m["score"] if m else NAN, "growth_pct": m["growth_pct"] if m else NAN, "read": read})
    return rows


# ------------------------------------------------------------------ quality checks and narrative
def data_quality(M: dict[str, dict], a: dict) -> tuple[list[str], str]:
    notes: list[str] = []
    days = max((m["days"] for m in M.values()), default=0)
    dc = a["data_confidence"]
    conf = "High" if days >= dc["high_min_days"] else "Medium" if days >= dc["medium_min_days"] else "Low"
    if days < a["min_days_for_trend"]:
        notes.append("The window is under a year: trend tests and seasonality are skipped. Use 'Past 5 years' for stakeholder-grade results.")
    elif days < 700:
        notes.append("Under two years of data: growth uses the annualised trend slope instead of year-on-year change.")
    cat, prod = M.get("category"), M.get("product")
    if cat and prod and prod["avg"] > cat["avg"]:
        notes.append(f"'{prod['term']}' out-searches the category keyword '{cat['term']}'. The category keyword is too narrow: replace it with a broader term.")
    for m in M.values():
        if m["active_pct"] < dc["min_active_pct"]:
            notes.append(f"'{m['term']}' has search data in only {m['active_pct']:.0f}% of periods. Treat its trend as unreliable or replace it.")
            if conf == "High":
                conf = "Medium"
    return notes, conf


def _fmt(x, f="{:+.0f}%"):
    return "n/a" if _isnan(x) else f.format(x)


def _trend_phrase(m: dict) -> str:
    g = m["growth_pct"]
    if _isnan(g):
        return "has too little history to judge a trend"
    sig = {"rising": "a statistically significant upward trend", "falling": "a statistically significant downward trend"}.get(
        m["trend_direction"], "no statistically significant trend")
    return f"is {_fmt(g)} versus the prior year ({m['growth_basis']}), with {sig}"


def executive_summary(M: dict[str, dict], verdict: dict, a: dict, context: dict) -> list[str]:
    out: list[str] = []
    p, i, c, n, sub = (M.get(k) for k in ("product", "ingredient", "category", "need", "substitute"))
    if verdict["evaluated"]:
        out.append(f"Verdict: {verdict['label']}. The product meets {verdict['passed']} of {verdict['evaluated']} demand criteria.")
    if p:
        out.append(f"Product demand ('{p['term']}') scores {p['score']:.0f}/100 ({p['rating']}) and {_trend_phrase(p)}.")
        if not _isnan(p["penetration_pct"]):
            out.append(f"It captures about {p['penetration_pct']:.0f}% of the search interest of the broader category.")
    if i:
        out.append(f"Key-ingredient demand ('{i['term']}') scores {i['score']:.0f}/100 ({i['rating']}) and {_trend_phrase(i)}.")
    if c:
        out.append(f"Category demand ('{c['term']}') {_trend_phrase(c)}.")
    if sub and c and not _isnan(sub["penetration_pct"]):
        out.append(f"Substitute route '{sub['term']}' draws {sub['penetration_pct']:.0f}% of category interest and {_trend_phrase(sub)}.")
    if n:
        out.append(f"Underlying need ('{n['term']}') {_trend_phrase(n)}.")
    if p and p["peak_months"] and not _isnan(p["seasonal_range"]):
        months = " and ".join(calendar.month_name[x] for x in p["peak_months"])
        if p["seasonal_range"] > 40:
            tone = "strongly seasonal" if p["seasonal_range"] > 80 else "moderately seasonal"
            out.append(f"Product demand is {tone}; it peaks in {months}.")
        else:
            out.append("Product demand shows no material seasonality.")
    top = context.get("top_region")
    if top:
        out.append(f"Strongest regional interest for the product: {top}.")
    return out


def similar_searches(related: dict[str, dict], terms: dict[str, str], roles=("category", "product")) -> pd.DataFrame:
    """Union of top and rising related queries for the category and product (similar products and adjacent demand)."""
    rows = []
    for role in roles:
        rel = related.get(role)
        if not rel:
            continue
        for kind in ("top", "rising"):
            df = rel.get(kind)
            if df is None or df.empty:
                continue
            for r in df.itertuples():
                rows.append({"query": r.query, "kind": kind, "from": terms.get(role, role), "score": r.score, "growth": r.growth})
    if not rows:
        return pd.DataFrame(columns=["query", "kind", "from", "score", "growth"])
    out = pd.DataFrame(rows)
    own = {t.lower() for t in terms.values()}
    return out[~out["query"].str.lower().isin(own)].drop_duplicates(["query", "kind"]).reset_index(drop=True)
