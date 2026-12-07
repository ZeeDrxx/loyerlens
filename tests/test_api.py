import pytest
from fastapi.testclient import TestClient

BODY = {"square_feet": 850, "bedrooms": 2, "bathrooms": 1, "latitude": 47.61, "longitude": -122.33,
        "cityname": "Seattle", "state": "WA", "amenities": ["Parking", "Pool"], "pets_allowed": ["Cats"],
        "has_photo": "Yes", "fee": False}


@pytest.fixture(scope="module")
def client(estimator):
    from loyer.api.main import app
    with TestClient(app) as c:
        yield c


def token(client, email, password="motdepasse-solide"):
    client.post("/api/v1/auth/register", json={"email": email, "password": password, "consentement": True})
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_health_ready_metrics(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json()["ready"] is True
    assert "loyer_http_requests_total" in client.get("/metrics").text


def test_register_requires_consent_and_strong_password(client):
    r = client.post("/api/v1/auth/register", json={"email": "a@b.co", "password": "motdepasse-solide", "consentement": False})
    assert r.status_code == 422
    r = client.post("/api/v1/auth/register", json={"email": "a@b.co", "password": "court", "consentement": True})
    assert r.status_code == 422


def test_duplicate_email_and_bad_login(client):
    token(client, "dup@example.com")
    r = client.post("/api/v1/auth/register", json={"email": "DUP@example.com", "password": "motdepasse-solide", "consentement": True})
    assert r.status_code == 409
    assert client.post("/api/v1/auth/login", json={"email": "dup@example.com", "password": "mauvais"}).status_code == 401


def test_estimation_requires_token(client):
    assert client.post("/api/v1/estimations", json=BODY).status_code == 401
    bad = {"Authorization": "Bearer pas-un-jeton"}
    assert client.post("/api/v1/estimations", json=BODY, headers=bad).status_code == 401


@pytest.mark.parametrize("change", [{"square_feet": -5}, {"state": "ZZ"}, {"amenities": ["Héliport"]},
                                    {"bathrooms": 1.3}, {"inconnu": 1}, {"latitude": 95}])
def test_invalid_inputs_return_422(client, change):
    h = token(client, "valid@example.com")
    assert client.post("/api/v1/estimations", json=BODY | change, headers=h).status_code == 422


def test_full_estimation_flow_with_feedback(client):
    h = token(client, "flow@example.com")
    r = client.post("/api/v1/estimations", json=BODY, headers=h)
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["model_version"] and e["fiabilite"] in {"fiable", "prudence", "hors domaine"}
    assert e["intervalle_80"][0] < e["loyer_estime"] < e["intervalle_80"][1]
    assert len(e["details"]["comparables"]) == 5
    assert client.get(f"/api/v1/estimations/{e['id']}", headers=h).status_code == 200
    assert [x["id"] for x in client.get("/api/v1/estimations", headers=h).json()] == [e["id"]]
    r = client.post(f"/api/v1/estimations/{e['id']}/feedback", json={"loyer_reel": 2100}, headers=h)
    assert r.status_code == 201
    assert client.post(f"/api/v1/estimations/{e['id']}/feedback", json={"loyer_reel": 2000}, headers=h).status_code == 409
    assert client.get(f"/api/v1/estimations/{e['id']}", headers=h).json()["loyer_reel"] == 2100


def test_users_cannot_see_each_other(client):
    h1, h2 = token(client, "u1@example.com"), token(client, "u2@example.com")
    eid = client.post("/api/v1/estimations", json=BODY, headers=h1).json()["id"]
    assert client.get(f"/api/v1/estimations/{eid}", headers=h2).status_code == 404
    assert client.post(f"/api/v1/estimations/{eid}/feedback", json={"loyer_reel": 1}, headers=h2).status_code in (404, 422)


def test_roles_protect_analytics(client):
    user = token(client, "simple@example.com")
    assert client.get("/api/v1/analytics/feedback", headers=user).status_code == 403
    admin = token(client, "admin@example.com", "admin-password-123")
    r = client.get("/api/v1/analytics/feedback", headers=admin)
    assert r.status_code == 200 and r.json()["par_version"][0]["labels"] >= 1
    assert client.get("/api/v1/analytics/zones", headers=admin).status_code == 200
    uid = client.get("/api/v1/me", headers=user).json()["id"]
    assert client.patch(f"/api/v1/users/{uid}/role", json={"role": "analyste"}, headers=user).status_code == 403
    assert client.patch(f"/api/v1/users/{uid}/role", json={"role": "analyste"}, headers=admin).json()["role"] == "analyste"


def test_delete_account_erases_history(client):
    h = token(client, "efface@example.com")
    client.post("/api/v1/estimations", json=BODY, headers=h)
    assert client.delete("/api/v1/me", headers=h).status_code == 204
    assert client.get("/api/v1/me", headers=h).status_code == 401
    from loyer.api.db import Estimation, SessionLocal
    with SessionLocal() as s:
        assert all(e.user.email != "efface@example.com" for e in s.query(Estimation).all())


def test_model_endpoint(client):
    h = token(client, "model@example.com")
    info = client.get("/api/v1/model", headers=h).json()
    assert info["algorithme"] == "hist_gradient_boosting" and "CC BY 4.0" in info["source"]
