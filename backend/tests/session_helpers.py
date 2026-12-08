from app.core.sessions import session_cookie_name

PASSWORD = "correct horse battery"


def register_account(client, email: str, password: str = PASSWORD, *, name: str | None = None):
    return client.post("/api/auth/register", json={
        "email": email, "password": password, "full_name": name or email.split("@")[0],
    })


def login_account(client, email: str, password: str = PASSWORD, **extra):
    return client.post("/api/auth/login", json={"email": email, "password": password, **extra})


def session_headers(response):
    assert response.status_code == 200, response.text
    cookie = session_cookie_name()
    return {"Cookie": f"{cookie}={response.cookies[cookie]}", "X-CSRF-Token": response.json()["csrf_token"]}


def auth_headers(client, email: str):
    assert register_account(client, email).status_code == 201
    headers = session_headers(login_account(client, email))
    client.cookies.clear()
    return headers
