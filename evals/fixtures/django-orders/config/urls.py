from django.contrib.auth.views import LoginView
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from orders import views

router = DefaultRouter()
router.register("orders", views.OrderViewSet, basename="order")

urlpatterns = [
    path("login/", LoginView.as_view(template_name="orders/login.html"), name="login"),
    path("orders/", views.order_list, name="order-list"),
    path("api/", include(router.urls)),
]
