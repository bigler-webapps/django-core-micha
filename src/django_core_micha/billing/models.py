from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

User = settings.AUTH_USER_MODEL
class BillingCustomer(models.Model):
    user=models.OneToOneField(User,on_delete=models.CASCADE,related_name="billing_customer")
    stripe_customer_id=models.CharField(max_length=255,unique=True)
class StripePrice(models.Model):
    app=models.CharField(max_length=80); plan_key=models.CharField(max_length=40); version=models.PositiveIntegerField()
    lookup_key=models.CharField(max_length=180,unique=True); fingerprint=models.CharField(max_length=64)
    stripe_product_id=models.CharField(max_length=255); stripe_price_id=models.CharField(max_length=255)
class Subscription(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="billing_subscriptions")
    plan_key=models.CharField(max_length=40); stripe_subscription_id=models.CharField(max_length=255,unique=True)
    status=models.CharField(max_length=32); current_period_start=models.DateTimeField(null=True,blank=True); current_period_end=models.DateTimeField(null=True,blank=True)
    cancel_at_period_end=models.BooleanField(default=False); ended_at=models.DateTimeField(null=True,blank=True)
    stripe_price_id=models.CharField(max_length=255,blank=True,default="")
    paid_term_start=models.DateTimeField(null=True,blank=True); paid_term_end=models.DateTimeField(null=True,blank=True)
class TeamPackage(models.Model):
    purchase_attempt = models.OneToOneField("CheckoutAttempt", null=True, on_delete=models.PROTECT)
    term_revision = models.PositiveBigIntegerField(null=True)
    term_start = models.DateTimeField(null=True)
    owner=models.ForeignKey(User,on_delete=models.CASCADE,related_name="billing_team_packages"); plan_key=models.CharField(max_length=40)
    seats=models.PositiveIntegerField(); starts_at=models.DateTimeField(); ends_at=models.DateTimeField(); stripe_ref=models.CharField(max_length=255,unique=True)
class TeamSeat(models.Model):
    package=models.ForeignKey(TeamPackage,on_delete=models.CASCADE,related_name="team_seats"); user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="billing_team_seats")
    PENDING="pending"; ACTIVE="active"
    STATES=((PENDING,"pending"),(ACTIVE,"active"))
    active=models.BooleanField(default=True); created_at=models.DateTimeField(default=timezone.now); removed_at=models.DateTimeField(null=True,blank=True)
    # An invitation is state=pending with active=False, so no `active=True` reader ever sees it as a seat. Rows created
    # without the field (consumer endpoints, data from before the field existed) are seats the holder already holds.
    state=models.CharField(max_length=8,choices=STATES,default=ACTIVE)
    class Meta:
        constraints=[models.UniqueConstraint(fields=("package","user"),condition=Q(active=True),name="dcm_bill_active_seat_unique"),
            models.UniqueConstraint(fields=("package","user"),condition=Q(state="pending"),name="dcm_bill_pending_seat_unique"),
            models.CheckConstraint(condition=~Q(state="pending")|Q(active=False),name="dcm_bill_pending_seat_inactive")]

class TeamBinding(models.Model):
    app = models.CharField(max_length=80)
    team = models.UUIDField()
    package = models.ForeignKey(TeamPackage, on_delete=models.PROTECT)
    revision = models.PositiveBigIntegerField()
    ceilings = models.JSONField()
    revoked = models.BooleanField(default=False)
    current = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("app", "team", "revision"), name="dcm_binding_revision"),
            models.UniqueConstraint(fields=("app", "team"), condition=Q(current=True), name="dcm_binding_team"),
            models.UniqueConstraint(fields=("package",), condition=Q(current=True), name="dcm_binding_package"),
        ]


class FreeAccess(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="billing_free_access"); granted_by_label=models.CharField(max_length=200); reason=models.TextField()
    granted_at=models.DateTimeField(default=timezone.now); revoked_at=models.DateTimeField(null=True,blank=True)
