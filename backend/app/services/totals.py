"""Suggest updated line amounts, subtotal, VAT and total after financial edits.

When a quantity, unit price, line amount, subtotal or VAT rate is edited, the
figures that depend on it are recalculated and proposed as ordinary field
changes, written in the same number format as the original (currency sign,
decimal comma or point, thousands separator). Nothing is changed without the
user's approval, and a figure the user edited by hand is never overwritten.

Each step only runs when the original document was consistent for it (for
example the original subtotal really was the sum of the line amounts), so an
invoice with an unusual layout never gets nonsense suggestions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.services.validation import decimal_separator, parse_amount, parse_percentage

TOLERANCE = Decimal("0.02")
CENT = Decimal("0.01")


@dataclass
class Proposal:
    field_id: str
    field_type: str
    label: str
    old: str
    new: str
    reason: str  # with the numbers: "125,0 kg × € 2,65"
    formula: str = ""  # in words: "Quantity × unit price"

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def format_like(original: str, value: Decimal, hint: str | None = None) -> str:
    """Write `value` the way `original` was written: '€ 1.234,56', '1,234.56 EUR', '300', ..."""
    m = re.search(r"\d[\d.,\s ]*\d|\d", original)
    if not m:
        return f"{value:.2f}"
    num = m.group(0)
    prefix, suffix = original[: m.start()], original[m.end():]
    sign_inside = bool(re.search(r"\S\s*[-−]\s*$", prefix))  # "€-636,38": the minus goes after the €
    prefix = prefix.replace("-", "").replace("−", "")
    compact = re.sub(r"[\s ]", "", num)
    dec = decimal_separator(compact, hint)
    thousands = None
    if dec:
        other = "." if dec == "," else ","
        thousands = other if other in compact else None
    elif "," in compact or "." in compact:
        thousands = "," if "," in compact else "."
    if re.search(r"\d[\s ]\d{3}", num):
        thousands = re.search(r"[\s ]", num).group(0)
    decimals = len(compact.rsplit(dec, 1)[1]) if dec else 0
    if not decimals and value != value.to_integral_value():
        decimals = 2
        dec = dec or ("," if thousands == "." else ".")
    q = value.quantize(Decimal(1).scaleb(-decimals) if decimals else Decimal(1), rounding=ROUND_HALF_UP)
    sign = "-" if q < 0 else ""
    int_part, _, frac = f"{abs(q):.{decimals}f}".partition(".")
    if thousands:
        groups = []
        while len(int_part) > 3:
            groups.insert(0, int_part[-3:])
            int_part = int_part[:-3]
        int_part = thousands.join([int_part] + groups)
    body = int_part + ((dec or ".") + frac if decimals else "")
    if not prefix.strip() or sign_inside:
        return f"{prefix}{sign}{body}{suffix}"
    return f"{sign}{prefix}{body}{suffix}"


def money_hint(fields: list[dict[str, Any]]) -> str | None:
    """The decimal separator the document uses for money ('1.234,56' -> ','), to read '12,500' right."""
    votes = {",": 0, ".": 0}
    for f in fields:
        if f["field_type"] in ("subtotal", "total", "vat_amount", "line_item_amount", "line_item_unit_price"):
            m = re.search(r"\d([.,])\d{2}(?!\d)", f.get("value") or "")
            if m:
                votes[m.group(1)] += 1
    if votes[","] == votes["."]:
        return None
    return "," if votes[","] > votes["."] else "."


def _best(fields: list[dict[str, Any]], ftype: str) -> dict[str, Any] | None:
    cands = [f for f in fields if f["field_type"] == ftype and not f.get("group")]
    if not cands:
        return None
    if ftype == "total":
        return max(cands, key=lambda f: (f["confidence"], f["rect"][1]))
    return max(cands, key=lambda f: f["confidence"])


def propose_totals(fields: list[dict[str, Any]], changes: list[dict[str, Any]],
                   manual: dict[str, str] | None = None, notes: list[str] | None = None) -> list[Proposal]:
    """fields: {id, field_type, label, value, group, confidence, rect}; changes: the item's change list.

    manual: {field id: value} the user typed; by default taken from changes with a field id.
    notes: when given, gets a plain explanation for every figure that should follow from the
    edits but is not recalculated (for example because the original did not add up).
    """
    notes = notes if notes is not None else []
    by_id = {str(f["id"]): f for f in fields}
    hint = money_hint(fields)
    if manual is None:
        manual = {}
        for c in changes:
            if c.get("status") == "rejected" or not c.get("field_id") or c.get("auto") == "totals":
                continue
            manual[str(c["field_id"])] = c.get("new_text", "")
    manual = {k: v for k, v in manual.items() if k in by_id}
    effective = {fid: manual.get(fid, f["value"]) for fid, f in by_id.items()}
    edited = {fid for fid in manual if manual[fid] != by_id[fid]["value"]}
    proposals: dict[str, Proposal] = {}

    def parse(text: str | None) -> Decimal | None:
        return parse_amount(text, hint)

    def amount(fid: str, original: bool = False) -> Decimal | None:
        return parse(by_id[fid]["value"] if original else effective[fid])

    def shown(fid: str) -> str:
        return " ".join(effective[fid].split())

    def propose(f: dict[str, Any], value: Decimal, reason: str, formula: str) -> None:
        fid = str(f["id"])
        if fid in edited:  # the user typed this figure: leave it alone
            return
        current = parse(effective[fid])
        if current is not None and abs(current - value) < Decimal("0.005"):
            return
        new = format_like(by_id[fid]["value"], value, hint)
        proposals[fid] = Proposal(fid, f["field_type"], f["label"], by_id[fid]["value"], new, reason, formula)
        effective[fid] = new
        edited.add(fid)  # downstream figures treat it as changed

    # 1. line amounts = quantity x unit price
    groups: dict[str, dict[str, dict[str, Any]]] = {}
    for f in fields:
        if f.get("group"):
            groups.setdefault(f["group"], {})[f["field_type"]] = f
    line_amounts = []
    for name, g in groups.items():
        q, p, a = g.get("line_item_quantity"), g.get("line_item_unit_price"), g.get("line_item_amount")
        if a:
            line_amounts.append(a)
        touched = any(x and str(x["id"]) in edited for x in (q, p))
        row = f"Line {name.split('_')[-1]}"
        if not (q and p and a):
            if touched:
                missing = [n for n, x in (("quantity", q), ("price", p), ("amount", a)) if not x]
                notes.append(f"{row}: no {' or '.join(missing)} column was recognised, so its amount can't be "
                             "recalculated. Use “Set the columns” in the Fields tab.")
            continue
        qi, pi, ai = (parse(by_id[str(x["id"])]["value"]) for x in (q, p, a))
        if None in (qi, pi, ai) or abs(qi * pi - ai) > TOLERANCE:  # original row isn't qty x price
            if touched:
                notes.append(f"{row}: on the original, {by_id[str(q['id'])]['value']} × {by_id[str(p['id'])]['value']}"
                             f" is not {by_id[str(a['id'])]['value']}, so the line amount isn't recalculated.")
            continue
        if touched:
            qv, pv = amount(str(q["id"])), amount(str(p["id"]))
            if qv is not None and pv is not None:
                propose(a, (qv * pv).quantize(CENT, rounding=ROUND_HALF_UP),
                        f"{shown(str(q['id']))} × {shown(str(p['id']))}", "Quantity × unit price")

    # lines added under the table count in the totals (their figures are new: nothing to compare)
    added = [c for c in changes if c.get("kind") == "add_line" and c.get("status") != "rejected"]
    added_amounts = [parse((c.get("line_values") or {}).get("amount")) for c in added]
    added_amounts = [a for a in added_amounts if a is not None]
    added_qty = [parse((c.get("line_values") or {}).get("quantity")) for c in added]
    added_qty = [q for q in added_qty if q is not None]

    # 1b. total weight / quantity under the table = sum of the line quantities
    qty_total = _best(fields, "quantity_total")
    quantities = [g["line_item_quantity"] for g in groups.values() if g.get("line_item_quantity")]
    if qty_total and quantities and (any(str(q["id"]) in edited for q in quantities) or added_qty):
        q_orig = [amount(str(q["id"]), True) for q in quantities]
        t_orig = amount(str(qty_total["id"]), True)
        q_now = [amount(str(q["id"])) for q in quantities]
        if None not in q_orig + q_now and t_orig is not None and abs(sum(q_orig) - t_orig) <= TOLERANCE:
            propose(qty_total, sum(q_now) + sum(added_qty), f"Sum of {len(q_now) + len(added_qty)} line quantities",
                    "Sum of the line quantities")
        elif None not in q_orig and t_orig is not None:
            notes.append(f"On the original, the total quantity {by_id[str(qty_total['id'])]['value']} is not the sum "
                         f"of the line quantities ({format_like(by_id[str(qty_total['id'])]['value'], sum(q_orig), hint)}),"
                         " so it isn't recalculated.")

    subtotal_f, vat_f, total_f = _best(fields, "subtotal"), _best(fields, "vat_amount"), _best(fields, "total")
    pct_f = _best(fields, "vat_percentage")

    # 2. subtotal = sum of line amounts
    amounts_edited = bool(line_amounts) and any(str(a["id"]) in edited for a in line_amounts)
    if added_amounts and not amounts_edited:
        # only new lines: the subtotal grows by their amounts, whatever the lines above add up to
        target = subtotal_f or (total_f if not vat_f else None)
        if target:
            before = amount(str(target["id"]), original=True)
            if before is not None:
                word = "subtotal" if target is subtotal_f else "total"
                propose(target, before + sum(added_amounts),
                        f"{by_id[str(target['id'])]['value']} + {len(added_amounts)} new line(s)",
                        f"Previous {word} + new lines")
        else:
            notes.append("No subtotal was recognised, so the totals can't be updated for the new line.")
    lines_edited = amounts_edited
    if lines_edited and not subtotal_f:
        notes.append("No subtotal was recognised, so the totals can't be recalculated from the lines.")
    if subtotal_f and lines_edited:
        originals = [amount(str(a["id"]), original=True) for a in line_amounts]
        sub_orig = amount(str(subtotal_f["id"]), original=True)
        if None not in originals and sub_orig is not None and abs(sum(originals) - sub_orig) <= TOLERANCE:
            values = [amount(str(a["id"])) for a in line_amounts]
            if None not in values:
                n = len(values) + len(added_amounts)
                propose(subtotal_f, sum(values) + sum(added_amounts), f"Sum of {n} line amounts",
                        "Sum of the line amounts")
        elif None not in originals:
            notes.append(f"On the original, the subtotal {by_id[str(subtotal_f['id'])]['value']} is not the sum of "
                         f"the {len(originals)} line amounts ({format_like(by_id[str(subtotal_f['id'])]['value'], sum(originals), hint)})"
                         " — there may be a discount, extra charge or a line that wasn't recognised — so the subtotal"
                         " isn't recalculated.")

    # 2b. "BTW 9% over €881,30": the amount the VAT is charged on follows the subtotal
    # (and so does the subtotal printed a second time: "Totaal ex." and "Totaalbedrag excl. BTW")
    followers = [f for f in fields if f["field_type"] == "vat_base" or
                 (subtotal_f and f["field_type"] == "subtotal" and str(f["id"]) != str(subtotal_f["id"]))]
    if subtotal_f and str(subtotal_f["id"]) in edited:
        s_o, s_now = amount(str(subtotal_f["id"]), True), amount(str(subtotal_f["id"]))
        for base_line in followers:
            b_o = amount(str(base_line["id"]), True)
            if None not in (b_o, s_o, s_now) and abs(b_o - s_o) <= TOLERANCE:
                propose(base_line, s_now, f"Equal to the subtotal {shown(str(subtotal_f['id']))}",
                        "Equal to the subtotal")

    # 3. VAT amount = subtotal x VAT rate
    base_f = subtotal_f
    if vat_f and base_f:
        sub_o, vat_o = amount(str(base_f["id"]), True), amount(str(vat_f["id"]), True)
        pct_o = parse_percentage(by_id[str(pct_f["id"])]["value"]) if pct_f else None
        if pct_o is None and sub_o:
            pct_o = (vat_o / sub_o * 100).quantize(Decimal("0.1")) if vat_o is not None else None
        pct_now = parse_percentage(effective[str(pct_f["id"])]) if pct_f else pct_o
        # VAT worked out per line and then added up can be a few cents off the VAT on the subtotal
        vat_tolerance = TOLERANCE + Decimal("0.005") * max(len(line_amounts), 1)
        consistent = None not in (sub_o, vat_o, pct_o) and abs(sub_o * pct_o / 100 - vat_o) <= vat_tolerance
        vat_trigger = str(base_f["id"]) in edited or (pct_f and str(pct_f["id"]) in edited)
        if vat_trigger and not consistent and None not in (sub_o, vat_o):
            notes.append(f"On the original, the VAT {by_id[str(vat_f['id'])]['value']} is not "
                         f"{_pct(pct_o, hint) if pct_o is not None else 'the VAT rate'} of the subtotal"
                         " (several VAT rates?), so the VAT isn't recalculated.")
        if consistent and pct_now is not None and vat_trigger:
            sub_now = amount(str(base_f["id"]))
            if sub_now is not None:
                propose(vat_f, (sub_now * pct_now / 100).quantize(CENT, rounding=ROUND_HALF_UP),
                        f"{_pct(pct_now, hint)} of {shown(str(base_f['id']))}", f"Subtotal × {_pct(pct_now, hint)} VAT")

    # 4. total = subtotal + VAT
    if total_f and subtotal_f:
        sub_o, tot_o = amount(str(subtotal_f["id"]), True), amount(str(total_f["id"]), True)
        vat_o = amount(str(vat_f["id"]), True) if vat_f else Decimal(0)
        changed = str(subtotal_f["id"]) in edited or (vat_f and str(vat_f["id"]) in edited)
        if changed and None not in (sub_o, tot_o, vat_o) and abs(sub_o + vat_o - tot_o) > TOLERANCE:
            notes.append(f"On the original, the total {by_id[str(total_f['id'])]['value']} is not subtotal + VAT, "
                         "so the total isn't recalculated.")
        if changed and None not in (sub_o, tot_o, vat_o) and abs(sub_o + vat_o - tot_o) <= TOLERANCE:
            sub_now = amount(str(subtotal_f["id"]))
            vat_now = amount(str(vat_f["id"])) if vat_f else Decimal(0)
            if sub_now is not None and vat_now is not None:
                if vat_f:
                    propose(total_f, sub_now + vat_now, f"{shown(str(subtotal_f['id']))} + {shown(str(vat_f['id']))}",
                            "Subtotal + VAT")
                else:
                    propose(total_f, sub_now, f"Equal to the subtotal {shown(str(subtotal_f['id']))}",
                            "Equal to the subtotal")
    if (subtotal_f and str(subtotal_f["id"]) in edited or vat_f and str(vat_f["id"]) in edited) and not total_f:
        notes.append("No total was recognised, so it can't be recalculated.")
    return list(proposals.values())


def _pct(p: Decimal, hint: str | None = None) -> str:
    text = format(p.normalize(), "f")
    return (text.replace(".", ",") if hint == "," else text) + "%"
