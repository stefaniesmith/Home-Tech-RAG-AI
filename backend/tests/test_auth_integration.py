"""Run against a unique, disposable PostgreSQL schema, never existing app tables."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hometech.core.security import COOKIE_NAME, token_hash
from hometech.db.models import (
    AuthSession,
    Conversation,
    Device,
    Household,
    HouseholdInvitation,
    HouseholdMember,
    User,
)
from hometech.db.session import Base
from hometech.main import create_app
from hometech.repositories.resources import accessible_devices, get_conversation, get_device
from hometech.services.auth import authenticate
from hometech.services.errors import ApplicationError

ORIGIN = "http://localhost:5173"
PASSWORD = "several memorable words together"


def register(client, email="alice@example.com", **extra):
    client.cookies.clear()
    return client.post(
        "/api/auth/register",
        json={
            "first_name": "Alice",
            "last_name": "Smith",
            "email": email,
            "password": PASSWORD,
            **extra,
        },
    )


def invitation(client):
    session = client.get("/api/auth/session").json()
    response = client.post(
        "/api/household/invitations", headers={"X-CSRF-Token": session["csrf_token"]}, json={}
    )
    assert response.status_code == 201, response.text
    return response.json()["url"].split("#invite=")[1]


def test_registration_session_and_logout(client, app_db):
    response = register(client, "ALICE@EXAMPLE.COM")
    assert response.status_code == 201, response.text
    view = response.json()
    assert view["user"]["email"] == "alice@example.com"
    assert view["household"]["member_count"] == 1
    assert view["household"]["name"] == "My household"
    cookie = client.cookies[COOKIE_NAME]
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "SameSite=lax" in response.headers["set-cookie"]
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/api/auth/session").json() == view
    with Session(app_db[1]) as db:
        user = db.scalar(select(User))
        assert user.password_hash.startswith("$argon2id$")
        assert PASSWORD not in user.password_hash
        assert db.get(AuthSession, cookie) is None
        assert db.get(AuthSession, token_hash(cookie)) is not None
    assert client.post("/api/auth/logout", json={}).status_code == 403
    assert (
        client.post(
            "/api/auth/logout", headers={"X-CSRF-Token": view["csrf_token"]}, json={}
        ).status_code
        == 204
    )
    assert client.get("/api/auth/session").status_code == 401
    client.cookies.set(COOKIE_NAME, cookie)
    assert client.get("/api/auth/session").status_code == 401


def test_login_rotates_session_and_rejects_wrong_password(client, app_db):
    register(client)
    old_cookie = client.cookies[COOKIE_NAME]
    bad = client.post(
        "/api/auth/login", json={"email": "alice@example.com", "password": "incorrect"}
    )
    unknown = client.post(
        "/api/auth/login", json={"email": "unknown@example.com", "password": "incorrect"}
    )
    assert bad.status_code == unknown.status_code == 401
    assert bad.json() == unknown.json()
    response = client.post(
        "/api/auth/login", json={"email": "ALICE@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    assert client.cookies[COOKIE_NAME] != old_cookie
    with Session(app_db[1]) as db:
        assert db.get(AuthSession, token_hash(old_cookie)) is None


def test_expired_session_denied(client, app_db):
    register(client)
    with Session(app_db[1]) as db:
        db.execute(update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        db.commit()
    assert client.get("/api/auth/session").status_code == 401


def test_invitation_joins_household_without_creating_extra(client, app_db):
    alice = register(client).json()
    token = invitation(client)
    preview = client.post("/api/invitations/preview", json={"token": token})
    assert preview.status_code == 200
    assert set(preview.json()) == {"household_name", "expires_at"}
    bob = register(client, "bob@example.com", first_name="Bob", invitation_token=token)
    assert bob.status_code == 201, bob.text
    assert bob.json()["household"]["id"] == alice["household"]["id"]
    assert bob.json()["household"]["member_count"] == 2
    with Session(app_db[1]) as db:
        assert db.scalar(select(func.count()).select_from(Household)) == 1
        assert db.scalar(select(func.count()).select_from(HouseholdMember)) == 2
        assert db.scalar(select(HouseholdInvitation)).token_hash != token
    assert client.post("/api/invitations/preview", json={"token": token}).status_code == 410
    assert register(client, "charlie@example.com", invitation_token=token).status_code == 410
    with Session(app_db[1]) as db:
        assert db.scalar(select(User).where(User.email == "charlie@example.com")) is None


def test_expired_invalid_and_duplicate_registration_preserve_invitation(client, app_db):
    register(client)
    token = invitation(client)
    duplicate = register(client, invitation_token=token)
    assert duplicate.status_code == 409
    assert client.post("/api/invitations/preview", json={"token": token}).status_code == 200
    with Session(app_db[1]) as db:
        db.execute(
            update(HouseholdInvitation).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        db.commit()
    assert register(client, "bob@example.com", invitation_token=token).status_code == 410
    assert register(client, "bob@example.com", invitation_token="x" * 43).status_code == 410
    with Session(app_db[1]) as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1


def test_invitation_can_be_claimed_only_once_concurrently(client, app_db):
    register(client)
    token = invitation(client)
    app, engine = app_db

    def claim(email):
        with TestClient(create_app(app.state.settings), headers={"Origin": ORIGIN}) as other:
            return register(other, email, invitation_token=token).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, ["bob@example.com", "charlie@example.com"]))
    assert sorted(results) == [201, 410]
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(User)) == 2


def test_existing_signed_in_account_cannot_consume_invitation(client):
    register(client)
    token = invitation(client)
    response = client.post(
        "/api/auth/register",
        json={
            "first_name": "Bob",
            "last_name": "Smith",
            "email": "bob@example.com",
            "password": PASSWORD,
            "invitation_token": token,
        },
    )
    assert response.status_code == 409
    assert client.post("/api/invitations/preview", json={"token": token}).status_code == 200


def test_origin_csrf_identity_and_validation_boundaries(client):
    assert (
        client.post(
            "/api/auth/register",
            headers={"Origin": "https://untrusted.example"},
            json={
                "first_name": "Alice",
                "last_name": "Smith",
                "email": "alice@example.com",
                "password": PASSWORD,
            },
        ).status_code
        == 403
    )
    invalid = register(client, password="secret")
    assert invalid.status_code == 422
    assert "secret" not in invalid.text
    assert register(client, user_id=str(uuid4())).status_code == 422
    response = register(client)
    csrf = response.json()["csrf_token"]
    assert client.post("/api/household/invitations", json={}).status_code == 403
    assert (
        client.post(
            "/api/household/invitations", headers={"X-CSRF-Token": "wrong"}, json={}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/household/invitations",
            headers={"Origin": "https://untrusted.example", "X-CSRF-Token": csrf},
            json={},
        ).status_code
        == 403
    )
    client.cookies.clear()
    assert client.post("/api/household/invitations", json={}).status_code == 401


def test_login_rate_limit(client):
    client.app.state.settings.auth_login_limit = 2
    payload = {"email": "unknown@example.com", "password": PASSWORD}
    assert client.post("/api/auth/login", json=payload).status_code == 401
    assert client.post("/api/auth/login", json=payload).status_code == 401
    blocked = client.post("/api/auth/login", json=payload)
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "60"


def test_resource_authorization_and_ownership_constraints(client, app_db):
    alice = register(client).json()
    token = invitation(client)
    bob = register(client, "bob@example.com", invitation_token=token).json()
    outsider = register(client, "outsider@example.com").json()
    from uuid import UUID

    with Session(app_db[1]) as db:
        shared = Device(
            name="Shared",
            category="Other",
            manufacturer="Maker",
            household_id=UUID(alice["household"]["id"]),
        )
        personal = Device(
            name="Personal",
            category="Other",
            manufacturer="Maker",
            owner_user_id=UUID(alice["user"]["id"]),
        )
        private_chat = Conversation(user_id=UUID(alice["user"]["id"]), title="Private")
        db.add_all([shared, personal, private_chat])
        db.commit()
        a = {"user_id": UUID(alice["user"]["id"]), "household_id": UUID(alice["household"]["id"])}
        b = {"user_id": UUID(bob["user"]["id"]), "household_id": UUID(bob["household"]["id"])}
        o = {
            "user_id": UUID(outsider["user"]["id"]),
            "household_id": UUID(outsider["household"]["id"]),
        }
        assert {d.id for d in db.scalars(accessible_devices(**a))} == {shared.id, personal.id}
        assert get_device(db, shared.id, **b).id == shared.id
        for resource, context in [(personal.id, b), (shared.id, o), (personal.id, o)]:
            with pytest.raises(ApplicationError) as error:
                get_device(db, resource, **context)
            assert error.value.status_code == 404
        assert get_conversation(db, private_chat.id, user_id=a["user_id"]).id == private_chat.id
        with pytest.raises(ApplicationError):
            get_conversation(db, private_chat.id, user_id=b["user_id"])
        for ownership in [{}, {"household_id": a["household_id"], "owner_user_id": a["user_id"]}]:
            with pytest.raises(IntegrityError), db.begin_nested():
                db.add(Device(name="Invalid", category="Other", manufacturer="Maker", **ownership))
                db.flush()
        with pytest.raises(IntegrityError), db.begin_nested():
            db.add(HouseholdMember(user_id=a["user_id"], household_id=o["household_id"]))
            db.flush()


def test_current_membership_is_read_each_request(client, app_db):
    register(client)
    cookie = client.cookies[COOKIE_NAME]
    with Session(app_db[1]) as db:
        original = authenticate(db, cookie)
        household = Household(name="Changed membership")
        db.add(household)
        db.flush()
        db.execute(
            update(HouseholdMember)
            .where(HouseholdMember.user_id == original.user_id)
            .values(household_id=household.id)
        )
        db.commit()
    assert client.get("/api/auth/session").json()["household"]["name"] == "Changed membership"


def test_migration_round_trip_matches_models(app_db, monkeypatch):
    from pathlib import Path

    from alembic import command
    from alembic.autogenerate import compare_metadata
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from sqlalchemy import inspect

    engine = app_db[1]
    Base.metadata.drop_all(engine)
    monkeypatch.setenv("ADMIN_DATABASE_URL", engine.url.render_as_string(hide_password=False))
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
    command.downgrade(config, "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]
    command.upgrade(config, "head")


def test_secure_cookie_flag_is_configurable(client):
    client.app.state.settings.auth_cookie_secure = True
    response = register(client)
    assert response.status_code == 201
    assert "; Secure" in response.headers["set-cookie"]


def test_non_ascii_csrf_header_is_rejected(client):
    register(client)
    assert (
        client.post(
            "/api/household/invitations", headers={b"x-csrf-token": b"\xe9"}, json={}
        ).status_code
        == 403
    )


def test_update_profile(client):
    view = register(client).json()
    body = {"first_name": " Alice ", "last_name": " Smith ", "email": "NEW@example.com"}
    assert client.patch("/api/auth/profile", json=body).status_code == 403
    headers = {"X-CSRF-Token": view["csrf_token"]}
    response = client.patch("/api/auth/profile", json=body, headers=headers)
    assert response.status_code == 200
    assert response.json()["user"]["name"] == "Alice Smith"
    assert response.json()["user"]["first_name"] == "Alice"
    assert response.json()["user"]["email"] == "new@example.com"
    assert client.get("/api/auth/session").json() == response.json()
    assert (
        client.patch(
            "/api/auth/profile", json={**body, "first_name": " "}, headers=headers
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/login", json={"email": "new@example.com", "password": PASSWORD}
        ).status_code
        == 200
    )


def test_update_profile_duplicate_email_rolls_back(client):
    register(client, "taken@example.com")
    view = register(client).json()
    response = client.patch(
        "/api/auth/profile",
        json={"first_name": "Changed", "last_name": "", "email": "TAKEN@example.com"},
        headers={"X-CSRF-Token": view["csrf_token"]},
    )
    assert response.status_code == 409
    assert client.get("/api/auth/session").json()["user"] == view["user"]