class TokenAccount(models.Model):
    user=models.ForeignKey(User,null=True,blank=True,on_delete=models.CASCADE,related_name="billing_token_accounts")
    team_package=models.ForeignKey(TeamPackage,null=True,blank=True,on_delete=models.CASCADE,related_name="billing_token_accounts")
    team=models.ForeignKey("BillingTeam",null=True,blank=True,on_delete=models.CASCADE,related_name="billing_token_accounts")
    fractional_carry_pico=models.BigIntegerField(default=0)
    class Meta:
        constraints=[models.CheckConstraint(condition=(Q(user__isnull=False,team_package__isnull=True,team__isnull=True)|Q(user__isnull=True,team_package__isnull=False,team__isnull=True)|Q(user__isnull=True,team_package__isnull=True,team__isnull=False)),name="dcm_bill_account_one_owner"),models.UniqueConstraint(fields=("user",),condition=Q(user__isnull=False),name="dcm_bill_account_user_unique"),models.UniqueConstraint(fields=("team_package",),condition=Q(team_package__isnull=False),name="dcm_bill_account_team_unique"),models.UniqueConstraint(fields=("team",),condition=Q(team__isnull=False),name="dcm_bill_account_pool_unique"),models.CheckConstraint(condition=Q(fractional_carry_pico__gte=0, fractional_carry_pico__lt=10**10),name="dcm_bill_carry_range")]
class TokenEntry(models.Model):
    KINDS=[(x,x) for x in ("grant","purchase","debit","expiry","adjustment")]
    account=models.ForeignKey(TokenAccount,on_delete=models.CASCADE,related_name="entries"); kind=models.CharField(max_length=16,choices=KINDS); amount=models.BigIntegerField()
    expires_at=models.DateTimeField(null=True,blank=True); remaining=models.BigIntegerField(null=True,blank=True); purpose=models.CharField(max_length=120,blank=True); reference=models.CharField(max_length=255,blank=True); app=models.CharField(max_length=80,blank=True,default=""); created_at=models.DateTimeField(default=timezone.now)
    class Meta:
        constraints=[models.UniqueConstraint(fields=("account","kind","reference"),condition=~Q(reference=""),name="dcm_bill_ledger_ref_unique")]

class TokenDebitSource(models.Model):
    """Which credit entry a debit took tokens from and how many, so a reversal can restore each portion with its own expiry."""
    debit=models.ForeignKey(TokenEntry,on_delete=models.CASCADE,related_name="debit_sources")
    source=models.ForeignKey(TokenEntry,on_delete=models.CASCADE,related_name="debit_uses")
    amount=models.PositiveBigIntegerField()
    class Meta:
        constraints=[models.UniqueConstraint(fields=("debit","source"),name="dcm_bill_debit_source_unique"),
                     models.CheckConstraint(condition=Q(amount__gt=0),name="dcm_bill_debit_source_positive")]

class ImmutableMeteringModel(models.Model):
    """Prevent instance-level edits or deletion of recorded financial facts."""
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("immutable_record")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("immutable_record")

class FxRateSnapshot(ImmutableMeteringModel):
    provider=models.CharField(max_length=80)
    published_at=models.DateTimeField()
    quote_date=models.DateField()
    effective_at=models.DateTimeField()
    base=models.CharField(max_length=3, default="USD")
    rates=models.JSONField()
    revision=models.PositiveIntegerField()
    content_id=models.CharField(max_length=64, unique=True)
    created_at=models.DateTimeField(default=timezone.now)

    class Meta:
        constraints=[models.UniqueConstraint(fields=("provider", "quote_date", "revision"), name="dcm_bill_fx_revision_unique")]

class PublishedCatalogue(ImmutableMeteringModel):
    app=models.CharField(max_length=80)
    scope=models.CharField(max_length=16)
    revision=models.PositiveIntegerField()
    content=models.JSONField()
    content_id=models.CharField(max_length=64)
    created_at=models.DateTimeField(default=timezone.now)

    class Meta:
        constraints=[models.UniqueConstraint(fields=("app", "scope", "revision"), name="dcm_bill_catalogue_revision_uq")]

class PublishedPriceIdentity(ImmutableMeteringModel):
    catalogue=models.ForeignKey(PublishedCatalogue, on_delete=models.PROTECT, related_name="prices")
    offer_key=models.CharField(max_length=40)
    term=models.CharField(max_length=16)
    currency=models.CharField(max_length=3)
    amount_minor=models.PositiveIntegerField()
    price_ref=models.CharField(max_length=255)

    class Meta:
        constraints=[models.UniqueConstraint(fields=("catalogue", "offer_key", "term", "currency"), name="dcm_bill_published_price_uq")]

