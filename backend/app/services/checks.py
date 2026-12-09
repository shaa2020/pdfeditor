"""Stronger invoice checks: EU VAT formats, IBAN lengths, KvK numbers, VIES lookups
and consistency with the company details on file.

Everything here only reports; nothing changes a document.
"""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

# EU VAT number formats (without spaces/dots), per the VIES documentation.
VAT_FORMATS: dict[str, str] = {
    "AT": r"U\d{8}",
    "BE": r"[01]\d{9}",
    "BG": r"\d{9,10}",
    "CY": r"\d{8}[A-Z]",
    "CZ": r"\d{8,10}",
    "DE": r"\d{9}",
    "DK": r"\d{8}",
    "EE": r"\d{9}",
    "EL": r"\d{9}",
    "ES": r"[A-Z0-9]\d{7}[A-Z0-9]",
    "FI": r"\d{8}",
    "FR": r"[A-HJ-NP-Z0-9]{2}\d{9}",
    "HR": r"\d{11}",
    "HU": r"\d{8}",
    "IE": r"\d{7}[A-W][A-I]?|\d[A-Z+*]\d{5}[A-W]",
    "IT": r"\d{11}",
    "LT": r"\d{9}|\d{12}",
    "LU": r"\d{8}",
    "LV": r"\d{11}",
    "MT": r"\d{8}",
    "NL": r"\d{9}B\d{2}",
    "PL": r"\d{10}",
    "PT": r"\d{9}",
    "RO": r"\d{2,10}",
    "SE": r"\d{12}",
    "SI": r"\d{8}",
    "SK": r"\d{10}",
    "XI": r"\d{9}|\d{12}|GD\d{3}|HA\d{3}",
}
VAT_EXAMPLES = {"NL": "NL123456789B01", "BE": "BE0123456789", "DE": "DE123456789", "FR": "FR12345678901"}

# IBAN lengths per country (SWIFT IBAN registry).
IBAN_LENGTHS: dict[str, int] = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22, "BH": 22, "BR": 29, "CH": 21,
    "CR": 22, "CY": 28, "CZ": 24, "DE": 22, "DK": 18, "DO": 28, "EE": 20, "EG": 29, "ES": 24, "FI": 18, "FO": 18,
    "FR": 27, "GB": 22, "GE": 22, "GI": 23, "GL": 18, "GR": 27, "GT": 28, "HR": 21, "HU": 28, "IE": 22, "IL": 23,
    "IS": 26, "IT": 27, "JO": 30, "KW": 30, "KZ": 20, "LB": 28, "LI": 21, "LT": 20, "LU": 20, "LV": 21, "MC": 27,
    "MD": 24, "ME": 22, "MK": 19, "MR": 27, "MT": 31, "MU": 30, "NL": 18, "NO": 15, "PK": 24, "PL": 28, "PS": 29,
    "PT": 25, "QA": 29, "RO": 24, "RS": 22, "SA": 24, "SE": 24, "SI": 19, "SK": 24, "SM": 27, "TN": 24, "TR": 26,
    "UA": 29, "VG": 24, "XK": 20,
}


def compact(value: str | None) -> str:
    return re.sub(r"[\s.\-]", "", (value or "").upper())


def split_vat(value: str | None) -> tuple[str, str] | None:
    v = compact(value)
    if len(v) < 4 or not v[:2].isalpha():
        return None
    cc = "EL" if v[:2] == "GR" else v[:2]
    return cc, v[2:]


def vat_format_problem(value: str) -> str | None:
    """None when the number looks right for its country, else a short explanation."""
    parts = split_vat(value)
    if not parts:
        return "it does not start with a two-letter country code"
    cc, number = parts
    pattern = VAT_FORMATS.get(cc)
    if pattern is None:
        return None if cc in ("GB", "CH", "NO") else f"'{cc}' is not an EU country code"
    if not re.fullmatch(pattern, number):
        example = VAT_EXAMPLES.get(cc)
        return f"it does not match the {cc} format" + (f" (for example {example})" if example else "")
    return None


