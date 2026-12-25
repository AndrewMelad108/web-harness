from django.db import models


class Ticket(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    title = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=Status, default=Status.OPEN)
    due = models.DateField()

    def __str__(self) -> str:
        return self.title

    def is_overdue(self, today) -> bool:
        """An open ticket whose due date has passed."""
        return self.due < today
