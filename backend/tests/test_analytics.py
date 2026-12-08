from tests.session_helpers import auth_headers

from app.db.database import SessionLocal
from app.db.models.domain import AnalyticsEvent


def test_analytics_strips_sensitive_metadata_before_persistence(client):
    headers = auth_headers(client, "analytics@example.com")
    response = client.post("/api/analytics/events", headers=headers, json={
        "event_name": "interview_opened",
        "metadata": {
            "token": "redacted",
            "password": "redacted",
            "authorization": "redacted",
            "screen": "interview",
        },
    })
    assert response.status_code == 202
    with SessionLocal() as db:
        event = db.query(AnalyticsEvent).one()
        assert event.metadata_json == {"screen": "interview"}