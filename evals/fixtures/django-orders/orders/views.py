from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from rest_framework.permissions import IsAuthenticated
from rest_framework.viewsets import ReadOnlyModelViewSet

from .models import Order
from .serializers import OrderSerializer


@login_required
def order_list(request):
    orders = Order.objects.filter(customer=request.user).order_by("id")
    return render(request, "orders/list.html", {"orders": orders})


class OrderViewSet(ReadOnlyModelViewSet):
    """A customer's own orders."""

    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Order.objects.filter(customer=self.request.user).order_by("id")