class AIReservation(models.Model):
    binding = models.ForeignKey("TeamBinding", null=True, on_delete=models.PROTECT)
    team_member_id = models.CharField(max_length=255, null=True)
    team_operation = models.CharField(max_length=64, null=True, unique=True)
    team_term = models.PositiveBigIntegerField(null=True)
    account=models.ForeignKey(TokenAccount, on_delete=models.CASCADE, related_name="ai_reservations")
    reference=models.CharField(max_length=255)
    purpose=models.CharField(max_length=120)
    source_id=models.CharField(max_length=192, blank=True)
    model=models.CharField(max_length=120)
    status=models.CharField(max_length=16, choices=[(x, x) for x in ("reserved", "settled", "released", "uncertain")])
    request_fingerprint=models.CharField(max_length=64)
    reserved_pico=models.BigIntegerField()
    internal_usage=models.BooleanField(default=False)
    allowance_pico=models.BigIntegerField(default=0)
    precedence=models.CharField(max_length=24)
    source_currency=models.CharField(max_length=3)
    tariff_version=models.CharField(max_length=80)
    pinned_rates=models.JSONField()
    fx_snapshot=models.ForeignKey(FxRateSnapshot, null=True, on_delete=models.PROTECT)
    hold_expires_at=models.DateTimeField()
    created_at=models.DateTimeField(default=timezone.now)
    resolved_at=models.DateTimeField(null=True)
    release_reason=models.CharField(max_length=120, blank=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=("account", "reference"), name="dcm_bill_ai_hold_unique")]
        indexes=[models.Index(fields=("account", "status"), name="dcm_bill_hold_status_idx")]

class AISettlement(ImmutableMeteringModel):
    reservation=models.OneToOneField(AIReservation, on_delete=models.CASCADE, related_name="settlement")
    usage=models.JSONField()
    usage_fingerprint=models.CharField(max_length=64)
    source_amount=models.CharField(max_length=64)
    actual_pico=models.BigIntegerField()
    charged_pico=models.BigIntegerField()
    allowance_pico=models.BigIntegerField(default=0)
    overrun_pico=models.BigIntegerField()
    tokens_debited=models.BigIntegerField()
    carry_before_pico=models.BigIntegerField()
    carry_after_pico=models.BigIntegerField()
    debit_entry=models.ForeignKey(TokenEntry, null=True, on_delete=models.SET_NULL, related_name="ai_settlements")
    created_at=models.DateTimeField(default=timezone.now)

class AISettlementReversal(ImmutableMeteringModel):
    settlement=models.OneToOneField(AISettlement, on_delete=models.CASCADE, related_name="reversal")
    reason=models.CharField(max_length=120)
    tokens_restored=models.BigIntegerField()
    carry_before_pico=models.BigIntegerField()
    carry_after_pico=models.BigIntegerField()
    restore_entry=models.ForeignKey(TokenEntry, null=True, on_delete=models.SET_NULL, related_name="ai_settlement_reversals")
    created_at=models.DateTimeField(default=timezone.now)
class StripeEvent(models.Model):
    event_id=models.CharField(max_length=255,unique=True); type=models.CharField(max_length=120); status=models.CharField(max_length=24); received_at=models.DateTimeField(default=timezone.now); processed_at=models.DateTimeField(null=True,blank=True); error_text=models.CharField(max_length=120,blank=True)
class AICostRecord(models.Model):
    provider=models.CharField(max_length=80); model=models.CharField(max_length=120); user=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL)
    unit=models.CharField(max_length=16,default="token")
    audio_seconds=models.DecimalField(max_digits=16,decimal_places=3,null=True,blank=True)
    source_id=models.CharField(max_length=192,blank=True,default="",db_index=True)
    input_tokens=models.PositiveBigIntegerField(default=0); output_tokens=models.PositiveBigIntegerField(default=0)
    cache_tokens=models.PositiveBigIntegerField(default=0); cache_read_tokens=models.PositiveBigIntegerField(default=0)
    cache_write_tokens=models.PositiveBigIntegerField(default=0)
    cost_usd_micros=models.PositiveBigIntegerField(null=True,blank=True)
    price_basis=models.JSONField(default=dict)
    usage_status=models.CharField(max_length=16,choices=(("reported","reported"),("unresolved","unresolved")),default="reported")
    settlement_status=models.CharField(max_length=16,choices=(("pending","pending"),("settled","settled"),("not_required","not_required")),default="not_required")
    purpose=models.CharField(max_length=120); reference=models.CharField(max_length=255,blank=True); operation_reference=models.CharField(max_length=255,null=True,blank=True); app=models.CharField(max_length=80,blank=True,default="",db_index=True); created_at=models.DateTimeField(default=timezone.now)
    class Meta:
        constraints=[models.UniqueConstraint(fields=("app","purpose","operation_reference"),condition=Q(operation_reference__isnull=False),name="dcm_bill_ai_cost_ref_unique")]

