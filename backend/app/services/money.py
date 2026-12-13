"""Currency display and rounding precision for invoice amounts."""

from decimal import Decimal, ROUND_HALF_UP

_ZERO_DECIMAL = {"BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "UYI", "VND", "VUV", "XAF", "XOF", "XPF"}
_THREE_DECIMAL = {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}


def currency_decimal_places(currency: str) -> int:
    code = currency.upper()
    if code in _ZERO_DECIMAL:
        return 0
    if code in _THREE_DECIMAL:
        return 3
    return 2


def round_currency(value: Decimal, currency: str) -> Decimal:
    quantum = Decimal(1).scaleb(-currency_decimal_places(currency))
    return value.quantize(quantum, rounding=ROUND_HALF_UP)
