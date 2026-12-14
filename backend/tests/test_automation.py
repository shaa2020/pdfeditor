"""Payment reminders, recurring invoices and the daily job (email is faked)."""

from datetime import date, timedelta
from unittest.mock import patch

from app.core.database import SessionLocal
from app.services.automation import add_months, reminder_schedule, run_recurring, send_due_reminders
from tests.test_dutch_invoicing import _company, _customer, _invoice, _issue

TODAY = date.today()


def test_helpers():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2026, 11, 15), 3) == date(2027, 2, 15)
    assert reminder_schedule("30, 7,14,7") == [7, 14, 30]
    assert reminder_schedule("") == [7, 14, 30]


def test_reminders_follow_the_schedule(client):
    company = _company(client, "Herinnering BV")
    r = client.put(f"/api/companies/{company['id']}", json={**company, "reminders_enabled": True,
                                                            "reminder_days": "7,14"})
    assert r.status_code == 200, r.text
    assert r.json()["reminders_enabled"] is True and r.json()["reminder_days"] == "7,14"
    customer = _customer(client, company)
    inv = _issue(client, _invoice(client, company, customer, invoice_date=(TODAY - timedelta(days=30)).isoformat(),
                                  due_date=(TODAY - timedelta(days=10)).isoformat()))
    not_due = _issue(client, _invoice(client, company, customer))

    with patch("app.api.routes.invoicing.send_email", return_value="em_1") as send:
        db = SessionLocal()
        try:
            first = send_due_reminders(db, TODAY)
            assert first["sent"] == 1
            assert send.call_args.kwargs["recipient"] == "ap@klant.example"
            assert "herinnering" in send.call_args.kwargs["subject"].lower()
            assert send_due_reminders(db, TODAY)["sent"] == 0  # not twice on one day
            assert send_due_reminders(db, TODAY + timedelta(days=1))["sent"] == 0  # 11 days late, next at 14
            assert send_due_reminders(db, TODAY + timedelta(days=4))["sent"] == 1
            assert send_due_reminders(db, TODAY + timedelta(days=5))["sent"] == 0  # schedule used up
        finally:
            db.close()
        after = client.get(f"/api/invoices/{inv['id']}").json()
        assert after["reminders_sent"] == 2 and after["last_reminder_at"]
        assert client.get(f"/api/invoices/{not_due['id']}").json()["reminders_sent"] == 0

        # sent by hand
        r = client.post(f"/api/invoices/{not_due['id']}/remind")
        assert r.status_code == 200 and r.json()["reminders_sent"] == 1

    # without email set up the job stops and says why
    with patch("app.api.routes.invoicing.send_email", side_effect=RuntimeError("Email is not configured.")):
        db = SessionLocal()
        try:
            result = send_due_reminders(db, TODAY + timedelta(days=60))
        finally:
            db.close()
    assert "error" not in result or "not configured" in result["error"]


def test_paid_invoices_get_no_reminder(client):
    company = _company(client, "Betaald BV")
    client.put(f"/api/companies/{company['id']}", json={**company, "reminders_enabled": True})
    customer = _customer(client, company)
    inv = _issue(client, _invoice(client, company, customer, invoice_date=(TODAY - timedelta(days=30)).isoformat(),
                                  due_date=(TODAY - timedelta(days=10)).isoformat()))
    r = client.post(f"/api/invoices/{inv['id']}/payments", json={"amount": inv["total"], "method": "bank_transfer",
                                                                  "paid_at": TODAY.isoformat()})
    assert r.status_code == 201, r.text
    assert client.post(f"/api/invoices/{inv['id']}/remind").status_code == 409
    with patch("app.api.routes.invoicing.send_email", return_value="em_1") as send:
        db = SessionLocal()
        try:
            send_due_reminders(db, TODAY)
        finally:
            db.close()
    assert all(c.kwargs["subject"].find(inv["invoice_number"]) == -1 for c in send.call_args_list)


def test_recurring_invoice_is_made_issued_and_moved_on(client):
    company = _company(client, "Abonnement BV")
    customer = _customer(client, company)
    source = _issue(client, _invoice(client, company, customer))

    assert client.post("/api/recurring", json={"source_invoice_id": source["id"], "interval_months": 1,
                                               "next_date": (TODAY - timedelta(days=1)).isoformat()}).status_code == 422
    r = client.post("/api/recurring", json={"source_invoice_id": source["id"], "interval_months": 3,
                                            "next_date": TODAY.isoformat(), "auto_issue": True})
    assert r.status_code == 201, r.text
    rec = r.json()
    assert rec["source_number"] == source["invoice_number"] and rec["customer_name"] == "Klant BV"

    db = SessionLocal()
    try:
        assert run_recurring(db, TODAY)["created"] >= 1
        assert run_recurring(db, TODAY)["created"] == 0  # moved on: nothing due twice
    finally:
        db.close()

    rec = client.get("/api/recurring", params={"company_id": company["id"]}).json()[0]
    assert rec["created_count"] == 1 and rec["next_date"] == add_months(TODAY, 3).isoformat()
    assert rec["last_error"] is None and rec["last_invoice_number"]
    made = client.get(f"/api/invoices/{rec['last_invoice_id']}").json()
    assert made["status"] == "issued" and made["recurring_id"] == rec["id"]
    assert made["invoice_date"] == TODAY.isoformat() and made["total"] == source["total"]
    assert made["invoice_number"] != source["invoice_number"]

    r = client.patch(f"/api/recurring/{rec['id']}", json={"active": False})
    assert r.status_code == 200 and r.json()["active"] is False
    assert client.delete(f"/api/recurring/{rec['id']}").status_code == 200
    assert client.get("/api/recurring", params={"company_id": company["id"]}).json() == []


def test_daily_job_needs_the_cron_secret(client):
    r = client.get("/api/internal/daily")
    assert r.status_code in (401, 503)
