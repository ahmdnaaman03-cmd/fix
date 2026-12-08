import json
import sqlite3
import urllib.request
import pytest
import app as fixer_app
import db as fixer_db
import billing as fixer_billing


@pytest.fixture
def client():
    fixer_app.app.config["TESTING"] = True
    fixer_db.init_db()
    with fixer_app.app.test_client() as c:
        yield c


def test_monthly_usage_resets_automatically_on_new_month(client):
    shop = "monthly-reset-shop.myshopify.com"
    fixer_id = "fx_mreset1"
    with sqlite3.connect(fixer_db.DB_PATH) as conn:
        conn.execute("DELETE FROM stores WHERE store_id = ?", (shop,))
        conn.execute("DELETE FROM order_logs WHERE store_id = ?", (shop,))
        conn.execute(
            "INSERT INTO stores (fixer_id, store_id, plan, subscription_status, orders_count, usage_month) VALUES (?, ?, 'free', 'none', 50, '2000-01')",
            (fixer_id, shop)
        )
        conn.commit()

    resp = client.post("/api/fixer/webhook/order", json={
        "store_id": shop,
        "id": "77001",
        "phone": "01012345678"
    })
    assert resp.status_code == 200
    body = resp.get_json()
    assert body.get("status") != "upgrade_required"
    assert body["orders_used"] == 1
    assert body["clean_phone"] == "+201012345678"


def test_dashboard_displays_zero_after_month_rollover(client):
    shop = "monthly-dash-shop.myshopify.com"
    fixer_id = "fx_mdash1"
    with sqlite3.connect(fixer_db.DB_PATH) as conn:
        conn.execute("DELETE FROM stores WHERE store_id = ?", (shop,))
        conn.execute("DELETE FROM order_logs WHERE store_id = ?", (shop,))
        conn.execute(
            "INSERT INTO stores (fixer_id, store_id, plan, subscription_status, orders_count, usage_month) VALUES (?, ?, 'free', 'none', 50, '2000-01')",
            (fixer_id, shop)
        )
        conn.commit()

    resp = client.get(f"/api/fixer/dashboard?shop={shop}&fixer_id={fixer_id}")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Plan: FREE (0 / 50 orders)" in html


def test_dynamic_billing_respects_partner_development_flag(monkeypatch):
    captured = []

    class DummyResp:
        def __init__(self, payload):
            self._payload = payload

        def read(self):
            return json.dumps(self._payload).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    def make_fake_urlopen(partner_dev_value):
        def fake_urlopen(req, timeout=10):
            body = json.loads(req.data.decode("utf-8"))
            if "ShopPlanType" in body.get("query", ""):
                if partner_dev_value == "ERROR":
                    raise RuntimeError("network_down")
                return DummyResp({"data": {"shop": {"plan": {"partnerDevelopment": partner_dev_value}}}})
            captured.append(body["variables"]["test"])
            return DummyResp({
                "data": {
                    "appSubscriptionCreate": {
                        "confirmationUrl": "https://admin.shopify.com/confirm-test",
                        "userErrors": []
                    }
                }
            })
        return fake_urlopen

    # Case 1: Dev store -> test=True even if SHOPIFY_BILLING_TEST=false
    monkeypatch.setenv("SHOPIFY_BILLING_TEST", "false")
    monkeypatch.setattr(urllib.request, "urlopen", make_fake_urlopen(True))
    url1 = fixer_billing.create_shopify_charge("dev-store.myshopify.com", "shpat_123456789012", "https://example.com/ret")
    assert url1 == "https://admin.shopify.com/confirm-test"

    # Case 2: Live merchant store -> test=False even if SHOPIFY_BILLING_TEST=true
    monkeypatch.setenv("SHOPIFY_BILLING_TEST", "true")
    monkeypatch.setattr(urllib.request, "urlopen", make_fake_urlopen(False))
    fixer_billing.create_shopify_charge("real-merchant.myshopify.com", "shpat_123456789012", "https://example.com/ret")

    # Case 3: Query fails -> safe fallback to SHOPIFY_BILLING_TEST ("false")
    monkeypatch.setenv("SHOPIFY_BILLING_TEST", "false")
    monkeypatch.setattr(urllib.request, "urlopen", make_fake_urlopen("ERROR"))
    fixer_billing.create_shopify_charge("fallback-store.myshopify.com", "shpat_123456789012", "https://example.com/ret")

    assert captured == [True, False, False]
