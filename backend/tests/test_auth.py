from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import logging
import re
from urllib.parse import parse_qs, urlsplit

import httpx
import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import select, update

from app.core.auth_rate_limit import POLICIES
from app.core.config import Settings, get_settings
from app.core.security import keyed_digest, token_digest, utcnow
from app.db.database import SessionLocal
from app.db.models.user import AuthActionToken, AuthRateLimit, EmailVerificationChallenge, User, UserRole, UserSession
from app.main import app
from app.services import auth_email, auth_mfa, email_verification
from tests.session_helpers import PASSWORD, auth_headers, login_account, register_account, session_headers


@pytest.fixture
def mailbox(monkeypatch, brevo_settings):
    mail = []

    def send(email, subject, text, html=None):
        if subject == "Verify your InterviewAI account":
            assert "This code expires in 5 minutes." in text and "https://" not in text
            code = re.search(r"using this code:\n\n([0-9]{6})", text)
            assert code is not None
            assert "InterviewAI" in html and code[1] in html
            mail.append({"code": code[1], "subject": subject, "text": text, "html": html})
            return
        link = urlsplit(next(line for line in text.splitlines() if line.startswith("https://")))
        assert not link.query
        mail.append(parse_qs(link.fragment))

    monkeypatch.setattr(auth_email, "send_auth_email", send)
    return mail


def elapse_resend_cooldown(email):
    with SessionLocal() as db:
        db.get(AuthRateLimit, keyed_digest("email-verification-cooldown", email)).expires_at = utcnow() - timedelta(seconds=1)
        db.commit()


def test_production_configuration():
    with pytest.raises(ValidationError, match="JWT_SECRET must be configured in production"):
        Settings(app_env="production", jwt_secret="development-only-change-me")
    with pytest.raises(ValidationError, match="CORS_ORIGINS"):
        Settings(app_env="production", jwt_secret="production-secret", cors_origins=["*"])
    with pytest.raises(ValidationError, match="Production authentication cookies must be Secure"):
        Settings(app_env="production", jwt_secret="production-secret", auth_cookie_secure=False)
    with pytest.raises(ValidationError, match="Verify email delivery"):
        Settings(auth_require_verified_email=True)
    with pytest.raises(ValidationError, match="before requiring admin MFA"):
        Settings(auth_require_admin_mfa=True, auth_totp_encryption_key=None)


def test_csp_and_security_headers(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "app_env", "production")
    response = client.get("/")
    assert response.status_code == 200 and "InterviewAI" in response.text
    headers = response.headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "same-origin"
    assert "max-age=31536000" in headers["strict-transport-security"]
    scripts = next(rule for rule in headers["content-security-policy"].split(";") if "script-src " in rule)
    assert "'unsafe-inline'" not in scripts and "'unsafe-eval'" not in scripts
    assert "https://checkout.razorpay.com" in scripts


def test_register_login_and_no_enumeration(client):
    first = register_account(client, "alex@example.com")
    duplicate = register_account(client, "ALEX@example.com", "different test password")
    assert first.status_code == duplicate.status_code == 201
    assert first.json() == duplicate.json() and set(first.json()) == {"message"}
    assert "set-cookie" not in first.headers and "set-cookie" not in duplicate.headers
    assert client.get("/api/user/profile").status_code == 401
    wrong = login_account(client, "alex@example.com", "wrong password")
    unknown = login_account(client, "missing@example.com", "wrong password")
    assert wrong.status_code == unknown.status_code == 401 and wrong.json() == unknown.json()
    invalid = register_account(client, "invalid@example.com", "test-secret")
    assert invalid.status_code == 422 and "test-secret" not in invalid.text
    assert login_account(client, "alex@example.com").status_code == 200
    assert client.get("/api/user/profile").json()["email"] == "alex@example.com"


