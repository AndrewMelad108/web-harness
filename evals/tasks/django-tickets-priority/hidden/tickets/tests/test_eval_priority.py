"""Hidden acceptance test for the golden task django-tickets-priority (the agents never see it)."""

from datetime import date

import pytest
from tickets.models import Ticket


@pytest.mark.django_db
def test_priority_is_shown_and_filters(client):
    Ticket.objects.create(title="Printer", due=date(2026, 1, 1), priority="high")
    Ticket.objects.create(title="Screen", due=date(2026, 1, 1))
    page = client.get("/").content.decode()
    assert "Printer (Open, High)" in page
    assert "Screen (Open, Normal)" in page
    page = client.get("/?priority=high").content.decode()
    assert "Printer" in page
    assert "Screen" not in page
    page = client.get("/?priority=nonsense").content.decode()
    assert "Printer" in page and "Screen" in page
