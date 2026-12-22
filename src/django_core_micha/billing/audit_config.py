from django_core_micha.billing.models import TokenAccount, TokenEntry, AICostRecord, CheckoutAttempt
from django_core_micha.auditlog import register
for model in (TokenAccount, TokenEntry, AICostRecord, CheckoutAttempt):
    register(model, redact_fields=tuple(f.name for f in model._meta.fields if f.name.startswith("stripe_") or f.name in ("email", "reference")))
