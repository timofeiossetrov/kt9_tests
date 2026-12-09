"""Тесты API веб-приложения: регистрация, вход, просмотр и редактирование профиля.

Запуск:  pytest -v test_app.py
Адрес API задаётся переменной окружения API_URL (по умолчанию http://localhost:8000/api).
Предполагаемые эндпоинты: POST /register, POST /login, GET /profile, PUT /profile.
"""
import asyncio
import os
import uuid

import httpx
import pytest

API_URL = os.getenv("API_URL", "http://localhost:8000/api")


# Фикстура event_loop (по условию задания). В новых версиях pytest-asyncio
# её переопределение объявлено устаревшим, но для старых версий она работает.
@pytest.fixture(scope="module")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
async def client():
    async with httpx.AsyncClient(base_url=API_URL, timeout=10) as c:
        yield c


def make_user():
    """Уникальный пользователь, чтобы тесты не зависели друг от друга."""
    uid = uuid.uuid4().hex[:8]
    return {
        "username": f"user_{uid}",
        "password": "StrongPass123!",
        "email": f"user_{uid}@example.com",
        "name": "Test User",
    }


@pytest.fixture
async def registered_user(client):
    user = make_user()
    r = await client.post("/register", json=user)
    assert r.status_code == 201, r.text
    return user


@pytest.fixture
async def auth_headers(client, registered_user):
    r = await client.post(
        "/login",
        json={"username": registered_user["username"], "password": registered_user["password"]},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# ---------- Регистрация ----------
@pytest.mark.asyncio
async def test_register_success(client):
    r = await client.post("/register", json=make_user())
    assert r.status_code == 201
    assert "access_token" in r.json()


@pytest.mark.asyncio
async def test_register_duplicate_username(client, registered_user):
    r = await client.post("/register", json=registered_user)
    assert r.status_code in (400, 409)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value",
    [
        ("username", ""),
        ("password", ""),
        ("email", "not-an-email"),
        ("email", ""),
        ("username", "a" * 1000),
        ("name", "<script>alert(1)</script>"),
    ],
)
async def test_register_invalid_data(client, field, value):
    user = make_user()
    user[field] = value
    r = await client.post("/register", json=user)
    assert r.status_code in (400, 422)


@pytest.mark.asyncio
async def test_register_missing_fields(client):
    r = await client.post("/register", json={"username": "only_name"})
    assert r.status_code == 422


# ---------- Вход ----------
@pytest.mark.asyncio
async def test_login_success(client, registered_user):
    r = await client.post(
        "/login",
        json={"username": registered_user["username"], "password": registered_user["password"]},
    )
    assert r.status_code == 200
    assert "access_token" in r.json()


@pytest.mark.asyncio
async def test_login_wrong_password(client, registered_user):
    r = await client.post(
        "/login", json={"username": registered_user["username"], "password": "wrong"}
    )
    assert r.status_code in (400, 401)
    assert "access_token" not in r.json()


@pytest.mark.asyncio
async def test_login_unknown_user(client):
    r = await client.post("/login", json={"username": "no_such_user_xyz", "password": "x"})
    assert r.status_code in (400, 401)


# ---------- Профиль ----------
@pytest.mark.asyncio
async def test_get_profile(client, registered_user, auth_headers):
    r = await client.get("/profile", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == registered_user["username"]
    assert body["email"] == registered_user["email"]
    assert body["name"] == registered_user["name"]
    assert "password" not in body  # пароль не должен утекать


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer invalid.token.value"}, {"Authorization": "Basic abc"}],
)
async def test_get_profile_unauthorized(client, headers):
    r = await client.get("/profile", headers=headers)
    assert r.status_code in (401, 403)


@pytest.mark.asyncio
async def test_update_profile(client, registered_user, auth_headers):
    new = {"email": f"new_{uuid.uuid4().hex[:6]}@example.com", "name": "Updated Name"}
    r = await client.put("/profile", headers=auth_headers, json=new)
    assert r.status_code == 200
    assert r.json()["email"] == new["email"]
    assert r.json()["name"] == new["name"]
    assert r.json()["username"] == registered_user["username"]

    # изменения действительно сохранились
    r2 = await client.get("/profile", headers=auth_headers)
    assert r2.json()["name"] == "Updated Name"


@pytest.mark.asyncio
async def test_update_profile_invalid_email(client, auth_headers):
    r = await client.put("/profile", headers=auth_headers, json={"email": "bad-email"})
    assert r.status_code in (400, 422)


@pytest.mark.asyncio
async def test_update_profile_unauthorized(client):
    r = await client.put("/profile", json={"name": "Hacker"})
    assert r.status_code in (401, 403)


# ---------- Асинхронность ----------
@pytest.mark.asyncio
async def test_concurrent_registration_same_username(client):
    """Гонка: при параллельной регистрации одного логина успешной должна быть ровно одна."""
    user = make_user()
    results = await asyncio.gather(*[client.post("/register", json=user) for _ in range(5)])
    assert sum(r.status_code == 201 for r in results) == 1
