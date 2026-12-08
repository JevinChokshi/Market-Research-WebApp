"""Orchestration: the minimum number of SerpApi searches for a complete study."""
from __future__ import annotations

from typing import Callable

import pandas as pd

from .trends_client import TrendsClient


def estimate_calls(related_roles: list[str], intensity_roles: list[str]) -> int:
    """1 time-series search (all keywords) + 1 regional search (all keywords) + 1 per related/intensity lookup."""
    return 2 + len(related_roles) + len(intensity_roles)


def run_research(
    client: TrendsClient, terms: dict[str, str], params: dict, related_roles: list[str],
    intensity_roles: list[str], say: Callable[[str], None] = lambda m: None,
) -> dict:
    """terms: role -> keyword (max 5, so Google Trends compares all of them on one shared 0-100 scale)."""
    kws = list(terms.values())
    if len(set(kws)) != len(kws) or len(kws) > 5:
        raise ValueError("Keywords must be unique and at most 5.")

    say("Interest over time for all keywords (1 search)…")
    series = client.timeseries(kws, params).reindex(columns=kws).fillna(0.0)
    if series.empty or series.max().max() == 0:
        raise ValueError("Google Trends returned no data. Try broader terms, a longer timeframe or a larger location.")

    say("Regional search mix for all keywords (1 search)…")
    mix = client.compare_regions(kws, params)

    intensity: dict[str, pd.DataFrame] = {}
    for role in intensity_roles:
        if role in terms:
            say(f"Regional interest for '{terms[role]}'…")
            intensity[role] = client.interest_by_region(terms[role], params)

    related: dict[str, dict] = {}
    for role in related_roles:
        if role in terms:
            say(f"Related searches for '{terms[role]}'…")
            related[role] = client.related_queries(terms[role], params)

    return {"series": series, "terms": terms, "params": params, "mix": mix, "intensity": intensity,
            "related": related, "usage": {"live": client.live_calls, "cached": client.cache_hits}}