def test_secure_cookie_logout_and_csrf(client, monkeypatch):
    email = "secure@example.com"
    register_account(client, email)
    with SessionLocal() as db:
        db.scalar(select(User).where(User.email == email)).email_verified = True
        db.commit()
    monkeypatch.setattr(get_settings(), "app_env", "production")
    monkeypatch.setattr(get_settings(), "auth_cookie_secure", None)
    with TestClient(app, base_url="https://testserver") as secure:
        login = login_account(secure, email)
        cookie = login.headers["set-cookie"]
        assert cookie.startswith("__Host-interviewai_session=")
        assert all(flag in cookie for flag in ("Secure", "HttpOnly", "SameSite=lax", "Path=/"))
        assert "Domain=" not in cookie
        assert set(login.json()) == {"user", "csrf_token", "mfa_available", "admin_mfa_required"}
        headers = session_headers(login)
        assert secure.get("/api/auth/session").json()["csrf_token"] == login.json()["csrf_token"]
        assert secure.post("/api/auth/logout").status_code == 403
        assert secure.post("/api/auth/logout", headers={**headers, "Origin": "https://evil.example"}).status_code == 403
        assert secure.post("/api/auth/logout", headers={**headers, "X-CSRF-Token": "forged"}).status_code == 403
        assert secure.post("/api/auth/logout", headers=headers).status_code == 204
        assert secure.get("/api/user/profile", headers=headers).status_code == 401
        assert not secure.cookies
    assert client.post("/api/auth/login", headers={"Origin": "https://evil.example"}, json={"email": email, "password": PASSWORD}).status_code == 403


def test_expired_sessions_and_old_bearer_tokens(client):
    headers = auth_headers(client, "expired@example.com")
    with SessionLocal() as db:
        db.execute(update(UserSession).values(expires_at=utcnow() - timedelta(seconds=1)))
        db.commit()
    assert client.get("/api/user/profile", headers=headers).status_code == 401
    assert client.get("/api/user/profile", headers={"Authorization": "Bearer obsolete-session"}).status_code == 401


def test_verification_code_expiry_rotation_and_reuse(client, mailbox, monkeypatch):
    issued_codes = iter([42, 12345, 12345, 654321])
    monkeypatch.setattr(email_verification, "randbelow", lambda _: next(issued_codes))
    email = "verify@example.com"
    registered = register_account(client, email, name="Avery Chen")
    proof = registered.json()["email_verification_token"]
    assert registered.json()["verification"] == {"expires_in": 300, "resend_in": 60}
    assert mailbox[-1]["code"] == "000042" and "000042" not in registered.text
    assert mailbox[-1]["subject"] == "Verify your InterviewAI account"
    assert "Hello, Avery Chen." in mailbox[-1]["text"]
    assert "Hello, Avery Chen." in mailbox[-1]["html"]
    assert "Never share this code" in mailbox[-1]["text"]
    assert "did not request account registration" in mailbox[-1]["text"]
    assert "set-cookie" not in registered.headers
    assert client.get("/api/user/profile").status_code == 401
    assert login_account(client, email).status_code == 403
    early = client.post("/api/auth/resend-verification", json={"email": email})
    assert early.status_code == 429 and 1 <= int(early.headers["Retry-After"]) <= 60
    with SessionLocal() as db:
        challenge = db.scalar(select(EmailVerificationChallenge))
        assert challenge.code_digest == email_verification.code_digest(challenge.user_id, challenge.nonce, "000042")
        challenge.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    verify = "/api/auth/verify-email-code"
    expired = client.post(verify, json={"email": email, "code": "000042", "verification_token": proof})
    assert expired.status_code == 400 and expired.json()["detail"]["code"] == "expired_email_code"
    elapse_resend_cooldown(email)
    resend = client.post("/api/auth/resend-verification", json={"email": email})
    unknown = client.post("/api/auth/resend-verification", json={"email": "unknown@example.com"})
    assert resend.status_code == unknown.status_code == 202 and resend.json() == unknown.json()
    assert len(mailbox) == 2 and mailbox[-1]["code"] == "012345"
    elapse_resend_cooldown(email)
    assert client.post("/api/auth/resend-verification", json={"email": email}).status_code == 202
    assert len(mailbox) == 3 and mailbox[-1]["code"] == "654321"
    assert client.post(verify, json={"email": email, "code": "012345", "verification_token": proof}).status_code == 400

    duplicate = register_account(client, email, "different test password")
    assert duplicate.status_code == registered.status_code and duplicate.json().keys() == registered.json().keys()
    assert len(mailbox) == 3
    payload = {"email": email, "code": "654321"}
    assert client.post(verify, json=payload).status_code == 400
    assert client.post(verify, json={**payload, "verification_token": duplicate.json()["email_verification_token"]}).status_code == 400
    assert client.post(verify, json={**payload, "password": "wrong"}).status_code == 400
    verified = client.post(verify, json={**payload, "verification_token": proof})
    assert verified.status_code == 200 and verified.json()["session"]["user"]["email_verified"]
    assert "HttpOnly" in verified.headers["Set-Cookie"]
    assert client.post(verify, json={**payload, "verification_token": proof}).status_code == 400
    assert client.get("/api/user/profile").json()["email"] == email


