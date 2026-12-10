from tests.session_helpers import auth_headers

from app.db.database import SessionLocal
from app.db.models.domain import AnalyticsEvent


def test_analytics_is_opt_in_allowlisted_and_withdrawable(client):
    assert client.post("/api/analytics/visit").status_code == 202
    with SessionLocal() as db:
        assert db.query(AnalyticsEvent).count() == 0

    headers = auth_headers(client, "analytics@example.com")
    denied = client.post("/api/analytics/consent", json={"enabled": True}, headers={"Origin": "https://untrusted.example"})
    assert denied.status_code == 403
    consent = client.post("/api/analytics/consent", json={"enabled": True})
    assert consent.status_code == 200
    analytics_cookie = consent.headers["set-cookie"].split(";", 1)[0]
    cookie = f"{headers['Cookie']}; {analytics_cookie}"
    headers["Cookie"] = cookie
    response = client.post("/api/analytics/events", headers=headers, json={
        "event_name": "interview_opened",
        "metadata": {
            "token": "redacted", "password": "redacted", "authorization": "redacted",
            "nested": {"answer_text": "private contents"}, "screen": "interview",
        },
    })
    assert response.status_code == 202
    assert client.post("/api/analytics/events", headers=headers, json={"event_name": "interview_completed"}).status_code == 422
    with SessionLocal() as db:
        event = db.query(AnalyticsEvent).filter_by(event_name="interview_opened").one()
        assert event.metadata_json == {"screen": "interview"}
    assert client.post("/api/analytics/consent", headers=headers, json={"enabled": False}).json() == {"enabled": False}
    assert client.get("/api/analytics/consent", headers=headers).json() == {"enabled": False}
    assert client.post("/api/analytics/visit", headers=headers).status_code == 202
    with SessionLocal() as db:
        assert db.query(AnalyticsEvent).count() == 0
