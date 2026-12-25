from datetime import date

import pytest

from tickets.models import Ticket


def test_an_open_ticket_past_its_date_is_overdue():
    ticket = Ticket(title="Printer", due=date(2026, 1, 1))
    assert ticket.is_overdue(date(2026, 1, 2))
    assert not ticket.is_overdue(date(2026, 1, 1))


@pytest.mark.django_db
def test_the_list_shows_every_ticket(client):
    Ticket.objects.create(title="Printer", due=date(2026, 1, 1))
    Ticket.objects.create(title="Screen", due=date(2030, 1, 1), status="closed")
    page = client.get("/").content.decode()
    assert "Printer (Open)" in page
    assert "Screen (Closed)" in page