class Purchase(models.Model):
    KINDS=[(x,x) for x in ("subscription","team_package","token_package")]
    STATUSES=[(x,x) for x in ("active","withdrawn")]
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="billing_purchases")
    kind=models.CharField(max_length=24,choices=KINDS); plan_key=models.CharField(max_length=40)
    stripe_object_id=models.CharField(max_length=255,unique=True); stripe_payment_intent_id=models.CharField(max_length=255,blank=True)
    stripe_invoice_id=models.CharField(max_length=255,blank=True); amount_paid_cents=models.PositiveBigIntegerField(); currency=models.CharField(max_length=8)
    billing_country=models.CharField(max_length=2,blank=True); has_business_tax_id=models.BooleanField(default=False)
    purchased_at=models.DateTimeField(); term_start=models.DateTimeField(null=True,blank=True); term_end=models.DateTimeField(null=True,blank=True)
    grant_references=models.JSONField(default=list); tokens_granted=models.PositiveBigIntegerField(default=0)
    status=models.CharField(max_length=16,choices=STATUSES,default="active"); withdrawn_at=models.DateTimeField(null=True,blank=True)
    refund_cents=models.PositiveBigIntegerField(null=True,blank=True); stripe_refund_id=models.CharField(max_length=255,blank=True)
    withdrawal_note=models.TextField(blank=True); withdrawal_email_sent=models.BooleanField(default=False)

class CheckoutAttempt(models.Model):
    team_uuid = models.UUIDField(null=True)
    team_environment = models.CharField(max_length=80, null=True)
    STATUSES=[(x,x) for x in ("open","processing","paid","failed","expired")]
    reference=models.CharField(max_length=64,unique=True)
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="billing_checkout_attempts")
    app=models.CharField(max_length=80); plan_key=models.CharField(max_length=40); context=models.CharField(max_length=40)
    idempotency_key=models.CharField(max_length=64); status=models.CharField(max_length=16,choices=STATUSES,default="open")
    stripe_price_id=models.CharField(max_length=255); stripe_session_id=models.CharField(max_length=255,blank=True)
    stripe_checkout_url=models.TextField(blank=True); expires_at=models.DateTimeField(null=True)
    created_at=models.DateTimeField(default=timezone.now); updated_at=models.DateTimeField(auto_now=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=("user","app","idempotency_key"),name="dcm_bill_attempt_key_unique"),
                     models.UniqueConstraint(fields=("stripe_session_id",),condition=~Q(stripe_session_id=""),name="dcm_bill_attempt_session_unique")]


class CentralPurchase(models.Model):
    """The current state of one purchase as the central payment service reports it."""
    ENTITLING=("active","cancel_scheduled")  # paid and running
    UNFINISHED=("pending",)+ENTITLING  # not over yet: running, or a checkout the service still holds
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="billing_central_purchases")
    app=models.CharField(max_length=80)
    purchase_id=models.CharField(max_length=255)
    product_id=models.CharField(max_length=80)
    kind=models.CharField(max_length=24)
    status=models.CharField(max_length=24)
    period_start=models.DateTimeField(null=True,blank=True)
    period_end=models.DateTimeField(null=True,blank=True)
    tokens_per_period=models.PositiveBigIntegerField(default=0)
    remote_updated_at=models.DateTimeField(null=True,blank=True)
    granted_period_start=models.DateTimeField(null=True,blank=True)
    refunded_at=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(default=timezone.now)
    updated_at=models.DateTimeField(auto_now=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=("app","purchase_id"),name="dcm_bill_central_purchase_uq")]
        indexes=[models.Index(fields=("user","kind","status"),name="dcm_bill_central_user_idx")]


class BillingTeam(models.Model):
    """The team of one ``team_monthly`` purchase; a dissolved team keeps its ledger and is never revived."""
    payer=models.ForeignKey(User,on_delete=models.CASCADE,related_name="billing_teams_paid")
    purchase=models.OneToOneField(CentralPurchase,on_delete=models.CASCADE,related_name="billing_team")
    created_at=models.DateTimeField(default=timezone.now)
    dissolved_at=models.DateTimeField(null=True,blank=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=("payer",),condition=Q(dissolved_at__isnull=True),name="dcm_bill_team_live_payer")]


