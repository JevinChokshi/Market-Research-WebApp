"""Pydantic schemas shared by the LLM layer, analytics and UI."""
from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel

Role = Literal["category", "product", "ingredient", "substitute", "need"]
RoleOrMissing = Literal["category", "product", "ingredient", "substitute", "need", "none"]
ROLE_ORDER = ["category", "product", "ingredient", "substitute", "need"]


class KeywordSpec(BaseModel):
    role: Role
    term: str
    rationale: str


class USP(BaseModel):
    claim: str
    measured_by: RoleOrMissing


class ProductProfile(BaseModel):
    brand: str
    product_type: str
    category: str
    key_ingredients: List[str]
    primary_need: str
    form_factor: str
    target_audience: str
    usps: List[USP]


class KeywordPlan(BaseModel):
    profile: ProductProfile
    keywords: List[KeywordSpec]
