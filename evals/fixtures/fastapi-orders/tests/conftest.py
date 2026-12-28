import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import Order, User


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
    user = User(name="mona", session_token="mona-session")
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def lamp(db, mona):
    order = Order(customer_id=mona.id, item="Lamp")
    db.add(order)
    db.commit()
    return order


@pytest.fixture
def signed_in(client, mona):
    client.cookies.set("session", mona.session_token)
    return client
