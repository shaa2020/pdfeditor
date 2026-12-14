"""Country codes and EU membership, for VAT treatments that depend on where the customer is."""

from __future__ import annotations

EU = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU", "IE", "IT", "LT", "LU",
      "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK"}

# ISO 3166-1 alpha-2 codes.
ISO_CODES = set("""AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS
BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI
FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR
IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM
MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT
PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM
TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS XK YE YT ZA ZM ZW""".split())

# Names people type into a free-text country field (English, Dutch and the country's own name).
_NAMES = {
    "AT": "austria oostenrijk österreich", "BE": "belgium belgië belgie belgique", "BG": "bulgaria bulgarije",
    "CY": "cyprus", "CZ": "czech republic czechia tsjechië tsjechie", "DE": "germany duitsland deutschland",
    "DK": "denmark denemarken danmark", "EE": "estonia estland", "ES": "spain spanje españa espana",
    "FI": "finland suomi", "FR": "france frankrijk", "GR": "greece griekenland", "HR": "croatia kroatië kroatie",
    "HU": "hungary hongarije", "IE": "ireland ierland", "IT": "italy italië italie italia", "LT": "lithuania litouwen",
    "LU": "luxembourg luxemburg", "LV": "latvia letland", "MT": "malta", "NL": "netherlands nederland holland "
    "the netherlands", "PL": "poland polen polska", "PT": "portugal", "RO": "romania roemenië roemenie",
    "SE": "sweden zweden sverige", "SI": "slovenia slovenië slovenie", "SK": "slovakia slowakije",
    "GB": "united kingdom uk great britain england verenigd koninkrijk engeland", "US": "united states usa "
    "verenigde staten america amerika", "CH": "switzerland zwitserland schweiz suisse", "NO": "norway noorwegen",
    "TR": "turkey turkije türkiye", "CN": "china", "JP": "japan", "IN": "india", "CA": "canada", "AU": "australia "
    "australië", "MA": "morocco marokko", "AE": "united arab emirates verenigde arabische emiraten uae",
    "SR": "suriname", "BD": "bangladesh", "IS": "iceland ijsland", "LI": "liechtenstein",
}
_LOOKUP: dict[str, str] = {}
for _code, _names in _NAMES.items():
    # Single words map directly; multi-word names are matched whole through _MULTI.
    for _word in _names.split(" "):
        _LOOKUP.setdefault(_word, _code)
_MULTI = {"united kingdom": "GB", "great britain": "GB", "verenigd koninkrijk": "GB", "united states": "US",
          "verenigde staten": "US", "the netherlands": "NL", "czech republic": "CZ", "united arab emirates": "AE",
          "verenigde arabische emiraten": "AE"}


def country_code(value: str | None) -> str | None:
    """ISO code for a code or a country name, or None when it can't be told."""
    text = (value or "").strip()
    if not text:
        return None
    up = text.upper()
    if up == "EL":
        return "GR"
    if len(up) == 2 and up in ISO_CODES:
        return up
    low = text.lower()
    if low in _MULTI:
        return _MULTI[low]
    return _LOOKUP.get(low)


def in_eu(code: str | None) -> bool:
    return bool(code) and code in EU
