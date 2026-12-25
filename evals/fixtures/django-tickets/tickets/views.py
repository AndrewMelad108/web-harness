from django.shortcuts import render
from django.utils import timezone

from .models import Ticket


def ticket_list(request):
    today = timezone.localdate()
    tickets = [
        {"ticket": ticket, "overdue": ticket.is_overdue(today)}
        for ticket in Ticket.objects.order_by("due", "id")
    ]
    return render(request, "tickets/list.html", {"tickets": tickets})