class BillingTeamMember(models.Model):
    """An accepted member; the payer has no row. Dissolution deletes the rows, so a person has at most one."""
    team=models.ForeignKey(BillingTeam,on_delete=models.CASCADE,related_name="members")
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="billing_team_memberships")
    created_at=models.DateTimeField(default=timezone.now)

    class Meta:
        constraints=[models.UniqueConstraint(fields=("user",),name="dcm_bill_team_member_once")]


class BillingTeamInvitation(models.Model):
    """An invitation to an e-mail address, stored lower-case whether or not an account has it."""
    PENDING="pending"; ACCEPTED="accepted"; DECLINED="declined"; WITHDRAWN="withdrawn"; ENDED="ended"
    STATUSES=[(x,x) for x in (PENDING,ACCEPTED,DECLINED,WITHDRAWN,ENDED)]
    team=models.ForeignKey(BillingTeam,on_delete=models.CASCADE,related_name="invitations")
    email=models.CharField(max_length=254)
    status=models.CharField(max_length=12,choices=STATUSES,default=PENDING)
    created_at=models.DateTimeField(default=timezone.now)

    class Meta:
        constraints=[models.UniqueConstraint(fields=("team","email"),condition=Q(status="pending"),name="dcm_bill_team_invite_pending")]
        indexes=[models.Index(fields=("email","status"),name="dcm_bill_team_invite_idx")]


class BillingTeamProject(models.Model):
    """A project bound to a team; the reference is an opaque value of the app."""
    team=models.ForeignKey(BillingTeam,on_delete=models.CASCADE,related_name="projects")
    project_ref=models.CharField(max_length=200)

    class Meta:
        constraints=[models.UniqueConstraint(fields=("team","project_ref"),name="dcm_bill_team_project_uq")]


class TrialActivation(models.Model):
    """The one free trial of an account in an app; the row stays after the trial has ended."""
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="billing_trial_activations")
    app=models.CharField(max_length=80)
    product_id=models.CharField(max_length=80)
    started_at=models.DateTimeField(default=timezone.now)
    ends_at=models.DateTimeField()
    tokens=models.PositiveBigIntegerField()

    class Meta:
        constraints=[models.UniqueConstraint(fields=("app","user"),name="dcm_bill_trial_once_uq")]


def _reference():
    import secrets
    return secrets.token_urlsafe(9)


class Contract(models.Model):
    KINDS=[(x,x) for x in ("subscription","team_package","token_package")]
    POLICIES=[(x,x) for x in ("full","prorated")]
    CONSUMER_STATUSES=[(x,x) for x in ("consumer","business","unknown")]
    PHASES=[(x,x) for x in ("initial","continuation","none")]
    STATUSES=[(x,x) for x in ("active","cancellation_scheduled","ended","withdrawn")]
    SCHEDULE_STATUSES=[(x,x) for x in ("not_needed","pending","created","failed","released","cancelled")]
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="billing_contracts")
    app=models.CharField(max_length=80,db_index=True)
    kind=models.CharField(max_length=24,choices=KINDS)
    plan_key=models.CharField(max_length=40)
    purchase=models.OneToOneField(Purchase,null=True,blank=True,on_delete=models.SET_NULL,related_name="contract")
    published_price=models.ForeignKey(PublishedPriceIdentity,null=True,blank=True,on_delete=models.PROTECT)
    stripe_object_id=models.CharField(max_length=255,db_index=True)
    reference=models.CharField(max_length=32,unique=True,default=_reference)
    terms_version=models.CharField(max_length=80,blank=True,default="")
    seller=models.CharField(max_length=255,blank=True,default="")
    withdrawal_policy=models.CharField(max_length=16,choices=POLICIES,default="prorated")
    consumer_status=models.CharField(max_length=16,choices=CONSUMER_STATUSES,default="unknown")
    billing_country=models.CharField(max_length=2,blank=True,default="")
    started_at=models.DateTimeField(default=timezone.now)
    info_delivered_at=models.DateTimeField(null=True,blank=True)
    initial_term_end=models.DateTimeField(null=True,blank=True)
    continuation_plan_key=models.CharField(max_length=40,blank=True,default="")
    continuation_stripe_price_id=models.CharField(max_length=255,blank=True,default="")
    continuation_amount_cents=models.PositiveBigIntegerField(null=True,blank=True)
    continuation_token_allowance=models.PositiveBigIntegerField(null=True,blank=True)
    continuation_interval=models.CharField(max_length=16,blank=True,default="")
    transition_guard_days=models.PositiveSmallIntegerField(default=7)
    phase=models.CharField(max_length=16,choices=PHASES,default="none")
    status=models.CharField(max_length=32,choices=STATUSES,default="active")
    cancel_effective_at=models.DateTimeField(null=True,blank=True)
    stripe_schedule_id=models.CharField(max_length=255,blank=True,default="")
    schedule_status=models.CharField(max_length=16,choices=SCHEDULE_STATUSES,default="not_needed")
    needs_review=models.BooleanField(default=False)
    review_reason=models.CharField(max_length=120,blank=True,default="")
    created_at=models.DateTimeField(default=timezone.now)
    updated_at=models.DateTimeField(auto_now=True)