def test_five_incorrect_codes_lock_challenge_until_resend(client, mailbox):
    email = "locked@example.com"
    proof = register_account(client, email).json()["email_verification_token"]
    code = mailbox[-1]["code"]
    wrong = "000000" if code != "000000" else "000001"
    path = "/api/auth/verify-email-code"
    payload = {"email": email, "verification_token": proof}
    for _ in range(5):
        assert client.post(path, json={**payload, "code": wrong}).json()["detail"]["code"] == "invalid_email_code"
    assert client.post(path, json={**payload, "code": code}).json()["detail"]["code"] == "locked_email_code"
    elapse_resend_cooldown(email)
    assert client.post("/api/auth/resend-verification", json={"email": email}).status_code == 202
    assert client.post(path, json={**payload, "code": mailbox[-1]["code"]}).status_code == 200


def test_concurrent_verification_issues_only_one_secure_session(client, mailbox, monkeypatch):
    monkeypatch.setattr(get_settings(), "app_env", "production")
    monkeypatch.setattr(get_settings(), "auth_cookie_secure", None)
    email = "atomic@example.com"
    proof = register_account(client, email).json()["email_verification_token"]
    payload = {"email": email, "verification_token": proof, "code": mailbox[-1]["code"]}

    def verify(_):
        with TestClient(app, base_url="https://testserver") as browser:
            result = browser.post("/api/auth/verify-email-code", json=payload)
            if result.status_code == 200:
                cookie = result.headers["Set-Cookie"]
                assert cookie.startswith("__Host-interviewai_session=") and "Secure" in cookie and "HttpOnly" in cookie
                assert browser.get("/api/user/profile").status_code == 200
            return result.status_code

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(verify, range(2))) == [200, 400]
    with SessionLocal() as db:
        assert len(db.scalars(select(UserSession)).all()) == 1


def test_previously_emailed_verification_link_still_works(client):
    email = "existing-link@example.com"
    register_account(client, email)
    token = auth_email.random_token()
    with SessionLocal() as db:
        user_id = db.scalar(select(User.id).where(User.email == email))
        db.add(AuthActionToken(token_digest=token_digest(token), user_id=user_id, purpose=auth_email.VERIFY,
                               expires_at=utcnow() + timedelta(minutes=5)))
        db.commit()
    assert client.post("/api/auth/verify-email", json={"token": token, "password": PASSWORD}).status_code == 200


