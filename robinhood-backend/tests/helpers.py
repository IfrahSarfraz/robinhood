"""Shared test helpers."""
from app.db import SessionLocal
from app.models import User
from app.security import hash_password

PW = "Password123!"
ISB = (33.7077, 73.0498)


def H(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def register_donor(client, email="d1@test.com", city="Islamabad", lat=ISB[0], lng=ISB[1], phone="03001234567"):
    r = await client.post("/api/auth/register", json={"role": "donor", "name": "Dina Donor", "email": email,
                          "password": PW, "phone": phone, "city": city, "lat": lat, "lng": lng})
    assert r.status_code == 201, r.text
    return r.json()["access_token"], r.json()["user"]


async def register_charity(client, email="c1@test.com", name="Test Charity", cats=("food", "ration", "clothes"),
                           lat=33.71, lng=73.05, capacity=100, hours="24/7", radius=20, city="Islamabad"):
    r = await client.post("/api/auth/register", json={
        "role": "charity", "email": email, "password": PW, "organization_name": name, "contact_person": "Cathy",
        "phone": "03007654321", "address": "1 Test Road", "city": city, "lat": lat, "lng": lng,
        "accepted_categories": list(cats), "operating_hours": hours, "daily_capacity": capacity,
        "service_radius_km": radius})
    assert r.status_code == 201, r.text
    return r.json()["access_token"], r.json()["user"]


async def make_admin(client, email="admin@test.com"):
    async with SessionLocal() as s:
        s.add(User(name="Admin", email=email, password_hash=hash_password(PW), role="admin"))
        await s.commit()
    r = await client.post("/api/auth/login", json={"email": email, "password": PW})
    return r.json()["access_token"]


async def verified_charity(client, admin_token, **kw):
    token, user = await register_charity(client, **kw)
    org_id = user["organisation"]["id"]
    r = await client.post(f"/api/admin/charities/{org_id}/verify", headers=H(admin_token))
    assert r.status_code == 200, r.text
    return token, org_id


def donation_body(**over):
    body = {"category": "ration", "item_description": "5 ration packs", "quantity": 5, "unit": "packs",
            "pickup_address": "House 5, Street 3, F-8", "lat": ISB[0], "lng": ISB[1], "language": "en"}
    body.update(over)
    return body