class ContractPayment(models.Model):
    REASONS=[(x,x) for x in ("initial","renewal","continuation")]
    contract=models.ForeignKey(Contract,on_delete=models.CASCADE,related_name="payments")
    stripe_invoice_id=models.CharField(max_length=255,blank=True,default="")
    stripe_payment_intent_id=models.CharField(max_length=255,blank=True,default="")
    stripe_charge_id=models.CharField(max_length=255,blank=True,default="")
    amount_paid_cents=models.PositiveBigIntegerField()
    refunded_cents=models.PositiveBigIntegerField(default=0)
    currency=models.CharField(max_length=8)
    paid_at=models.DateTimeField(default=timezone.now)
    term_start=models.DateTimeField(null=True,blank=True)
    term_end=models.DateTimeField(null=True,blank=True)
    billing_reason=models.CharField(max_length=16,choices=REASONS,default="initial")
    class Meta:
        constraints=[models.UniqueConstraint(fields=("stripe_invoice_id",),condition=~Q(stripe_invoice_id=""),name="dcm_bill_invoice_unique")]


class AnnualTermReminder(models.Model):
    """Durable one-time annual-to-monthly reminder delivery state."""
    STATUSES=[(x,x) for x in ("pending","sending","failed","ambiguous","sent","unresolved","cancelled")]
    contract=models.OneToOneField(Contract,on_delete=models.CASCADE,related_name="annual_term_reminder")
    status=models.CharField(max_length=16,choices=STATUSES,default="pending",db_index=True)
    idempotency_key=models.CharField(max_length=180,unique=True)
    payload=models.JSONField(default=dict)
    due_at=models.DateTimeField()
    first_attempt_at=models.DateTimeField(null=True,blank=True)
    last_attempt_at=models.DateTimeField(null=True,blank=True)
    sent_at=models.DateTimeField(null=True,blank=True)
    attempts=models.PositiveIntegerField(default=0)
    late=models.BooleanField(default=False)
    provider_message_id=models.CharField(max_length=255,blank=True,default="")
    last_error_code=models.CharField(max_length=120,blank=True,default="")
    updated_at=models.DateTimeField(auto_now=True)
    class Meta:
        indexes=[models.Index(fields=("status","due_at"),name="dcm_bill_reminder_due")]


class Declaration(models.Model):
    KINDS=[(x,x) for x in ("cancellation","withdrawal")]
    CHANNELS=[(x,x) for x in ("public","account","operator")]
    STATUSES=[(x,x) for x in ("received","awaiting_confirmation","needs_review","accepted","scheduled","effective","rejected")]
    ACK=[(x,x) for x in ("pending","sent","failed")]
    reference=models.CharField(max_length=32,unique=True,default=_reference)
    app=models.CharField(max_length=80,db_index=True)
    kind=models.CharField(max_length=16,choices=KINDS)
    channel=models.CharField(max_length=16,choices=CHANNELS)
    received_at=models.DateTimeField(default=timezone.now,editable=False)
    name=models.CharField(max_length=200,blank=True,default="")
    email=models.EmailField(max_length=254,blank=True,default="")
    contract_hint=models.CharField(max_length=200,blank=True,default="")
    cancellation_type=models.CharField(max_length=16,blank=True,default="")
    requested_end_date=models.DateField(null=True,blank=True)
    reason=models.CharField(max_length=2000,blank=True,default="")
    message=models.CharField(max_length=2000,blank=True,default="")
    user=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL,related_name="billing_declarations")
    contract=models.ForeignKey(Contract,null=True,blank=True,on_delete=models.SET_NULL,related_name="declarations")
    status=models.CharField(max_length=32,choices=STATUSES,default="received")
    effective_at=models.DateTimeField(null=True,blank=True)
    decision_note=models.TextField(blank=True,default="")
    actor_label=models.CharField(max_length=200,blank=True,default="")
    decision_refund_cents=models.PositiveBigIntegerField(null=True,blank=True)
    ack_email_status=models.CharField(max_length=12,choices=ACK,default="pending")
    ack_attempts=models.PositiveIntegerField(default=0)
    ack_sent_at=models.DateTimeField(null=True,blank=True)
    confirm_email_status=models.CharField(max_length=12,choices=ACK,default="pending")
    confirm_attempts=models.PositiveIntegerField(default=0)
    confirm_sent_at=models.DateTimeField(null=True,blank=True)
    confirm_token_hash=models.CharField(max_length=64,blank=True,default="")
    confirm_expires_at=models.DateTimeField(null=True,blank=True)
    confirmed_at=models.DateTimeField(null=True,blank=True)

    def save(self,*args,**kwargs):
        if self.pk:
            original=type(self).objects.filter(pk=self.pk).values_list("received_at",flat=True).first()
            if original is not None: self.received_at=original
        super().save(*args,**kwargs)


