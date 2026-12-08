# Market Pulse

Enter a product, get a Google Trends demand study and a stakeholder report.

Product -> Gemini designs 4-5 role-based keywords (saved) -> SerpApi pulls Google Trends -> analytics -> Streamlit dashboard + HTML report + Excel data pack.

## Setup
```bash
pip install -r requirements.txt
cp .env.example .env        # GEMINI_API_KEY and SERPAPI_API_KEY
streamlit run app.py
```

## The five keywords (one per role, set in config.yaml)
category (anchor) | product | key ingredient | substitute | underlying need.
Example for "iron gummies": iron supplements | iron gummies | ferrous sulfate | iron rich foods | anemia.

## Why results are repeatable
- The keyword plan is cached in `.cache/plans` per (product, market, roles). Same input, same keywords. Tick "Ignore the saved keyword plan" to regenerate.
- Decoding is deterministic (temperature 0, fixed seed).
- SerpApi responses are cached (`cache_ttl_hours`, default 7 days).

## SerpApi searches per run (default 6)
| Search | Covers |
|---|---|
| 1 x time series | all keywords, one shared 0-100 scale |
| 1 x compared breakdown by region | all keywords |
| 1 x interest by region per chosen keyword | product (default) |
| 1 x related queries per chosen keyword | category, product, ingredient (default) |

SerpApi accepts one keyword per related-queries and per single-keyword regional request, so those cannot be merged.

## Business logic (all in config.yaml, `analytics:`)
Growth (YoY or annualised Theil-Sen), Mann-Kendall significance, seasonality range, score weights and calibration, rating bands, scorecard criteria and verdict bands. Change a number there and every screen and the report follow.

## Layout
`app.py` UI | `backend/keyword_generator.py` prompt, plan cache | `backend/trends_client.py` SerpApi | `backend/pipeline.py` search orchestration | `backend/analytics.py` scoring | `backend/report.py` HTML and Excel | `frontend/` theme and charts

## Limits
Google Trends is relative (0-100) and sampled. Scores compare keywords with each other; they are not search volumes or sales. Pair with sales and survey data.
