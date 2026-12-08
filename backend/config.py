"""Configuration loading: config.yaml for settings, .env for secrets."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


@lru_cache(maxsize=1)
def load_config() -> dict:
    with open(ROOT / "config.yaml", "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def get_api_keys() -> dict:
    return {
        "gemini": os.getenv("GEMINI_API_KEY", "").strip(),
        "serpapi": os.getenv("SERPAPI_API_KEY", "").strip(),
    }


CACHE_DIR = ROOT / ".cache" / "serpapi"
PLAN_DIR = ROOT / ".cache" / "plans"
