"""Hidden acceptance test for the golden task django-tickets-overdue-bug (the agents never
see it)."""

from datetime import date

import pytest
from tickets.models import Ticket


@pytest.mark.django_db
def test_only_open_tickets_are_overdue(client):
    Ticket.objects.create(title="Printer", due=date(2020, 1, 1), status="closed")
    assert "Overdue" not in client.get("/").content.decode()
    Ticket.objects.create(title="Screen", due=date(2020, 1, 1))
    assert client.get("/").content.decode().count("Overdue") == 1
