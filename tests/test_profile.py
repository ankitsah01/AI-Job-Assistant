from conftest import TEST_PASSWORD


def _login(client):
    res = client.post(
        "/api/auth/login",
        json={"email": "ankitraj727706@gmail.com", "password": TEST_PASSWORD},
    )
    assert res.status_code == 200


def test_seeded_profile_includes_ankit_details_and_linkedin(client):
    _login(client)
    res = client.get("/api/profile")
    assert res.status_code == 200
    profile = res.json()

    assert profile["full_name"] == "Ankit Raj"
    assert profile["email"] == "ankitraj727706@gmail.com"
    assert profile["github_url"] == "https://github.com/ankitraj111"
    assert profile["portfolio_url"] == "https://www.bharataiwealth.com/"
    assert profile["linkedin_url"] == "https://www.linkedin.com/in/ankit-raj-9ba726259/"
    assert "Java" in profile["skills"]
    assert "Spring Boot" in profile["skills"]
    assert "FastAPI" in profile["skills"]
    assert len(profile["experience"]) == 2
    assert len(profile["projects"]) == 4


def test_profile_update_persists_and_validates_salary(client):
    _login(client)
    profile = client.get("/api/profile").json()

    invalid_payload = {**profile, "min_salary_inr": 150000, "max_salary_inr": 50000}
    bad_res = client.put("/api/profile", json=invalid_payload)
    assert bad_res.status_code == 422

    updated_payload = {**profile, "daily_send_limit": 8, "location": "Bengaluru, India"}
    good_res = client.put("/api/profile", json=updated_payload)
    assert good_res.status_code == 200
    assert good_res.json()["daily_send_limit"] == 8
    assert good_res.json()["location"] == "Bengaluru, India"


def test_overview_starts_with_zero_fake_jobs(client):
    _login(client)
    res = client.get("/api/dashboard/overview")
    assert res.status_code == 200
    overview = res.json()
    assert overview["total_jobs_discovered"] == 0
    assert overview["relevant_jobs"] == 0
    assert overview["pending_approvals"] == 0
    assert overview["applications_sent"] == 0
    assert overview["gmail_send_enabled"] is True
    assert overview["gmail_connected"] is False