def iban_length_problem(value: str) -> str | None:
    v = compact(value)
    expected = IBAN_LENGTHS.get(v[:2])
    if expected and len(v) != expected:
        return f"{v[:2]} IBANs have {expected} characters, this one has {len(v)}"
    return None


def kvk_problem(value: str) -> str | None:
    v = re.sub(r"\D", "", value or "")
    if len(v) != 8:
        return f"KvK numbers have 8 digits, this one has {len(v)}"
    if v == "00000000":
        return "this is not a real KvK number"
    return None


# ---------------------------------------------------------------- VIES

VIES_URL = "https://ec.europa.eu/taxation_customs/vies/rest-api/ms/{cc}/vat/{number}"
_vies_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_VIES_TTL = 6 * 3600
_VIES_ERROR_TTL = 60


def _clean(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    v = " ".join(value.split())
    return None if v in ("", "---") else v


def vies_lookup(vat: str, *, client: httpx.Client | None = None, timeout: float = 6.0) -> dict[str, Any]:
    """Ask the EU VIES service whether a VAT number is registered.

    Returns {"vat", "status": valid|invalid|unavailable, "name", "address", "message"}.
    Results are cached per number; outages are cached briefly.
    """
    parts = split_vat(vat)
    if not parts:
        return {"vat": vat, "status": "invalid", "name": None, "address": None,
                "message": "Not an EU VAT number."}
    cc, number = parts
    key = cc + number
    hit = _vies_cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    result: dict[str, Any] = {"vat": key, "status": "unavailable", "name": None, "address": None, "message": None}
    ttl = _VIES_ERROR_TTL
    try:
        own = client is None
        c = client or httpx.Client(timeout=timeout)
        try:
            res = c.get(VIES_URL.format(cc=cc, number=number), headers={"Accept": "application/json"})
        finally:
            if own:
                c.close()
        data = res.json() if res.status_code == 200 else {}
        error = data.get("userError") if isinstance(data, dict) else None
        if res.status_code == 200 and isinstance(data.get("isValid"), bool) and error in (None, "VALID", "INVALID"):
            ttl = _VIES_TTL
            result.update(status="valid" if data["isValid"] else "invalid", name=_clean(data.get("name")),
                          address=_clean(data.get("address")))
            if not data["isValid"]:
                result["message"] = "VIES says this VAT number is not registered."
        else:
            result["message"] = ("The VIES service of the {} tax office is not answering right now."
                                 .format(cc) if error else "The VIES service could not be reached.")
    except (httpx.HTTPError, ValueError):
        result["message"] = "The VIES service could not be reached."
    _vies_cache[key] = (time.monotonic() + ttl, result)
    return result


def _name_tokens(name: str | None) -> set[str]:
    stop = {"bv", "b.v.", "nv", "n.v.", "vof", "v.o.f.", "the", "de", "het", "en", "and", "gmbh", "ltd", "sarl",
            "holding", "group", "groep"}
    return {t for t in re.findall(r"[a-z0-9]+", (name or "").lower()) if t not in stop and len(t) > 1}


def names_match(a: str | None, b: str | None) -> bool:
    ta, tb = _name_tokens(a), _name_tokens(b)
    return bool(ta and tb and (ta & tb))


# ---------------------------------------------------------------- company on file


def company_issues(values: dict[str, list[str]], company: Any) -> list[dict[str, Any]]:
    """Compare the IBAN, VAT and KvK numbers on the invoice with those on file for its company."""
    if company is None:
        return []
    issues = []
    for ftype, attr, label, norm in (
        ("iban", "iban", "IBAN", compact),
        ("vat_number", "vat_number", "VAT number", compact),
        ("kvk_number", "kvk_number", "KvK number", lambda v: re.sub(r"\D", "", v or "")),
    ):
        on_file = getattr(company, attr, None)
        found = values.get(ftype) or []
        if not on_file or not found:
            continue
        if norm(on_file) not in {norm(v) for v in found}:
            shown = ", ".join(dict.fromkeys(found))
            issues.append({
                "code": f"{ftype}_differs_from_company", "severity": "warning", "field": ftype,
                "message": f"The {label} on this invoice ({shown}) is not the one on file for {company.name} "
                           f"({on_file}).",
            })
    return issues