def test_brevo_adapter_sends_branded_email(monkeypatch, caplog, brevo_settings):
    caplog.set_level(logging.INFO, logger=auth_email.logger.name)
    original_client = httpx.Client

    with SessionLocal() as db:
        db.add(User(email="recipient@example.com", full_name="Avery Chen"))
        db.commit()

    def provider(request):
        assert request.method == "POST" and str(request.url) == "https://api.brevo.com/v3/smtp/email"
        assert request.headers["api-key"] == "test-brevo-key"
        payload = json.loads(request.content)
        assert payload["sender"] == {"name": "InterviewAI", "email": "accounts@example.com"}
        assert payload["to"] == [{"email": "recipient@example.com"}]
        if payload["subject"] == "Verify your InterviewAI account":
            assert "000042" in payload["htmlContent"] and "000042" in payload["textContent"]
            assert "Hello, Avery Chen." in payload["htmlContent"]
            assert "https://interview.example.com/css/artwork/logo-dark.svg" in payload["htmlContent"]
        else:
            assert payload["textContent"] == "One-time link" and "htmlContent" not in payload
        return httpx.Response(201, json={"messageId": "mock-message"})

    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original_client(transport=httpx.MockTransport(provider), **kwargs))
    auth_email.deliver_verification_code("recipient@example.com", "000042")
    auth_email.deliver_email("recipient@example.com", "Password reset", "One-time link", "reset-password")
    assert "provider=brevo operation=email verification status=201" in caplog.text
    assert "provider=brevo operation=reset-password status=201" in caplog.text
    assert all(value not in caplog.text for value in ("test-brevo-key", "000042", "recipient@example.com", "One-time link"))


@pytest.mark.parametrize(("status", "provider_message", "reason"), [
    (503, "Service unavailable", "provider_unavailable"),
    (400, "The sender address is not verified", "sender_verification"),
    (401, "We detected an unrecognised IP address", "ip_authorization"),
    (403, "Access denied", "api_key_or_ip_authorization"),
    (None, "Network unavailable", "network_error"),
])
def test_delivery_failure_is_private_and_retry_recovers(client, monkeypatch, caplog, brevo_settings, status, provider_message, reason):
    original_client = httpx.Client
    email = "delivery@example.com"
    sent = []

    def provider(request):
        payload = json.loads(request.content)
        assert "htmlContent" in payload and "textContent" in payload
        code = re.search(r">([0-9]{6})</p>", payload["htmlContent"])[1]
        sent.append(code)
        if len(sent) == 1:
            diagnostics = f"{provider_message} private-provider-diagnostics {request.headers['api-key']} {email} {code}"
            if status is None:
                raise httpx.ConnectError(diagnostics, request=request)
            return httpx.Response(status, json={"message": diagnostics, "code": "private-upstream-code"})
        return httpx.Response(201, json={"messageId": "accepted"})

    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original_client(transport=httpx.MockTransport(provider), **kwargs))
    registration = register_account(client, email)
    assert registration.status_code == 201 and "Set-Cookie" not in registration.headers
    assert f"reason={reason}" in caplog.text
    if status:
        assert f"status={status}" in caplog.text
    assert all(value not in caplog.text for value in (
        "test-brevo-key", "private-provider-diagnostics", "private-upstream-code", email, PASSWORD, sent[0],
    ))
    immediate = register_account(client, email)
    assert immediate.status_code == 201 and len(sent) == 1
    assert 1 <= immediate.json()["verification"]["resend_in"] <= 60
    elapse_resend_cooldown(email)
    if status is None:
        assert client.post("/api/auth/resend-verification", json={"email": email}).status_code == 202
        proof = immediate.json()["email_verification_token"]
    else:
        retry = register_account(client, email)
        assert retry.status_code == 201 and retry.json()["verification"]["resend_in"] == 60
        proof = retry.json()["email_verification_token"]
    assert len(sent) == 2 and sent[0] != sent[1]
    verify = "/api/auth/verify-email-code"
    assert client.post(verify, json={"email": email, "code": sent[0], "verification_token": proof}).status_code == 400
    verified = client.post(verify, json={"email": email, "code": sent[1], "verification_token": proof})
    assert verified.status_code == 200 and verified.json()["session"]["user"]["email_verified"]
    assert client.get("/api/user/profile").status_code == 200
    with SessionLocal() as db:
        assert len(db.scalars(select(User).where(User.email == email)).all()) == 1


