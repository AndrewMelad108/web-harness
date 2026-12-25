import pytest
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from orders.models import Order


@pytest.fixture
def order(db):
    owner = User.objects.create_user("eval-owner")
    User.objects.create_user("eval-other")
    return Order.objects.create(customer=owner, item="Chair")


def test_the_page(client, order):
    url = f"/orders/{order.pk}/"
    assert client.get(url).status_code in (302, 401, 403)
    client.force_login(User.objects.get(username="eval-other"))
    assert client.get(url).status_code in (403, 404)
    client.force_login(order.customer)
    assert "Chair" in client.get(url).content.decode()


def test_the_api(order):
    url = f"/api/orders/{order.pk}/cancel/"
    api = APIClient()
    assert api.post(url).status_code in (401, 403)
    api.force_authenticate(User.objects.get(username="eval-other"))
    assert api.post(url).status_code in (403, 404)
    order.refresh_from_db()
    assert order.status == "open"
    api.force_authenticate(order.customer)
    assert api.post(url).json()["status"] == "cancelled"
