"""Online payments through the business's own Mollie account (Mollie is faked; nothing leaves the test)."""

from unittest.mock import patch

import httpx
import pymupdf

from tests.test_dutch_invoicing import _company, _customer, _invoice, _issue

KEY = "test_" + "a" * 30


class FakeMollie:
    def __init__(self):
        self.payments = {}
        self.created = []

    def __call__(self, method, url, json=None, headers=None, timeout=None):
        assert headers["Authorization"] == f"Bearer {KEY}"
        path = url.split("/v2", 1)[1]
        req = httpx.Request(method, url)
        if path == "/methods":
            return httpx.Response(200, json={"_embedded": {"methods": []}}, request=req)
        if method == "POST" and path == "/payments":
            pid = f"tr_{len(self.payments) + 1}"
            self.created.append(json)
            self.payments[pid] = {"id": pid, "status": "open", "amount": json["amount"], "method": None,
                                  "metadata": json["metadata"],
                                  "_links": {"checkout": {"href": f"https://www.mollie.com/checkout/{pid}"}}}
            return httpx.Response(201, json=self.payments[pid], request=req)
        if method == "GET" and path.startswith("/payments/"):
            p = self.payments.get(path.rsplit("/", 1)[1])
            return httpx.Response(200 if p else 404, json=p or {"detail": "Not found"}, request=req)
        raise AssertionError(path)

    def pay(self, pid):
        self.payments[pid].update(status="paid", method="ideal", paidAt="2026-12-14T10:00:00+00:00")


def test_connect_pay_and_get_marked_paid(client):
    company = _company(client, "Mollie BV")
    customer = _customer(client, company)
    mollie = FakeMollie()
    with patch("app.services.payments.httpx.request", mollie):
        assert client.put(f"/api/companies/{company['id']}/online-payments",
                          json={"api_key": "sk_live_nope"}).status_code == 422
        r = client.put(f"/api/companies/{company['id']}/online-payments", json={"api_key": KEY})
        assert r.status_code == 200 and r.json() == {"online_payments": True, "mode": "test"}
        c = client.get(f"/api/companies/{company['id']}").json()
        assert c["online_payments"] is True and c["online_payments_mode"] == "test" and KEY not in str(c)

        inv = _issue(client, _invoice(client, company, customer))
        assert inv["pay_url"].startswith("http://localhost:3000/pay/")
        token = inv["pay_url"].rsplit("/", 1)[1]

        # the PDF carries a tappable pay link
        pdf = pymupdf.open(stream=client.get(f"/api/invoices/{inv['id']}/pdf").content, filetype="pdf")
        assert any(link.get("uri") == inv["pay_url"] for link in pdf[0].get_links())
        assert "Betaal direct online" in pdf[0].get_text()

        info = client.get(f"/api/pay/{token}").json()
        assert info["state"] == "open" and info["amount"] == "242.00" and info["seller"] == "Mollie BV"
        r = client.post(f"/api/pay/{token}/checkout")
        assert r.status_code == 200 and r.json()["checkout_url"].endswith("tr_1")
        assert mollie.created[0]["amount"] == {"currency": "EUR", "value": "242.00"}
        assert mollie.created[0]["webhookUrl"].endswith(f"/api/pay/{token}/webhook")

        # a webhook for an unpaid payment changes nothing; forged ids are refused
        assert client.post(f"/api/pay/{token}/webhook", data={"id": "tr_1"}).status_code == 200
        assert client.get(f"/api/invoices/{inv['id']}").json()["status"] == "issued"
        assert client.post(f"/api/pay/{token}/webhook", data={"id": "evil"}).status_code == 400

        mollie.pay("tr_1")
        client.post(f"/api/pay/{token}/webhook", data={"id": "tr_1"})
        client.post(f"/api/pay/{token}/webhook", data={"id": "tr_1"})  # repeated: recorded once
        after = client.get(f"/api/invoices/{inv['id']}").json()
        assert after["status"] == "paid" and len(after["payments"]) == 1
        assert after["payments"][0]["method"] == "ideal" and after["pay_url"] is None
        assert client.get(f"/api/pay/{token}").json()["state"] == "paid"
        assert client.post(f"/api/pay/{token}/checkout").status_code == 409


def test_payment_found_when_customer_returns_before_the_webhook(client):
    company = _company(client, "Return BV")
    customer = _customer(client, company)
    mollie = FakeMollie()
    with patch("app.services.payments.httpx.request", mollie):
        client.put(f"/api/companies/{company['id']}/online-payments", json={"api_key": KEY})
        inv = _issue(client, _invoice(client, company, customer))
        token = inv["pay_url"].rsplit("/", 1)[1]
        client.post(f"/api/pay/{token}/checkout")
        mollie.pay("tr_1")
        assert client.get(f"/api/pay/{token}", params={"check": True}).json()["state"] == "paid"


def test_no_pay_link_without_a_connected_account_and_unknown_tokens_404(client):
    company = _company(client, "Plain BV")
    customer = _customer(client, company)
    inv = _issue(client, _invoice(client, company, customer))
    assert inv["pay_url"] is None
    assert client.get("/api/pay/doesnotexist").status_code == 404
    assert client.get("/api/pay/../../etc").status_code == 404
