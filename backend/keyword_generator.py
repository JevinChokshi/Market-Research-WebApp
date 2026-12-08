"""Gemini keyword design: 4-5 role-based keywords, deterministic via caching."""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Sequence

from .models import ROLE_ORDER, KeywordPlan, KeywordSpec

PROMPT_VERSION = "v4"   # bump to invalidate saved plans when the prompt changes

SYSTEM_PROMPT = """You are a senior market-research analyst who designs Google Trends keyword sets.

TASK
Given a product (an e-commerce listing title or a plain product name) and a target market, choose the few search keywords that best DEFINE the product's demand landscape. Each keyword fills one ROLE (the roles are listed in the user message). Return exactly one keyword per role.

PRINCIPLES
1. Measure the product, not the brand. Brand names are never keywords. Strip flavours, sizes, pack counts, prices, SKU codes and marketing words ("advanced", "clinically proven", "premium").
2. Think in search intent. Each keyword must be a phrase a real shopper or patient types into Google in the target market: 1 to 4 words, lowercase, plain words only. No +, -, quotes, commas, slashes or parentheses (Google Trends reads them as operators).
3. Avoid ambiguity. A bare ingredient or element often means something unrelated: "iron" is mostly the metal and the appliance, "biotin" and "collagen" are fine, "ceramide" is fine, "vitamin" alone is useless. Use the form that carries product intent ("iron supplements", "ferrous sulfate", "ceramide supplement"). Test every keyword: if the top Google results for the phrase would not be about this product domain, rewrite it.
4. Prefer measurable volume. Choose head and mid-tail phrases that Google Trends can return data for in the target market. Very long phrases return nothing.
5. Keep the set non-overlapping. No two keywords may be plurals, spelling variants or paraphrases of each other, because each keyword must give an independent demand signal.
6. Respect the roles' scale: the category keyword is the broadest term with the highest volume; the product keyword is narrower; the ingredient keyword uses the generic/medical name consumers search; the substitute is a different route to the same outcome; the need is the problem or desire behind the purchase.
7. If the input is already a generic product ("iron gummies"), the product keyword is that product. If it is a branded listing, the product keyword is the generic product type it represents.
8. Use the market's language and spelling.

USPs
From the listing text only, list up to 4 distinct claims or features that differentiate this product from a standard one in its category (never invent claims). For each, set measured_by to the role whose keyword best captures demand for that claim, or "none" if no keyword in the set can measure it.

PROFILE
Fill brand, product_type, category, key_ingredients, primary_need, form_factor, target_audience. Use an empty string if the listing does not say.

SELF-CHECK before answering: every role present once; every term obeys rules 2 to 5; no brand names.

EXAMPLE 1
Product: "iron gummies" | Market: India
category: "iron supplements" (broad category demand)
product: "iron gummies" (the product type)
ingredient: "ferrous sulfate" (the common medicinal form of the hero ingredient)
substitute: "iron rich foods" (dietary alternative)
need: "anemia" (condition driving purchase)

EXAMPLE 2
Product: "Oziva Phyto Ceramide+ Collagen For Skin Barrier Repair - Blueberry 15 Sachet" | Market: India
category: "collagen supplements"
product: "collagen powder"
ingredient: "ceramide supplement"
substitute: "collagen rich foods"
need: "dry skin"
USPs: "ceramide plus collagen formulation" -> ingredient; "skin barrier repair" -> need; "sachet format" -> product

Return JSON only, matching the schema. Each rationale is at most 12 words.
"""


def build_user_prompt(product: str, market: str, roles: Sequence[dict]) -> str:
    role_txt = "\n".join(f"- {r['id']}: {r['description']}" for r in roles)
    return (
        f"PRODUCT: {product}\nTARGET MARKET: {market}\n\n"
        f"ROLES (one keyword each, exactly {len(roles)} keywords):\n{role_txt}\n\n"
        "Return the product profile (with USPs) and the keywords."
    )


# ----------------------------------------------------------------------------- cleaning
SIZE_RE = re.compile(
    r"\b\d+(\.\d+)?\s*(sachets?|ml|l|g|gm|kg|mg|tablets?|capsules?|caps|packs?|count|ct|pcs|servings?)\b", re.I
)


def clean_term(term: str) -> str:
    t = SIZE_RE.sub(" ", term.lower())
    t = re.sub(r"[^\w\s\-]", " ", t).replace("-", " ")
    return re.sub(r"\s+", " ", t).strip()


def _key(term: str) -> str:
    return re.sub(r"[^a-z0-9]", "", term).rstrip("s")


