from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

User = settings.AUTH_USER_MODEL
class TokenAccount(models.Model):
    user=models.ForeignKey(User,null=True,blank=True,on_delete=models.CASCADE,related_name="billing_token_accounts")
    team=models.ForeignKey("BillingTeam",null=True,blank=True,on_delete=models.CASCADE,related_name="billing_token_accounts")
    fractional_carry_pico=models.BigIntegerField(default=0)
    class Meta:
        constraints=[models.CheckConstraint(condition=(Q(user__isnull=False,team__isnull=True)|Q(user__isnull=True,team__isnull=False)),name="dcm_bill_account_one_owner"),models.UniqueConstraint(fields=("user",),condition=Q(user__isnull=False),name="dcm_bill_account_user_unique"),models.UniqueConstraint(fields=("team",),condition=Q(team__isnull=False),name="dcm_bill_account_pool_unique"),models.CheckConstraint(condition=Q(fractional_carry_pico__gte=0, fractional_carry_pico__lt=10**10),name="dcm_bill_carry_range")]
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

class AIReservation(models.Model):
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

class CheckoutAttempt(models.Model):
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
    currency=models.CharField(max_length=3,null=True,blank=True)
    amount_minor=models.PositiveBigIntegerField(null=True,blank=True)
    resume_requested_at=models.DateTimeField(null=True,blank=True)  # set before a resume reaches the service; never cleared
    renewal_failed_at=models.DateTimeField(null=True,blank=True)  # when the central service reports the renewal as not collected; information only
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
    own_name=models.CharField(max_length=80,null=True,blank=True)  # chosen by the payer; else the product name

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


class TeamAccessEnd(models.Model):
    """When a person's team access last ended in an app; the membership itself does not survive."""
    app=models.CharField(max_length=80)
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="billing_team_access_ends")
    ended_at=models.DateTimeField()

    class Meta:
        constraints=[models.UniqueConstraint(fields=("app","user"),name="dcm_bill_team_end_once")]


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
