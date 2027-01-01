"""Public endpoints of one payment, for customers without an account. The reference is the only key."""
import re

from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import ShopPayment
from .payments import ShopPaymentError, cancel_payment, read_payment
from .throttles import ShopCancelThrottle, ShopReadThrottle

_REFERENCE = re.compile(r"[A-Za-z0-9_-]{1,128}")
_HEADERS = {"Cache-Control": "no-store"}


def _answer(reference, action):
    """An unknown reference gets the same answer as a malformed one."""
    try:
        row = action(reference) if _REFERENCE.fullmatch(reference) else None
    except ShopPaymentError as exc:
        return Response({"code": exc.code}, status=exc.status, headers=_HEADERS)
    if row is None:
        return Response({"code": "not_found"}, status=404, headers=_HEADERS)
    is_open = row.state == ShopPayment.OPEN
    return Response({
        "reference": row.reference,
        "status": row.state,
        "url": (row.url or None) if is_open else None,
        "expires_at": row.expires_at.isoformat() if is_open and row.expires_at else None,
    }, headers=_HEADERS)


class _PublicView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]


class ShopPaymentView(_PublicView):
    throttle_classes = [ShopReadThrottle]

    def get(self, request, reference):
        return _answer(reference, read_payment)


class ShopPaymentCancelView(_PublicView):
    throttle_classes = [ShopCancelThrottle]

    def post(self, request, reference):
        return _answer(reference, cancel_payment)
