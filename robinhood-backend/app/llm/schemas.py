"""Pydantic models validating every structured LLM output."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

Intent = Literal["food", "blood", "clothes", "books", "essentials", "zakat", "sadqa", "fitrana",
                 "ration", "qurbani", "other"]


class IntakeResult(BaseModel):
    """Single 'intake' call: intent + extraction + missing fields + language (+ food risk flags)."""
    intent: Intent = "other"
    language: Literal["en", "ur", "roman_ur"] = "en"
    urgency: Literal["low", "normal", "high", "critical"] = "normal"
    fields: dict[str, Any] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)
    image_derived_fields: list[str] = Field(default_factory=list)
    image_notes: str | None = None
    transcript: str | None = Field(default=None, max_length=2000)

    @field_validator("fields")
    @classmethod
    def _limit_fields(cls, v: dict) -> dict:
        if len(v) > 40:
            raise ValueError("too many fields")
        return v


class ReasonItem(BaseModel):
    org_id: int
    reason: str = Field(min_length=3, max_length=400)


class ExplainResult(BaseModel):
    reasons: list[ReasonItem]


class DraftResult(BaseModel):
    to_org: str = Field(min_length=5, max_length=1000)
    to_donor: str = Field(min_length=5, max_length=1000)


class CalcExplainResult(BaseModel):
    explanation: str = Field(min_length=5, max_length=1200)


class BloodExtractResult(BaseModel):
    blood_group: str | None = None
    units: int | None = Field(default=None, ge=1, le=20)
    hospital: str | None = None
    city: str | None = None
    deadline: str | None = None
    contact_present: bool = False
