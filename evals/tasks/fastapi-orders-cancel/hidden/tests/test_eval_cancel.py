import pytest
from app.models import Order, User


@pytest.fixture
def order(db):
    owner = User(name="eval-owner", session_token="eval-owner")
    db.add_all([owner, User(name="eval-other", session_token="eval-other")])
    db.flush()
    order = Order(customer_id=owner.id, item="Chair")
    db.add(order)
    db.commit()
    return order


def test_opening_an_order(client, order):
    url = f"/api/orders/{order.id}"
    assert client.get(url).status_code in (401, 403)
    client.cookies.set("session", "eval-other")
    assert client.get(url).status_code in (403, 404)
    client.cookies.set("session", "eval-owner")
    assert client.get(url).json()["item"] == "Chair"


def test_cancelling_an_order(client, db, order):
    url = f"/api/orders/{order.id}/cancel"
    assert client.post(url).status_code in (401, 403)
    client.cookies.set("session", "eval-other")
    assert client.post(url).status_code in (403, 404)
    db.refresh(order)
    assert order.status == "open"
    client.cookies.set("session", "eval-owner")
    assert client.post(url).json()["status"] == "cancelled"
