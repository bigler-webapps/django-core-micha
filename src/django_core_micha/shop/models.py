"""The stored payments of an app's orders. No data of the customer is kept."""
from decimal import Decimal

from django.db import models
from django.db.models import F, Q


class ShopPayment(models.Model):
    OPEN = "open"
    PROCESSING = "processing"
    PAID = "paid"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    STATES = (OPEN, PROCESSING, PAID, EXPIRED, CANCELLED)
    PENDING = (OPEN, PROCESSING)
    ENDED = (EXPIRED, CANCELLED)

    reference = models.CharField(max_length=128, unique=True)
    # Null only for a payment BCO reports as paid that the app does not know (a restored database).
    order_key = models.CharField(max_length=64, null=True, blank=True)
    order_number = models.CharField(max_length=40)
    environment = models.CharField(max_length=16)
    amount = models.PositiveBigIntegerField()  # Rappen
    language = models.CharField(max_length=2, blank=True)  # blank only for an unknown payment
    state = models.CharField(max_length=10, choices=[(s, s) for s in STATES], default=OPEN)
    url = models.TextField(blank=True, default="")  # the payment page; empty when the app never received it
    expires_at = models.DateTimeField(null=True, blank=True)
    refunded_amount = models.PositiveBigIntegerField(default=0)  # Rappen
    disputed = models.BooleanField(default=False)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    asked_at = models.DateTimeField(null=True, blank=True)  # when BCO was last asked about this payment
    mismatched_at = models.DateTimeField(null=True, blank=True)  # BCO reported paid with another amount
    late_money_at = models.DateTimeField(null=True, blank=True)  # money reported for an ended payment

    # Notes on the reactions, written in the transaction of the reaction itself.
    paid_handled_at = models.DateTimeField(null=True, blank=True)
    ended_handled_at = models.DateTimeField(null=True, blank=True)
    refunded_handled_amount = models.PositiveBigIntegerField(default=0)
    disputed_handled_at = models.DateTimeField(null=True, blank=True)
    unknown_handled_at = models.DateTimeField(null=True, blank=True)
    late_money_handled_at = models.DateTimeField(null=True, blank=True)
    failures_told = models.JSONField(default=list, blank=True)  # reactions whose first failure the app was told

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("environment", "order_key"), name="dcm_shop_one_payment_per_order"),
        ]
        indexes = [models.Index(fields=("environment", "state"), name="dcm_shop_env_state")]

    @property
    def amount_chf(self):
        return Decimal(self.amount).scaleb(-2)

    @property
    def refunded_amount_chf(self):
        return Decimal(self.refunded_amount).scaleb(-2)

    @classmethod
    def reaction_due_filter(cls):
        """The rows with at least one outstanding reaction; mirrors ``reactions.is_due``."""
        known = Q(order_key__isnull=False)
        return (
            known & Q(state=cls.PAID, paid_handled_at__isnull=True)
            | known & Q(state__in=cls.ENDED, ended_handled_at__isnull=True)
            | known & Q(state=cls.PAID) & ~Q(refunded_amount=F("refunded_handled_amount"))
            | known & Q(state=cls.PAID, disputed=True, disputed_handled_at__isnull=True)
            | Q(order_key__isnull=True, unknown_handled_at__isnull=True)
            | Q(late_money_at__isnull=False, late_money_handled_at__isnull=True)
        )


class ShopSyncState(models.Model):
    """Up to which time of BCO the list of changes is read and stored, per environment."""

    environment = models.CharField(max_length=16, unique=True)
    read_until = models.DateTimeField(null=True, blank=True)
