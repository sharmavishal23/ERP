from decimal import ROUND_HALF_UP, Decimal

from django import template
from django.conf import settings

from broker.services import is_finance, is_manager

register = template.Library()
register.filter("is_finance", is_finance)
register.filter("is_manager", is_manager)


@register.filter
def inr(value):
    """Indian digit grouping: 1234567.5 -> ₹12,34,567.50 (paise hidden when zero)."""
    if value is None or value == "":
        return "–"
    value = Decimal(value).quantize(Decimal("0.01"), ROUND_HALF_UP)
    whole, paise = f"{abs(value):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    text = ",".join([*groups, tail]) + ("" if paise == "00" else f".{paise}")
    return f"{'−' if value < 0 else ''}₹{text}"


@register.filter
def tone(value):
    value = str(value).lower()
    if value in {"active", "matched", "won", "settled", "paid", "approved", "confirmed"}:
        return "good"
    if value in {"expired", "cancelled", "lost", "rejected", "unknown", "excess"}:
        return "bad"
    if value in {"short", "clawback", "pending", "quoted", "survey", "upcoming", "sent", "draft"}:
        return "warn"
    return ""


def demo(request):
    """Context processor: tells every page whether this is the public demo."""
    return {"is_demo": settings.DEMO}
