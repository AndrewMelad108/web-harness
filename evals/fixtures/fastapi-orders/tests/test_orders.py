def test_the_api_needs_a_login(client):
    assert client.get("/api/orders").status_code == 401


def test_the_api_lists_your_orders(signed_in, lamp):
    assert [row["item"] for row in signed_in.get("/api/orders").json()] == ["Lamp"]