class Refund(models.Model):
    STATUSES=[(x,x) for x in ("pending","requested","succeeded","failed","requires_action","cancelled")]
    contract=models.ForeignKey(Contract,on_delete=models.CASCADE,related_name="refunds")
    payment=models.ForeignKey(ContractPayment,on_delete=models.CASCADE,related_name="refunds")
    declaration=models.ForeignKey(Declaration,null=True,blank=True,on_delete=models.SET_NULL,related_name="refunds")
    amount_cents=models.PositiveBigIntegerField()
    currency=models.CharField(max_length=8)
    status=models.CharField(max_length=20,choices=STATUSES,default="pending")
    stripe_refund_id=models.CharField(max_length=255,blank=True,default="")
    idempotency_key=models.CharField(max_length=180,unique=True)
    due_by=models.DateTimeField()
    attempts=models.PositiveIntegerField(default=0)
    last_error_code=models.CharField(max_length=120,blank=True,default="")
    created_at=models.DateTimeField(default=timezone.now)
    updated_at=models.DateTimeField(auto_now=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=("payment",),condition=Q(status__in=("pending","requested","requires_action")),name="dcm_bill_refund_open_payment")]


class ObjectBillingSubject(models.Model):
    """Stable lock target for all billing activity belonging to an app object."""
    app = models.CharField(max_length=80)
    object_key = models.CharField(max_length=255)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("app", "object_key"), name="dcm_bill_object_subject_unique"),
            models.CheckConstraint(condition=~Q(app="") & ~Q(object_key=""), name="dcm_bill_object_subject_nonempty"),
        ]


class ObjectSubscription(models.Model):
    subject = models.ForeignKey(ObjectBillingSubject, on_delete=models.PROTECT, related_name="subscriptions")
    payer = models.ForeignKey(User, on_delete=models.PROTECT, related_name="billing_object_subscriptions")
    plan_key = models.CharField(max_length=40)
    stripe_subscription_id = models.CharField(max_length=255, unique=True)
    stripe_customer_id = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=32)
    current_period_start = models.DateTimeField(null=True, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    cancel_at_period_end = models.BooleanField(default=False)
    ended_at = models.DateTimeField(null=True, blank=True)
    # Blocking includes subscriptions whose paid term or payment is still unresolved.
    blocks_purchase = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("subject",), condition=Q(blocks_purchase=True), name="dcm_bill_object_sub_block_unique")]


class ObjectCheckoutAttempt(models.Model):
    STATUSES = [(x, x) for x in ("open", "processing", "paid", "completed", "failed", "expired", "creation_failed")]
    subject = models.ForeignKey(ObjectBillingSubject, on_delete=models.PROTECT, related_name="attempts")
    payer = models.ForeignKey(User, on_delete=models.PROTECT, related_name="billing_object_attempts")
    reference = models.CharField(max_length=64, unique=True)
    plan_key = models.CharField(max_length=40)
    idempotency_key = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=STATUSES, default="open")
    stripe_price_id = models.CharField(max_length=255)
    stripe_customer_id = models.CharField(max_length=255, blank=True)
    isolated_customer_flow = models.BooleanField(default=False)
    stripe_session_id = models.CharField(max_length=255, blank=True)
    stripe_checkout_url = models.TextField(blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("subject",), condition=Q(status__in=("open", "processing", "paid")), name="dcm_bill_obj_attempt_block_unique"),
            models.UniqueConstraint(fields=("payer", "subject", "idempotency_key"), name="dcm_bill_obj_attempt_key_unique"),
            models.UniqueConstraint(fields=("stripe_session_id",), condition=~Q(stripe_session_id=""), name="dcm_bill_obj_attempt_session_unique"),
            models.UniqueConstraint(fields=("stripe_customer_id",), condition=~Q(stripe_customer_id=""), name="dcm_bill_obj_customer_unique"),
        ]