def clean_plan(plan: KeywordPlan, role_ids: Sequence[str]) -> KeywordPlan:
    """Keep one valid keyword per requested role, drop duplicates and over-long terms."""
    by_role, seen = {}, set()
    for kw in plan.keywords:
        term = clean_term(kw.term)
        if kw.role not in role_ids or kw.role in by_role or not term or len(term.split()) > 5:
            continue
        if _key(term) in seen:
            continue
        seen.add(_key(term))
        by_role[kw.role] = KeywordSpec(role=kw.role, term=term, rationale=kw.rationale)
    plan.keywords = [by_role[r] for r in ROLE_ORDER if r in by_role]
    plan.profile.usps = [u for u in plan.profile.usps if u.measured_by == "none" or u.measured_by in role_ids][:4]
    return plan


# ----------------------------------------------------------------------------- plan cache
def plan_key(product: str, market: str, role_ids: Sequence[str]) -> str:
    norm = re.sub(r"\s+", " ", product.strip().lower())
    raw = json.dumps([PROMPT_VERSION, norm, market.strip().lower(), sorted(role_ids)])
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def _load(cache_dir: Path, key: str):
    p = Path(cache_dir) / f"{key}.json"
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return KeywordPlan.model_validate(d["plan"]), d["model"], d["created"]
    except Exception:
        return None


def _save(cache_dir: Path, key: str, plan: KeywordPlan, model: str) -> str:
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    created = datetime.now().strftime("%d %b %Y %H:%M")
    (Path(cache_dir) / f"{key}.json").write_text(
        json.dumps({"plan": plan.model_dump(), "model": model, "created": created}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return created


# ----------------------------------------------------------------------------- Gemini
def generate_keyword_plan(
    product: str, api_key: str, market: str, roles: Sequence[dict], cache_dir: Path,
    model: str, fallback_models: Sequence[str] = (), temperature: float = 0.0, seed: int = 42,
    use_cache: bool = True, force: bool = False, retries: int = 2,
) -> dict:
    """Returns {plan, model, from_cache, created}. Same product + market + roles => same plan."""
    role_ids = [r["id"] for r in roles]
    key = plan_key(product, market, role_ids)
    if use_cache and not force:
        hit = _load(cache_dir, key)
        if hit:
            return {"plan": hit[0], "model": hit[1], "from_cache": True, "created": hit[2]}

    if not api_key:
        raise ValueError("Gemini API key is missing.")
    from google import genai  # lazy import
    from google.genai import types

    client = genai.Client(api_key=api_key)
    prompt = build_user_prompt(product, market, roles)
    errors: list[str] = []
    tried: set[str] = set()

    def attempt(m: str):
        tried.add(m)
        for i in range(retries):
            try:
                resp = client.models.generate_content(
                    model=m, contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT, temperature=temperature, seed=seed,
                        response_mime_type="application/json", response_schema=KeywordPlan,
                    ),
                )
                plan = resp.parsed if isinstance(resp.parsed, KeywordPlan) else KeywordPlan.model_validate_json(resp.text)
                plan = clean_plan(plan, role_ids)
                have = {k.role for k in plan.keywords}
                if not {"category", "product"} <= have:
                    raise ValueError(f"Model returned too few usable keywords ({sorted(have)}).")
                return plan
            except Exception as e:
                msg = str(e)
                errors.append(f"{m}: {msg[:160]}")
                if "404" in msg or "NOT_FOUND" in msg or "no longer available" in msg:
                    return None
                time.sleep(1.5 * (i + 1))
        return None

    plan, used = None, ""
    for m in [model, *fallback_models]:
        plan = attempt(m)
        if plan:
            used = m
            break

    if plan is None:  # self-healing: ask the API which Flash models this key can use
        try:
            found = [
                mod.name.removeprefix("models/") for mod in client.models.list()
                if "flash" in mod.name and not any(x in mod.name for x in ("image", "tts", "live", "audio", "embedding", "robotics"))
            ]
            for m in sorted(found, reverse=True)[:4]:
                if m not in tried and (plan := attempt(m)):
                    used = m
                    break
        except Exception as e:
            errors.append(f"model discovery: {str(e)[:120]}")

    if plan is None:
        raise RuntimeError("Gemini keyword generation failed. " + " | ".join(errors[-4:]))
    created = _save(cache_dir, key, plan, used) if use_cache else datetime.now().strftime("%d %b %Y %H:%M")
    return {"plan": plan, "model": used, "from_cache": False, "created": created}
