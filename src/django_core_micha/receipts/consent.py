"""Standing consent per provider and idempotent import for receipt recognition."""
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from .models import ReceiptConsent

PROVIDER_DRIVERS={"openai":"openai_api","anthropic":"anthropic_api"}

def disclosed_providers():
    """Providers the app discloses now (sorted), or None when the configuration is invalid."""
    default=getattr(settings,"DCM_RECEIPTS_PROVIDER","openai")
    providers=getattr(settings,"DCM_RECEIPTS_DISCLOSED_PROVIDERS",[default])
    if not isinstance(providers,(list,tuple)) or not providers or any(not isinstance(name,str) or name not in PROVIDER_DRIVERS for name in providers):return None
    return sorted(set(providers))

def _stored(c):
    return {name for name in c.providers if isinstance(name,str)} if c is not None and isinstance(c.providers,list) else set()

def _active(c):
    return bool(c and c.granted_at and (not c.revoked_at or c.revoked_at<c.granted_at))

def _counts(c):
    """Active and covering every provider the app discloses now."""
    disclosed=disclosed_providers()
    return disclosed is not None and _active(c) and set(disclosed)<=_stored(c)

def has_consent(user):
    if not getattr(user,"is_authenticated",False):return False
    return _counts(ReceiptConsent.objects.filter(user=user).first())

def grant(user,source="user"):
    with transaction.atomic():
        c=ReceiptConsent.objects.select_for_update().filter(user=user).first()
        providers=disclosed_providers()
        if providers is None:return c or ReceiptConsent(user=user)  # an invalid list stores nothing
        now=timezone.now()
        if c is None:c=ReceiptConsent(user=user,granted_at=now,source=source,providers=providers)
        else:c.granted_at=now;c.revoked_at=None;c.source=source;c.providers=providers
        c.save();return c

def revoke(user):
    with transaction.atomic():
        c=ReceiptConsent.objects.select_for_update().filter(user=user).first()
        if c is None:c=ReceiptConsent(user=user)
        c.revoked_at=timezone.now();c.save();return c

def state(user):
    c=ReceiptConsent.objects.filter(user=user).first()
    return {"granted":_counts(c),"granted_at":c.granted_at.isoformat() if c and c.granted_at else None,"revoked_at":c.revoked_at.isoformat() if c and c.revoked_at else None}

def import_consents(pairs,*,source="import",providers=()):
    """Import consents given for `providers`; without providers an imported consent covers none."""
    if not isinstance(providers,(list,tuple,set)) or any(not isinstance(name,str) or name not in PROVIDER_DRIVERS for name in providers):raise ValueError("providers must be known provider names")
    given=sorted(set(providers))
    counts={"created":0,"skipped":0}
    for user,at in pairs:
        with transaction.atomic():
            c=ReceiptConsent.objects.select_for_update().filter(user=user).first()
            if c is None:ReceiptConsent.objects.create(user=user,granted_at=at,source=source,providers=given);counts["created"]+=1
            elif c.revoked_at and c.revoked_at>=at:counts["skipped"]+=1
            elif c.granted_at and c.granted_at>=at:counts["skipped"]+=1
            else:
                kept=_stored(c) if _active(c) else set()  # a grant is never lowered, a revoked one starts over
                c.granted_at=at;c.source=source;c.providers=sorted(kept|set(given));c.save(update_fields=["granted_at","source","providers","updated_at"]);counts["skipped"]+=1
    return counts
