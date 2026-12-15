"""Filling in forms: real PDF form fields, blanks on flat forms, ticks, letter boxes and "my details"."""
import pymupdf

from app.services import forms, pdf_engine
from tests.test_api import upload


def _widget(page, kind, name, rect, **kw):
    w = pymupdf.Widget()
    w.field_type = kind
    w.field_name = name
    w.rect = pymupdf.Rect(rect)
    for k, v in kw.items():
        setattr(w, k, v)
    page.add_widget(w)


def make_fillable() -> bytes:
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((50, 80), "Naam:", fontsize=11)
    _widget(p, pymupdf.PDF_WIDGET_TYPE_TEXT, "naam", (100, 68, 300, 84))
    p.insert_text((50, 110), "Geboortedatum:", fontsize=11)
    _widget(p, pymupdf.PDF_WIDGET_TYPE_TEXT, "dob", (140, 98, 300, 114))
    p.insert_text((50, 140), "Datum:", fontsize=11)
    _widget(p, pymupdf.PDF_WIDGET_TYPE_TEXT, "datum", (140, 128, 300, 144))
    _widget(p, pymupdf.PDF_WIDGET_TYPE_CHECKBOX, "akkoord", (50, 160, 62, 172))
    p.insert_text((66, 170), "Ik ga akkoord", fontsize=11)
    p.insert_text((50, 202), "Land:", fontsize=11)
    _widget(p, pymupdf.PDF_WIDGET_TYPE_COMBOBOX, "land", (100, 190, 250, 206),
            choice_values=["Nederland", "Belgie", "Duitsland"])
    _widget(p, pymupdf.PDF_WIDGET_TYPE_TEXT, "code", (100, 230, 200, 246), text_maxlen=4)
    return doc.tobytes()


def make_flat() -> bytes:
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((50, 80), "Naam: ____________________", fontsize=11)
    p.insert_text((50, 120), "Adres", fontsize=11)
    p.draw_line((110, 122), (350, 122))
    p.insert_text((50, 160), "Postcode", fontsize=11)
    for i in range(6):
        p.draw_rect(pymupdf.Rect(110 + i * 14, 148, 122 + i * 14, 162))
    p.draw_rect(pymupdf.Rect(50, 190, 61, 201))
    p.insert_text((66, 200), "Ja", fontsize=11)
    p.draw_rect(pymupdf.Rect(100, 190, 111, 201))
    p.insert_text((116, 200), "Nee", fontsize=11)
    p.insert_text((50, 240), "Opmerkingen", fontsize=11)
    p.draw_rect(pymupdf.Rect(50, 245, 400, 320))
    p.draw_line((50, 400), (200, 400))
    p.insert_text((50, 412), "Handtekening", fontsize=9)
    p.draw_line((30, 500), (580, 500))  # a separator, not a blank
    return doc.tobytes()


def _lines(data):
    pdf = pdf_engine.open_pdf(data)
    return pdf_engine.extract_lines(pdf, None)


def _item(client, name, data):
    doc = upload(client, [(name, data)], category="other")[0]["document"]
    job = client.post("/api/jobs", json={"kind": "single", "document_ids": [doc["id"]]}).json()
    return doc, f"/api/jobs/{job['id']}/items/{job['items'][0]['id']}"


# ------------------------------------------------------------------ engine


def test_lists_fillable_fields_with_labels():
    data = make_fillable()
    info = forms.list_fields(data, _lines(data))
    by_name = {f["name"]: f for f in info["fields"]}
    assert by_name["naam"]["label"] == "Naam" and by_name["naam"]["type"] == "text"
    assert by_name["dob"]["label"] == "Geboortedatum"
    assert by_name["akkoord"]["type"] == "checkbox" and by_name["akkoord"]["label"] == "Ik ga akkoord"
    assert by_name["akkoord"]["value"] == "Off"
    assert by_name["land"]["options"] == ["Nederland", "Belgie", "Duitsland"]
    assert by_name["code"]["maxlen"] == 4
    assert not info["xfa"] and not info["signed"]


def test_fills_and_flattens_form_fields():
    data = make_fillable()
    fills = [
        {"id": "a", "kind": "form_fill", "field_name": "naam", "new_text": "Jan Jansen", "page": 0, "rect": [0, 0, 1, 1]},
        {"id": "b", "kind": "form_fill", "field_name": "akkoord", "new_text": "Yes", "page": 0, "rect": [0, 0, 1, 1]},
        {"id": "c", "kind": "form_fill", "field_name": "land", "new_text": "Belgie", "page": 0, "rect": [0, 0, 1, 1]},
        {"id": "d", "kind": "form_fill", "field_name": "code", "new_text": "123456", "page": 0, "rect": [0, 0, 1, 1]},
        {"id": "e", "kind": "form_fill", "field_name": "nope", "new_text": "x", "page": 0, "rect": [0, 0, 1, 1]},
    ]
    out, results = pdf_engine.apply_changes(data, fills)
    res = {r.id: r for r in results}
    assert all(res[k].applied for k in "abcd")
    assert res["d"].warnings and not res["e"].applied and res["e"].error
    values = {f["name"]: f["value"] for f in forms.list_fields(out)["fields"]}
    assert values["naam"] == "Jan Jansen" and values["akkoord"] == "Yes" and values["land"] == "Belgie"
    assert values["code"] == "1234"

    flat, results = pdf_engine.apply_changes(data, fills[:3] + [{"id": "f", "kind": "form_flatten", "page": 0,
                                                                "rect": [0, 0, 0, 0]}])
    page = pdf_engine.open_pdf(flat)[0]
    assert not list(page.widgets() or [])  # no fields left: the values are page content now
    assert "Jan Jansen" in page.get_text() and "Belgie" in page.get_text()


