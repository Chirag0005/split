from decimal import Decimal
from django import template

register = template.Library()


@register.filter
def money(value, symbol='₹'):
    """Format Decimal monetary value cleanly with comma grouping."""
    if value is None or value == '':
        value = Decimal('0.00')
    try:
        dec = Decimal(str(value))
    except Exception:
        return f'{symbol}0.00'
    sign = '-' if dec < 0 else ''
    abs_dec = abs(dec)
    return f'{sign}{symbol}{abs_dec:,.2f}'


@register.filter
def abs_money(value, symbol='₹'):
    if value is None or value == '':
        value = Decimal('0.00')
    try:
        dec = abs(Decimal(str(value)))
    except Exception:
        return f'{symbol}0.00'
    return f'{symbol}{dec:,.2f}'


@register.filter
def get_item(mapping, key):
    if isinstance(mapping, dict):
        return mapping.get(key)
    return None