class ObjectAccessGrant(models.Model):
    subject = models.ForeignKey(ObjectBillingSubject, on_delete=models.PROTECT, related_name="grants")
    granted_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="billing_object_grants")
    reason = models.TextField()
    granted_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="billing_object_revocations")
    revocation_reason = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("subject",), condition=Q(revoked_at__isnull=True), name="dcm_bill_obj_grant_active_unique"),
            models.CheckConstraint(condition=~Q(reason=""), name="dcm_bill_obj_grant_reason_nonempty"),
            models.CheckConstraint(condition=(Q(revoked_at__isnull=True, revoked_by__isnull=True, revocation_reason="") | (Q(revoked_at__isnull=False, revoked_by__isnull=False) & ~Q(revocation_reason=""))), name="dcm_bill_obj_revoke_audit"),
        ]

class AnnualInstallment(models.Model):
    subscription = models.ForeignKey(Subscription, on_delete=models.PROTECT, related_name="installments")
    term_start = models.DateTimeField()
    index = models.PositiveSmallIntegerField()
    due_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    amount = models.PositiveBigIntegerField()
    status = models.CharField(max_length=8, choices=[(x, x) for x in ("granted", "missed", "ended")])
    grant = models.ForeignKey(TokenEntry, null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("subscription", "term_start", "index"), name="dcm_bill_installment_unique")]

class TeamSubscriptionClaim(models.Model):
    app = models.CharField(max_length=80)
    environment = models.CharField(max_length=80)
    team = models.UUIDField()
    pending_attempt = models.OneToOneField(CheckoutAttempt, null=True, blank=True, on_delete=models.PROTECT, related_name="team_subscription_claim")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("app", "environment", "team"), name="dcm_team_claim_identity_uq"),
            models.CheckConstraint(condition=~Q(app="") & ~Q(environment=""), name="dcm_team_claim_nonempty"),
        ]


class TeamPaidTerm(models.Model):
    claim = models.ForeignKey(TeamSubscriptionClaim, on_delete=models.PROTECT, related_name="paid_terms")
    checkout_attempt = models.ForeignKey(CheckoutAttempt, on_delete=models.PROTECT, related_name="team_paid_terms")
    package = models.ForeignKey(TeamPackage, on_delete=models.PROTECT, related_name="paid_terms")
    settlement_reference = models.CharField(max_length=255, unique=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    interval = models.CharField(max_length=5, choices=[("month", "month"), ("year", "year")])
    monthly_allowance = models.PositiveBigIntegerField()
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("claim", "starts_at"), name="dcm_team_term_start_uq"),
            models.CheckConstraint(condition=Q(ends_at__gt=models.F("starts_at")), name="dcm_team_term_dates_valid"),
            models.CheckConstraint(condition=Q(monthly_allowance__gt=0), name="dcm_team_term_allowance_pos"),
            models.CheckConstraint(condition=Q(interval__in=("month", "year")), name="dcm_team_term_interval_valid"),
            models.CheckConstraint(condition=~Q(settlement_reference=""), name="dcm_team_term_settlement_nonempty"),
        ]


class TeamTermInstallment(models.Model):
    term = models.ForeignKey(TeamPaidTerm, on_delete=models.PROTECT, related_name="installments")
    index = models.PositiveSmallIntegerField()
    due_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    amount = models.PositiveBigIntegerField()
    status = models.CharField(max_length=8, choices=[(x, x) for x in ("granted", "missed", "ended")])
    grant = models.ForeignKey(TokenEntry, null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("term", "index"), name="dcm_team_installment_uq"),
            models.CheckConstraint(condition=Q(index__lt=12) & Q(amount__gt=0) & Q(expires_at__gt=models.F("due_at")), name="dcm_team_installment_valid"),
        ]
