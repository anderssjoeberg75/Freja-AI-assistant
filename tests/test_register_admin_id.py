"""The first account registered on a fresh install must not become the administrator.

require_admin() treats user id 1 as the administrator, but no owner row is seeded, so on an
empty users table the first /api/auth/register call used to receive id 1 and full admin rights.
"""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.models import Base, User
from backend.routes import auth as auth_routes


@pytest.fixture
def empty_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    yield db
    db.close()


def test_reserve_admin_takes_id_1_on_an_empty_table(empty_db):
    auth_routes._reserve_admin_user_id(empty_db)
    user = User(email="family@example.com", password_hash="x", is_active=1)
    empty_db.add(user)
    empty_db.flush()
    assert user.id != 1
    owner = empty_db.query(User).filter(User.id == 1).one()
    assert owner.email == "admin@freja.local"
    # The placeholder password is a real bcrypt hash of an unknown secret: login fails cleanly.
    assert auth_routes.verify_password("", owner.password_hash) is False


def test_reserve_admin_is_a_noop_when_users_exist(empty_db):
    empty_db.add(User(email="owner@example.com", password_hash="x", is_active=1))
    empty_db.flush()
    auth_routes._reserve_admin_user_id(empty_db)
    assert empty_db.query(User).count() == 1


def test_first_registration_does_not_get_admin_rights(empty_db, monkeypatch):
    from contextlib import contextmanager
    from starlette.requests import Request

    @contextmanager
    def fake_session():
        yield empty_db

    monkeypatch.setenv("FREJA_ALLOW_REGISTRATION", "true")
    monkeypatch.setattr(auth_routes, "get_db_session", fake_session)
    request = Request({"type": "http", "headers": [], "client": ("203.0.113.9", 1234)})
    resp = auth_routes.register(
        auth_routes.RegisterRequest(email="first@example.com", password="password123"), request
    )
    assert resp.user_id != 1
    new_user = empty_db.query(User).filter(User.id == resp.user_id).one()
    with pytest.raises(HTTPException) as exc:
        auth_routes.require_admin(new_user)
    assert exc.value.status_code == 403
