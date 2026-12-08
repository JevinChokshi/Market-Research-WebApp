"""SerpApi Google Trends client with on-disk caching (protects your free quota)."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Sequence

import pandas as pd
import requests

SERP_URL = "https://serpapi.com/search.json"


class SerpApiError(RuntimeError):
    pass


class TrendsClient:
    def __init__(self, api_key: str, cache_dir: Path, ttl_hours: float = 24, pause: float = 0.4, timeout: int = 60):
        if not api_key:
            raise SerpApiError("SerpApi key is missing.")
        self.api_key = api_key
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.ttl = ttl_hours * 3600
        self.pause = pause
        self.timeout = timeout
        self.live_calls = 0
        self.cache_hits = 0

    # ------------------------------------------------------------------ core
    def _get(self, params: dict) -> dict:
        params = {"engine": "google_trends", "hl": "en", **{k: v for k, v in params.items() if v not in (None, "")}}
        key = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()
        path = self.cache_dir / f"{key}.json"

        if self.ttl > 0 and path.exists() and (time.time() - path.stat().st_mtime) < self.ttl:
            self.cache_hits += 1
            return json.loads(path.read_text(encoding="utf-8"))

        try:
            r = requests.get(SERP_URL, params={**params, "api_key": self.api_key}, timeout=self.timeout)
        except requests.RequestException as e:
            raise SerpApiError(f"Network error talking to SerpApi: {e}") from e

        if r.status_code in (401, 403):
            raise SerpApiError("SerpApi rejected the API key (401/403). Check SERPAPI_API_KEY.")
        if r.status_code == 429:
            raise SerpApiError("SerpApi rate limit or monthly quota reached (429).")
        try:
            data = r.json()
        except ValueError as e:
            raise SerpApiError(f"SerpApi returned non-JSON (HTTP {r.status_code}).") from e

        self.live_calls += 1
        time.sleep(self.pause)

        if "error" in data:
            msg = str(data["error"])
            if "hasn't returned any results" in msg or "no results" in msg.lower():
                data = {"_empty": True, "error": msg}
            else:
                raise SerpApiError(msg)

        path.write_text(json.dumps(data), encoding="utf-8")
        return data

    @staticmethod
    def _p(params: dict) -> dict:
        return {"geo": params.get("geo"), "date": params.get("date"), "cat": params.get("cat") or None,
                "gprop": params.get("gprop")}

    # ------------------------------------------------------------ time series
    def timeseries(self, keywords: Sequence[str], params: dict) -> pd.DataFrame:
        """Interest over time for up to 5 keywords (relative to each other, 0-100)."""
        kws = list(keywords)
        data = self._get({**self._p(params), "q": ",".join(kws), "data_type": "TIMESERIES"})
        timeline = (data.get("interest_over_time") or {}).get("timeline_data", [])
        rows = []
        for point in timeline:
            values = point.get("values", [])
            # drop Google's incomplete trailing period; it would fake a demand crash
            if point.get("partial_data") or any(v.get("partial_data") for v in values):
                continue
            row = {"date": pd.to_datetime(int(point["timestamp"]), unit="s")}
            for i, kw in enumerate(kws):  # positional mapping; Google may alter casing in the echo
                v = values[i] if i < len(values) else {}
                row[kw] = pd.to_numeric(v.get("extracted_value", 0), errors="coerce")
            rows.append(row)
        if not rows:
            return pd.DataFrame(columns=kws, index=pd.DatetimeIndex([], name="date"), dtype=float)
        return pd.DataFrame(rows).set_index("date").fillna(0.0).astype(float)

    # ------------------------------------------------------------- related
    def related_queries(self, keyword: str, params: dict) -> dict[str, pd.DataFrame]:
        data = self._get({**self._p(params), "q": keyword, "data_type": "RELATED_QUERIES"})
        rq = data.get("related_queries") or {}

        def to_df(items):
            return pd.DataFrame(
                [{"query": i.get("query"), "growth": i.get("value"), "score": i.get("extracted_value")}
                 for i in (items or [])]
            )

        return {"top": to_df(rq.get("top")), "rising": to_df(rq.get("rising"))}

    # ------------------------------------------------------------- regions
    @staticmethod
    def _region_level(geo: str) -> str:
        return "COUNTRY" if geo == "" else ("REGION" if "-" not in geo else "CITY")

    def compare_regions(self, keywords: Sequence[str], params: dict) -> pd.DataFrame:
        """ONE search, all keywords: how each region's searches split across the keywords (rows sum to ~100)."""
        kws = list(keywords)
        data = self._get({**self._p(params), "q": ",".join(kws), "data_type": "GEO_MAP",
                          "region": self._region_level(params.get("geo") or "")})
        rows = []
        for it in data.get("compared_breakdown_by_region") or []:
            row = {"location": it.get("location"), "geo": it.get("geo")}
            for i, kw in enumerate(kws):
                vals = it.get("values", [])
                row[kw] = pd.to_numeric(vals[i].get("extracted_value", 0), errors="coerce") if i < len(vals) else 0.0
            rows.append(row)
        return pd.DataFrame(rows).fillna(0.0) if rows else pd.DataFrame(columns=["location", "geo", *kws])

    def interest_by_region(self, keyword: str, params: dict) -> pd.DataFrame:
        data = self._get({**self._p(params), "q": keyword, "data_type": "GEO_MAP_0",
                          "region": self._region_level(params.get("geo") or "")})
        items = data.get("interest_by_region") or []
        df = pd.DataFrame(
            [{"location": i.get("location"), "geo": i.get("geo"),
              "value": pd.to_numeric(i.get("extracted_value"), errors="coerce")} for i in items]
        )
        if df.empty:
            return df
        return df.dropna(subset=["value"]).sort_values("value", ascending=False).reset_index(drop=True)
