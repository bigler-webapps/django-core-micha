from django.db import transaction
from django.urls import path

from .views import ShopPaymentCancelView, ShopPaymentView

# Outside ATOMIC_REQUESTS: the state BCO reports is committed before the app's reaction runs.
urlpatterns = [
    path("payments/<str:reference>/", transaction.non_atomic_requests(ShopPaymentView.as_view()),
         name="dcm-shop-payment"),
    path("payments/<str:reference>/cancel/", transaction.non_atomic_requests(ShopPaymentCancelView.as_view()),
         name="dcm-shop-payment-cancel"),
]
