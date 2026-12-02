from conftest import TEST_PASSWORD


def test_protected_routes_require_auth(client):
    for path in ["/api/auth/me", "/api/profile", "/api/dashboard/overview", "/api/jobs"]:
        res = client.get(path)
        assert res.status_code == 401, f"Expected 401 for {path}, got {res.status_code}"


def test_login_invalid_password_rejected(client):
    res = client.post(
        "/api/auth/login",
        json={"email": "ankitraj727706@gmail.com", "password": "wrong-password"},
    )
    assert res.status_code == 401


def test_login_sets_httponly_cookie_and_allows_me_and_logout(client):
    login_res = client.post(
        "/api/auth/login",
        json={"email": "ankitraj727706@gmail.com", "password": TEST_PASSWORD},
    )
    assert login_res.status_code == 200
    assert login_res.json()["authenticated"] is True
    assert "job_agent_session" in login_res.cookies

    me_res = client.get("/api/auth/me")
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "ankitraj727706@gmail.com"

    logout_res = client.post("/api/auth/logout")
    assert logout_res.status_code == 200
    assert logout_res.json()["authenticated"] is False

    after_logout = client.get("/api/auth/me")
    assert after_logout.status_code == 401
