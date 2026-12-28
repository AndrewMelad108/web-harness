from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.clock import now
from app.db import Base, get_db
from app.main import app
from app.models import Lesson, Package, Role, Status, User


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def mona(db):
    user = User(name="mona", session_token="mona-session", wallet=50_000)
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def sara(db):
    user = User(
        name="sara",
        role=Role.tutor,
        session_token="sara-session",
        lesson_price=20_000,
        meeting_room="https://zoom.us/j/123456789",
    )
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def package(db, mona):
    package = Package(student_id=mona.id, lessons_left=3)
    db.add(package)
    db.commit()
    return package


@pytest.fixture
def paid(db, mona, sara):
    """A lesson in three days that mona paid for."""
    lesson = Lesson(
        student_id=mona.id,
        tutor_id=sara.id,
        starts_at=now() + timedelta(days=3),
        status=Status.confirmed,
        price=20_000,
        meeting_url=sara.meeting_room,
    )
    db.add(lesson)
    db.commit()
    return lesson


@pytest.fixture
def signed_in(client):
    """Sign in as somebody: signed_in(mona).get(...)."""

    def sign_in(user):
        client.cookies.set("session", user.session_token)
        return client

    return sign_in