def test_detects_blanks_on_a_flat_form():
    data = make_flat()
    blanks = forms.detect_blanks(data, _lines(data))
    kinds = [(b["kind"], b["label"]) for b in blanks]
    assert ("line", "Naam") in kinds
    assert ("line", "Adres") in kinds
    assert ("comb", "Postcode") in kinds
    assert ("checkbox", "Ja") in kinds and ("checkbox", "Nee") in kinds
    assert ("box", "Opmerkingen") in kinds
    assert ("line", "Handtekening") in kinds
    assert not any(b["rect"][1] > 450 for b in blanks), "the full-width separator is not a blank"
    comb = next(b for b in blanks if b["kind"] == "comb")
    assert comb["cells"] == 6


def test_marks_and_letter_boxes_are_drawn():
    data = make_flat()
    changes = [
        {"id": "m", "kind": "mark", "mark": "check", "page": 0, "rect": [50, 190, 61, 201]},
        {"id": "x", "kind": "mark", "mark": "cross", "page": 0, "rect": [100, 190, 111, 201]},
        {"id": "o", "kind": "mark", "mark": "circle", "page": 0, "rect": [60, 230, 120, 245]},
        {"id": "k", "kind": "comb", "new_text": "1234AB", "comb_cells": 6, "page": 0, "rect": [110, 148, 192, 162]},
    ]
    out, results = pdf_engine.apply_changes(data, changes)
    assert all(r.applied for r in results)
    page = pdf_engine.open_pdf(out)[0]
    words = [w[4] for w in page.get_text("words") if 148 <= w[1] <= 162]
    assert "".join(w for w in words if w != "Postcode") == "1234AB"
    # one character per box, centred
    for i, ch in enumerate("1234AB"):
        hit = next(w for w in page.get_text("words") if w[4] == ch and 148 <= w[1] <= 162)
        assert 110 + i * 14 <= (hit[0] + hit[2]) / 2 <= 122 + i * 14
    assert len(page.get_drawings()) > len(pdf_engine.open_pdf(data)[0].get_drawings())


def test_labels_match_profile_keys():
    assert forms.match_label("Naam") == "full_name"
    assert forms.match_label("Bedrijfsnaam") == "company_name"
    assert forms.match_label("Company name") == "company_name"
    assert forms.match_label("Geboortedatum") == "date_of_birth"
    assert forms.match_label("Datum") == "today"
    assert forms.match_label("Date of signature") == "today"
    assert forms.match_label("Postcode en woonplaats") in ("postcode", "city")
    assert forms.match_label("E-mailadres") == "email"
    assert forms.match_label("KvK-nummer") == "kvk"
    assert forms.match_label("Favourite colour") is None
    profile = {"first_name": "Jan Pieter", "last_name": "Jansen", "street": "Dorpsstraat", "house_number": "12"}
    assert forms.profile_value(profile, "full_name") == "Jan Pieter Jansen"
    assert forms.profile_value(profile, "address") == "Dorpsstraat 12"
    assert forms.profile_value(profile, "initials") == "J.P."
    assert forms.value_for("Lidnummer", {"extra": [{"label": "Lidnummer", "value": "A-77"}]}) == ("extra", "A-77")


# ------------------------------------------------------------------ API


def test_fill_form_fields_through_the_api(client):
    doc, base = _item(client, "aanvraag.pdf", make_fillable())
    info = client.get(f"{base}/form").json()
    assert {f["name"] for f in info["fields"]} >= {"naam", "akkoord", "land"}

    r = client.post(f"{base}/changes/form-fill", json={"fields": [{"name": "naam", "value": "Jan"},
                                                                  {"name": "akkoord", "value": "Yes"}]})
    assert r.status_code == 200, r.text
    # filling the same field again replaces its change
    r = client.post(f"{base}/changes/form-fill", json={"fields": [{"name": "naam", "value": "Jan Jansen"}]})
    fills = [c for c in r.json()["changes"] if c["kind"] == "form_fill"]
    assert sorted(c["field_name"] for c in fills) == ["akkoord", "naam"]
    assert next(c for c in fills if c["field_name"] == "naam")["new_text"] == "Jan Jansen"
    # back to the original value: no change left for that field
    r = client.post(f"{base}/changes/form-fill", json={"fields": [{"name": "akkoord", "value": "Off"}]})
    assert [c["field_name"] for c in r.json()["changes"] if c["kind"] == "form_fill"] == ["naam"]

    assert client.post(f"{base}/changes/form-fill", json={"fields": [{"name": "land", "value": "Frankrijk"}]}
                       ).status_code == 400
    assert client.post(f"{base}/changes/form-fill", json={"fields": [{"name": "zzz", "value": "x"}]}).status_code == 400
    assert client.post(f"{base}/changes/form-flatten", json={"on": True}).status_code == 200

    client.post(f"{base}/changes/decide", json={"status": "approved"})
    r = client.post(f"{base}/commit")
    assert r.status_code == 200, r.text
    saved = client.get(f"/api/documents/{doc['id']}/file").content
    page = pymupdf.open(stream=saved, filetype="pdf")[0]
    assert "Jan Jansen" in page.get_text() and not list(page.widgets() or [])