def test_unconfigured_production_cannot_create_unverified_accounts(client, monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), "app_env", "production")
    assert register_account(client, "nobypass@example.com").status_code == 503
    assert client.post("/api/auth/resend-verification", json={"email": "nobypass@example.com"}).status_code == 503
    assert "AUTH_EMAIL_PROVIDER" in caplog.text
    with SessionLocal() as db:
        assert not db.scalar(select(User).where(User.email == "nobypass@example.com"))


@pytest.mark.parametrize("public_url", ["https://user:private-url-password@example.com", "https://[private-url-password"])
def test_invalid_brevo_settings_are_reported_by_name_only(client, monkeypatch, caplog, brevo_settings, public_url):
    monkeypatch.setattr(brevo_settings, "app_env", "production")
    monkeypatch.setattr(brevo_settings, "brevo_api_key", SecretStr("invalid key with private-key-marker"))
    monkeypatch.setattr(brevo_settings, "auth_email_from", "invalid-private-sender")
    monkeypatch.setattr(brevo_settings, "auth_public_url", public_url)
    response = client.post("/api/auth/register", headers={"Origin": "http://testserver"}, json={
        "email": "misconfigured@example.com", "password": PASSWORD, "full_name": "Test Candidate",
    })
    assert response.status_code == 503 and "temporarily unavailable" in response.json()["detail"]
    assert "BREVO_API_KEY,AUTH_EMAIL_FROM,AUTH_PUBLIC_URL" in caplog.text
    assert all(value not in caplog.text + response.text for value in (
        "private-key-marker", "invalid-private-sender", "private-url-password", "misconfigured@example.com", PASSWORD,
    ))
    assert client.get("/health").status_code == 200


def test_brevo_enforces_verification_for_existing_unverified_sessions(client, mailbox, monkeypatch):
    email = "legacy@example.com"
    monkeypatch.setattr(get_settings(), "auth_email_provider", "disabled")
    register_account(client, email)
    assert login_account(client, email).status_code == 200
    with SessionLocal() as db:
        db.scalar(select(User).where(User.email == email)).legacy_email_access = True
        db.commit()
    settings = get_settings()
    monkeypatch.setattr(settings, "auth_email_provider", "brevo")
    assert login_account(client, email).status_code == 403
    assert client.get("/api/user/profile").status_code == 403
    assert client.post("/api/auth/resend-verification", json={"email": email}).status_code == 202
    with TestClient(app) as verified_browser:
        assert verified_browser.post("/api/auth/verify-email-code", json={
            "email": email, "code": mailbox[-1]["code"], "password": PASSWORD,
        }).status_code == 200
        assert verified_browser.get("/api/user/profile").status_code == 200
    assert client.get("/api/user/profile").status_code == 401


@pytest.mark.parametrize(("action", "route", "payload"), [
    ("login", "login", {"email": "target@example.com", "password": PASSWORD}),
    ("register", "register", {"email": "target@example.com", "password": PASSWORD, "full_name": "Test User"}),
    ("resend", "resend-verification", {"email": "target@example.com"}),
    ("forgot", "forgot-password", {"email": "target@example.com"}),
    ("verify", "verify-email-code", {"email": "target@example.com", "code": "000001"}),
    ("reset", "reset-password", {"token": "a" * 43, "password": PASSWORD}),
])
def test_rate_limit_persistence_and_retry_after(client, monkeypatch, action, route, payload):
    monkeypatch.setitem(POLICIES, action, (600, 10, 2))
    for _ in range(2):
        assert client.post(f"/api/auth/{route}", json=payload).status_code != 429
    blocked = client.post(f"/api/auth/{route}", json=payload)
    assert blocked.status_code == 429 and 1 <= int(blocked.headers["retry-after"]) <= 600
    with SessionLocal() as db:
        limits = db.scalars(select(AuthRateLimit)).all()
        assert len(limits) == 2 and all(len(row.bucket) == 64 for row in limits)
        db.execute(update(AuthRateLimit).values(expires_at=utcnow() - timedelta(seconds=1)))
        db.commit()
    assert client.post(f"/api/auth/{route}", json=payload).status_code != 429


