"""Shared enums / constants."""
from __future__ import annotations

from enum import Enum


class Role(str, Enum):
    donor = "donor"
    charity = "charity"
    admin = "admin"


class VerificationStatus(str, Enum):
    pending = "pending"
    verified = "verified"
    rejected = "rejected"


class DonationStatus(str, Enum):
    submitted = "submitted"
    charity_notified = "charity_notified"
    awaiting_acceptance = "awaiting_acceptance"
    pickup_confirmed = "pickup_confirmed"
    collected = "collected"
    declined = "declined"
    expired = "expired"
    cancelled = "cancelled"


class MatchStatus(str, Enum):
    suggested = "suggested"
    requested = "requested"
    accepted = "accepted"
    declined = "declined"
    expired = "expired"


# Categories a physical donation can have (blood/zakat/sadqa/fitrana have their own modules).
DONATION_CATEGORIES = ["food", "clothes", "books", "essentials", "ration", "qurbani", "other"]
# Categories an organisation may list in `accepts` ("clothes_worn" = takes worn/recyclable clothes)
ORG_ACCEPTS = DONATION_CATEGORIES + ["clothes_worn"]
INTENTS = ["food", "blood", "clothes", "books", "essentials", "zakat", "sadqa", "fitrana",
           "ration", "qurbani", "other"]
LANGUAGES = ["en", "ur", "roman_ur"]
URGENCIES = ["low", "normal", "high", "critical"]
ACTIVE_DONATION_STATUSES = ["submitted", "charity_notified", "awaiting_acceptance", "pickup_confirmed"]
PRE_CONFIRM_STATUSES = ["submitted", "charity_notified", "awaiting_acceptance", "declined"]
BLOOD_GROUPS = ["O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"]
