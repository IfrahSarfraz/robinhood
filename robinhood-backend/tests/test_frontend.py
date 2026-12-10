import pytest


@pytest.mark.asyncio
async def test_frontend_is_served_without_shadowing_api(client):
    home = await client.get("/", follow_redirects=True)
    landing = await client.get("/landing/LandingPage.html")
    auth = await client.get("/auth/Auth.html")
    charity = await client.get("/charity-dashboard/CharityDashboard.html")
    donor_dashboard = await client.get("/donor-dashboard/DonorDashboard.html")
    donor_donations = await client.get("/donor-donations/DonorDonations.html")
    impact_page = await client.get("/impact/CommunityImpact.html")
    script = await client.get("/static/js/app.js")
    logo = await client.get("/static/assets/robin-hood-mark.jpeg")
    illustrations = [
        await client.get("/static/assets/food-donation.svg"),
        await client.get("/static/assets/community-connection.svg"),
        await client.get("/static/assets/community-impact.svg"),
    ]
    health = await client.get("/api/health")

    assert home.status_code == 200
    assert "Robin Hood" in home.text
    assert landing.status_code == 200
    assert auth.status_code == 200
    assert charity.status_code == 200
    assert 'id="pickups"' in charity.text
    assert 'id="history"' in charity.text
    assert 'id="profile"' in charity.text
    assert donor_dashboard.status_code == 200
    assert 'id="donorProfileForm"' in donor_dashboard.text
    assert 'id="donationsList"' in donor_donations.text
    assert "Community Impact" in impact_page.text
    assert script.status_code == 200
    assert "api/auth/login" in script.text
    assert "/api/charity/pickups" in script.text
    assert "/api/charity/history" in script.text
    assert "/api/charity/profile" in script.text
    assert "/api/donor/profile" in script.text
    assert "/api/donor/stats" in script.text
    assert logo.status_code == 200
    assert logo.headers["content-type"] == "image/jpeg"
    assert all(image.status_code == 200 and image.headers["content-type"] == "image/svg+xml"
               for image in illustrations)
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
