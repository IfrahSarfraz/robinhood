"""Request schemas (Pydantic v2). Response bodies are built by app/presenters.py so that
privacy rules (approximate vs exact location, masked contacts) are enforced in one place."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.enums import DONATION_CATEGORIES, ORG_ACCEPTS
from app.services.matching import is_valid_open_hours

Language = Literal["en", "ur", "roman_ur"]
Urgency = Literal["low", "normal", "high", "critical"]


def _pw(v: str) -> str:
    if len(v) < 8:
        raise ValueError("Password must be at least 8 characters.")
    if len(v.encode()) > 72:
        raise ValueError("Password is too long (max 72 bytes).")
    return v


class RegisterRequest(BaseModel):
    role: Literal["donor", "charity"]
    name: str | None = Field(default=None, max_length=120)
    email: EmailStr
    password: str
    phone: str | None = Field(default=None, max_length=40)
    # donor
    city: str | None = Field(default=None, max_length=80)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    # charity
    organization_name: str | None = Field(default=None, max_length=200)
    contact_person: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=400)
    accepted_categories: list[str] | None = None
    operating_hours: str | None = Field(default=None, max_length=80)
    daily_capacity: float | None = Field(default=None, gt=0, le=1_000_000)
    org_type: str | None = Field(default="charity", max_length=50)
    pickup_available: bool = True
    service_radius_km: float = Field(default=10, gt=0, le=200)

    _p = field_validator("password")(_pw)

    @model_validator(mode="after")
    def _role_fields(self):
        if self.role == "donor":
            if not self.name:
                raise ValueError("name is required for donors")
        else:
            need = {"organization_name": self.organization_name, "contact_person": self.contact_person,
                    "phone": self.phone, "address": self.address, "operating_hours": self.operating_hours,
                    "daily_capacity": self.daily_capacity, "city": self.city}
            for k, v in need.items():
                if v in (None, "", 0):
                    raise ValueError(f"{k} is required for charities")
            if not self.accepted_categories:
                raise ValueError("accepted_categories is required for charities")
            bad = [c for c in self.accepted_categories if c not in ORG_ACCEPTS]
            if bad:
                raise ValueError(f"Unknown categories {bad}. Allowed: {ORG_ACCEPTS}")
            if not is_valid_open_hours(self.operating_hours):
                raise ValueError("operating_hours must look like '09:00-17:00', 'Mon-Sat 09:00-18:00' or '24/7'")
            self.name = self.name or self.contact_person
        return self


class LoginRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=200)


class IntakeRequest(BaseModel):
    text: str | None = Field(default=None, max_length=2000)
    image_base64: str | None = Field(default=None, max_length=7_200_000)
    audio_base64: str | None = Field(default=None, max_length=5_600_000)
    audio_mime_type: str | None = Field(default=None, max_length=80)
    voice_transcript: str | None = Field(default=None, max_length=2000)
    structured_fields: dict[str, Any] | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    language_hint: Language | None = None


class OrganisationDiscoveryRequest(BaseModel):
    city: str = Field(min_length=2, max_length=80)
    limit: int = Field(default=5, ge=1, le=10)


class DonationCreate(BaseModel):
    category: Literal["food", "clothes", "books", "essentials", "ration", "qurbani", "other"]
    item_description: str = Field(min_length=2, max_length=300)
    quantity: float = Field(gt=0, le=100_000)
    unit: str = Field(default="items", max_length=30)
    urgency: Urgency = "normal"
    language: Language = "en"
    perishable: bool | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    pickup_address: str = Field(min_length=3, max_length=400)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    city: str | None = Field(default=None, max_length=80)
    image_ref: str | None = Field(default=None, max_length=255)
    expires_at: datetime | None = None
    confirmations: dict[str, bool] = Field(default_factory=dict)
    ai_risk_flags: list[str] = Field(default_factory=list, max_length=10)
    ai_extracted_fields: list[str] = Field(default_factory=list, max_length=40)

    @field_validator("details")
    @classmethod
    def _details_size(cls, v: dict) -> dict:
        if len(str(v)) > 4000:
            raise ValueError("details too large")
        return v


class SelectRequest(BaseModel):
    org_id: int
    language: Language | None = None


class DeclineRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


class CharityProfileUpdate(BaseModel):
    accepted_categories: list[str] | None = None
    daily_capacity: float | None = Field(default=None, gt=0, le=1_000_000)
    operating_hours: str | None = Field(default=None, max_length=80)
    pickup_available: bool | None = None
    service_radius_km: float | None = Field(default=None, gt=0, le=200)
    address: str | None = Field(default=None, max_length=400)
    contact_person: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    donation_link: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _check(self):
        if self.accepted_categories is not None:
            bad = [c for c in self.accepted_categories if c not in ORG_ACCEPTS]
            if bad or not self.accepted_categories:
                raise ValueError(f"accepted_categories must be a non-empty subset of {ORG_ACCEPTS}")
        if self.operating_hours is not None and not is_valid_open_hours(self.operating_hours):
            raise ValueError("operating_hours must look like '09:00-17:00', 'Mon-Sat 09:00-18:00' or '24/7'")
        return self


class DonorProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    city: str | None = Field(default=None, max_length=80)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("name cannot be blank")
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def _location_pair(self):
        location_fields = {"lat", "lng"} & self.model_fields_set
        if location_fields and len(location_fields) != 2:
            raise ValueError("lat and lng must be provided together")
        if (self.lat is None) != (self.lng is None):
            raise ValueError("lat and lng must both be set or both be null")
        return self


class BloodRequestCreate(BaseModel):
    text: str | None = Field(default=None, max_length=2000)
    blood_group: str | None = Field(default=None, max_length=8)
    units: int | None = Field(default=None, ge=1, le=20)
    hospital: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=80)
    deadline: datetime | None = None
    contact_phone: str | None = Field(default=None, max_length=40)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)


class BloodDonorCreate(BaseModel):
    blood_group: str = Field(max_length=8)
    city: str = Field(min_length=2, max_length=80)
    phone: str = Field(min_length=7, max_length=40)
    opt_in: bool  # explicit consent field is REQUIRED (must be true to register)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    last_donated_on: date | None = None
    available: bool = True


class BloodRespond(BaseModel):
    accept: bool


class ZakatRequest(BaseModel):
    cash_pkr: float = Field(default=0, ge=0, le=1e13)
    gold_grams: float = Field(default=0, ge=0, le=1e7)
    silver_grams: float = Field(default=0, ge=0, le=1e8)
    inventory_pkr: float = Field(default=0, ge=0, le=1e13)
    receivables_pkr: float = Field(default=0, ge=0, le=1e13)
    liabilities_pkr: float = Field(default=0, ge=0, le=1e13)
    madhab: str | None = Field(default=None, max_length=20)
    nisab_basis: Literal["gold", "silver", "lower"] | None = None
    hawl_completed: bool = True
    gold_price_per_gram_pkr: float | None = Field(default=None, gt=0)
    silver_price_per_gram_pkr: float | None = Field(default=None, gt=0)
    language: Language = "en"
    city: str | None = Field(default=None, max_length=80)


class FitranaRequest(BaseModel):
    household_size: int = Field(ge=1, le=200)
    language: Language = "en"
    city: str | None = Field(default=None, max_length=80)


class ExplainMatchRequest(BaseModel):
    donation_id: int
    language: Language | None = None


class DraftMessagesRequest(BaseModel):
    donation_id: int
    org_id: int
    language: Language | None = None


class ConfigUpdate(BaseModel):
    key: str = Field(max_length=60)
    value: dict[str, Any]
    source_url: str = Field(default="", max_length=500)
    note: str | None = Field(default=None, max_length=300)


class AdminConfigRequest(BaseModel):
    """Either a single {key,value} or a list under `items`."""
    key: str | None = None
    value: dict[str, Any] | None = None
    source_url: str = ""
    note: str | None = None
    items: list[ConfigUpdate] | None = None


class FloodModeRequest(BaseModel):
    enabled: bool
    categories: list[str] | None = None
    boost: float | None = Field(default=None, ge=0, le=0.5)


class RejectRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=300)
