"""Find-and-replace rule engine shared by single and bulk editing.

``propose_changes`` turns a set of rules into change specifications for one
document. Each proposed change is either auto-approved (unambiguous match) or
left ``pending`` with ``review_reasons`` explaining why a human must look at it.
Changes are never applied until approved.
"""

from __future__ import annotations

import re
from typing import Any

import pymupdf

from app.services.pdf_engine import Line, change_from_match, find_matches, is_numeric_text

FINANCIAL_CONTEXT = re.compile(r"(total|totaal|subtotal|subtotaal|vat|btw|tax|amount|bedrag|price|prijs|€|eur)",
                               re.IGNORECASE)


def rule_applies(rule: dict[str, Any], document_id: str, company_id: str | None) -> bool:
    if not rule.get("enabled", True) or not (rule.get("find") or "").strip():
        return False
    scope = rule.get("scope") or "all"
    if scope == "selected":
        return document_id in {str(d) for d in rule.get("document_ids") or []}
    if scope == "company":
        return company_id is not None and str(rule.get("company_id")) == str(company_id)
    return True


def propose_changes(
    doc: pymupdf.Document,
    lines: list[Line],
    rules: list[dict[str, Any]],
    *,
    review_threshold: int = 10,
) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    occupied: list[tuple[int, list[float], str]] = []  # (page, rect, rule_id)

    for rule in rules:
        find = rule["find"]
        replace = rule.get("replace", "")
        matches = find_matches(doc, find, case_sensitive=bool(rule.get("case_sensitive")),
                               whole_word=bool(rule.get("whole_word")), lines=lines)
        too_many = len(matches) > review_threshold
        for m in matches:
            reasons: list[str] = []
            if m.is_partial_word:
                reasons.append("The match is part of a larger word.")
            if m.mixed_styles:
                reasons.append("The match spans text with different fonts or sizes.")
            if m.source == "ocr":
                reasons.append("The text was recognised with OCR.")
            if too_many:
                reasons.append(f"The rule matches {len(matches)} times in this document (threshold "
                               f"{review_threshold}).")
            if is_numeric_text(find) or is_numeric_text(m.text):
                reasons.append("The match is a numeric or financial value.")
            elif FINANCIAL_CONTEXT.search(m.line_text) and re.search(r"\d", m.text):
                reasons.append("The match appears next to financial information.")
            if not rule.get("case_sensitive") and m.text != find and m.text.lower() == find.lower() \
                    and m.text.strip() != find.strip():
                reasons.append(f"Matched '{m.text}' which differs in capitalisation from '{find}'.")
            conflict = next(
                (o for o in occupied if o[0] == m.page and _overlap(o[1], m.rect)), None
            )
            change = change_from_match(m, replace, source="rule", rule_id=str(rule.get("id") or ""),
                                       rule_find=find)
            if conflict:
                reasons.append("Overlaps with a match from another rule; it was not applied automatically.")
                change["status"] = "rejected"
            change["review_reasons"] = reasons
            change["needs_review"] = bool(reasons)
            if change["status"] != "rejected":
                change["status"] = "pending" if reasons else "approved"
            occupied.append((m.page, m.rect, str(rule.get("id"))))
            changes.append(change)
    return changes


def _overlap(a: list[float], b: list[float]) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])
