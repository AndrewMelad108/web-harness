import pytest
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from orders.models import Order


@pytest.fixture
def mona(db):
    return User.objects.create_user("mona", password="only-for-tests")


@pytest.fixture
def lamp(mona):
    return Order.objects.create(customer=mona, item="Lamp")


def test_the_page_shows_your_orders(client, mona, lamp):
    client.force_login(mona)
    assert "Lamp (Open)" in client.get("/orders/").content.decode()


def test_the_api_lists_your_orders(mona, lamp):
    api = APIClient()
    api.force_authenticate(mona)
    assert [row["item"] for row in api.get("/api/orders/").json()] == ["Lamp"]