def test_password_reset_revokes_both_sessions(client, mailbox):
    email = "recover@example.com"
    register_account(client, email)
    assert client.post("/api/auth/forgot-password", json={"email": email}).status_code == 202
    assert len(mailbox) == 1
    code = mailbox[-1]["code"]
    assert client.post("/api/auth/verify-email-code", json={"email": email, "code": code, "password": PASSWORD}).status_code == 200
    old_sessions = [session_headers(login_account(client, email)) for _ in range(2)]
    known = client.post("/api/auth/forgot-password", json={"email": email})
    unknown = client.post("/api/auth/forgot-password", json={"email": "missing@example.com"})
    assert known.status_code == unknown.status_code == 202 and known.json() == unknown.json()
    replacement = "different test passphrase"
    expired = mailbox[-1]["reset-password"][0]
    with SessionLocal() as db:
        db.get(AuthActionToken, token_digest(expired)).expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert client.post("/api/auth/reset-password", json={"token": expired, "password": replacement}).status_code == 400
    assert client.post("/api/auth/forgot-password", json={"email": email}).status_code == 202
    token = mailbox[-1]["reset-password"][0]
    reset = {"token": token, "password": replacement}

    def submit_reset(_):
        with TestClient(app) as browser:
            return browser.post("/api/auth/reset-password", json=reset).status_code

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(submit_reset, range(2))) == [200, 400]
    assert client.post("/api/auth/reset-password", json=reset).status_code == 400
    for headers in old_sessions:
        assert client.get("/api/user/profile", headers=headers).status_code == 401
    assert login_account(client, email).status_code == 401
    assert login_account(client, email, replacement).status_code == 200


def test_admin_authorization_mfa_enrollment_and_replay(client, monkeypatch):
    member = auth_headers(client, "member@example.com")
    assert client.get("/api/admin/dashboard", headers=member).status_code == 403
    email = "staff@example.com"
    register_account(client, email)
    with SessionLocal() as db:
        db.scalar(select(User).where(User.email == email)).role = UserRole.ADMIN
        db.commit()
    monkeypatch.setattr(get_settings(), "auth_totp_encryption_key", SecretStr(Fernet.generate_key().decode()))
    monkeypatch.setattr(get_settings(), "auth_require_admin_mfa", True)
    original = session_headers(login_account(client, email))
    assert client.get("/api/admin/dashboard", headers=original).status_code == 403
    setup = client.post("/api/auth/mfa/setup", headers=original, json={"password": PASSWORD})
    secret = setup.json()["secret"]
    now = utcnow()
    monkeypatch.setattr(auth_mfa, "utcnow", lambda: now)
    generator = pyotp.TOTP(secret)
    confirmed = client.post("/api/auth/mfa/confirm", headers=original, json={"code": generator.at(now)})
    assert client.get("/api/admin/dashboard", headers=original).status_code == 401
    assert client.get("/api/admin/dashboard", headers=session_headers(confirmed)).status_code == 200
    assert login_account(client, email).status_code == 403
    assert login_account(client, email, code=generator.at(now)).status_code == 401
    later = now + timedelta(seconds=30)
    monkeypatch.setattr(auth_mfa, "utcnow", lambda: later)
    logged_in = login_account(client, email, code=generator.at(later))
    assert logged_in.status_code == 200
    assert login_account(client, email, code=generator.at(later)).status_code == 401
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        assert user.totp_secret != secret and user.totp_pending_secret is None
    latest = later + timedelta(seconds=30)
    monkeypatch.setattr(auth_mfa, "utcnow", lambda: latest)
    disable = {"password": PASSWORD, "code": generator.at(latest)}
    current = session_headers(logged_in)
    assert client.post("/api/auth/mfa/disable", headers=current, json=disable).status_code == 403
    monkeypatch.setattr(get_settings(), "auth_require_admin_mfa", False)
    assert client.post("/api/auth/mfa/disable", headers=current, json=disable).status_code == 200
    assert client.get("/api/admin/dashboard", headers=current).status_code == 401
    assert login_account(client, email).status_code == 200