def test_flat_form_tools_and_autofill(client):
    _doc, base = _item(client, "formulier.pdf", make_flat())
    blanks = client.get(f"{base}/form").json()["blanks"]
    postcode = next(b for b in blanks if b["kind"] == "comb")
    ja = next(b for b in blanks if b["kind"] == "checkbox" and b["label"] == "Ja")

    r = client.post(f"{base}/changes/mark", json={"page": 0, "rect": ja["rect"], "mark": "check"})
    assert r.status_code == 200, r.text
    mark = r.json()["changes"][-1]
    assert mark["kind"] == "mark" and mark["field_label"] == "Tick"
    r = client.patch(f"{base}/changes/{mark['id']}", json={"mark": "cross"})
    assert r.json()["changes"][-1]["mark"] == "cross"
    assert client.post(f"{base}/changes/comb", json={"page": 0, "rect": postcode["rect"], "cells": 6,
                                                     "text": ""}).status_code == 400

    profile = client.put("/api/form-profile", json={"values": {"first_name": "Jan", "last_name": "Jansen",
                                                               "street": "Dorpsstraat", "house_number": "12",
                                                               "postcode": "1234AB", "bogus": "x"}})
    assert profile.status_code == 200 and "bogus" not in profile.json()["values"]
    assert client.get("/api/form-profile").json()["values"]["postcode"] == "1234AB"

    r = client.post(f"{base}/form-autofill", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    got = {f["key"]: f["value"] for f in body["filled"]}
    assert got["full_name"] == "Jan Jansen" and got["address"] == "Dorpsstraat 12" and got["postcode"] == "1234AB"
    kinds = {c["kind"] for c in body["item"]["changes"]}
    assert {"mark", "text", "comb"} <= kinds
    # running it again doesn't write the same things twice
    again = client.post(f"{base}/form-autofill", json={}).json()
    assert again["filled"] == []

    prev = client.get(f"{base}/preview")
    text = pymupdf.open(stream=prev.content, filetype="pdf")[0].get_text()
    assert "Jan Jansen" in text and "Dorpsstraat 12" in text


def test_detects_blanks_on_a_scanned_form():
    src = pymupdf.open(stream=make_flat(), filetype="pdf")
    pix = src[0].get_pixmap(dpi=150)
    scan = pymupdf.open()
    page = scan.new_page(width=src[0].rect.width, height=src[0].rect.height)
    page.insert_image(page.rect, pixmap=pix)
    blanks = forms.detect_blanks(scan.tobytes(), [])
    kinds = [b["kind"] for b in blanks]
    assert kinds.count("checkbox") == 2 and "comb" in kinds and kinds.count("line") >= 3
    assert not any(b["rect"][1] > 450 for b in blanks)


def test_fill_blank_writes_replaces_and_clears(client):
    _doc, base = _item(client, "blanks.pdf", make_flat())
    blanks = client.get(f"{base}/form").json()["blanks"]
    adres = next(b for b in blanks if b["label"] == "Adres")
    ja = next(b for b in blanks if b["kind"] == "checkbox" and b["label"] == "Ja")
    body = {"page": 0, "rect": adres["rect"], "kind": "line", "value": "Kerkstraat 1", "label": "Adres"}
    item = client.post(f"{base}/changes/fill-blank", json=body).json()
    assert [c["new_text"] for c in item["changes"]] == ["Kerkstraat 1"]
    text = item["changes"][0]
    assert adres["rect"][0] <= text["rect"][0] and text["rect"][3] <= adres["rect"][3] + 1
    item = client.post(f"{base}/changes/fill-blank", json={**body, "value": "Kerkstraat 2"}).json()
    assert [c["new_text"] for c in item["changes"]] == ["Kerkstraat 2"]
    item = client.post(f"{base}/changes/fill-blank", json={"page": 0, "rect": ja["rect"], "kind": "checkbox",
                                                           "value": "x"}).json()
    assert [c["kind"] for c in item["changes"]] == ["text", "mark"]
    item = client.post(f"{base}/changes/fill-blank", json={"page": 0, "rect": ja["rect"], "kind": "checkbox",
                                                           "value": ""}).json()
    item = client.post(f"{base}/changes/fill-blank", json={**body, "value": ""}).json()
    assert item["changes"] == []
