import json
import sqlite3
import pytest
import app as fixer_app
import db as fixer_db
import billing as fixer_billing
import webhooks as fixer_webhooks


@pytest.fixture
def client(tmp_path, monkeypatch):
    test_db = str(tmp_path / "test_limit_fixer.db")
    monkeypatch.setattr("db.DB_PATH", test_db)
    monkeypatch.setattr("oauth.DB_PATH", test_db)
    monkeypatch.setattr("routes.DB_PATH", test_db)
    monkeypatch.setattr("webhooks.DB_PATH", test_db)
    monkeypatch.setattr("billing.DB_PATH", test_db)
    monkeypatch.setattr("app.DB_PATH", test_db)

    application = fixer_app.create_app()
    application.config["TESTING"] = True
    with application.test_client() as client:
        yield client


def _insert_store(db_path, fixer_id, store_id, orders_count, plan="free", sub_status="none", usage_month=None, limit_notified_month=None):
    month = usage_month or fixer_db.get_current_usage_month()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO stores (fixer_id, store_id, access_token, plan, subscription_status, orders_count, usage_month, limit_notified_month)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (fixer_id, store_id, "shpat_valid_test_token_12345", plan, sub_status, orders_count, month, limit_notified_month)
        )
        conn.commit()


def test_order_51_tags_once_per_month_and_does_not_repeat_on_order_52(client, monkeypatch):
    shop = "hk-limit-shop.myshopify.com"
    _insert_store(fixer_billing.DB_PATH, "fx_lim1", shop, orders_count=50)

    tag_calls = []
    def fake_tags_add(s, token, order_gid, tags):
        tag_calls.append((s, order_gid, tags))
        return True

    monkeypatch.setattr(fixer_webhooks, "execute_tags_add_graphql", fake_tags_add)

    resp51 = client.post("/api/fixer/webhook/order", json={
        "store_id": shop,
        "id": "51001",
        "name": "#1051",
        "shipping_address": {"phone": "91234567", "country_code": "HK"}
    })
    assert resp51.status_code == 200
    data51 = resp51.get_json()
    assert data51["status"] == "upgrade_required"
    assert data51["shopify_action"] == "tagged_limit_reached"
    assert len(tag_calls) == 1
    assert tag_calls[0][1] == "gid://shopify/Order/51001"
    assert tag_calls[0][2] == [fixer_webhooks.FREE_LIMIT_TAG]
    assert len(fixer_webhooks.FREE_LIMIT_TAG) <= 40

    with sqlite3.connect(fixer_billing.DB_PATH) as conn:
        notified_month = conn.execute(
            "SELECT limit_notified_month FROM stores WHERE store_id = ?", (shop,)
        ).fetchone()[0]
    assert notified_month == fixer_db.get_current_usage_month()

    resp52 = client.post("/api/fixer/webhook/order", json={
        "store_id": shop,
        "id": "51002",
        "name": "#1052",
        "shipping_address": {"phone": "91234568", "country_code": "HK"}
    })
    assert resp52.status_code == 200
    data52 = resp52.get_json()
    assert data52["status"] == "upgrade_required"
    assert data52["shopify_action"] == "limit_reached_silent"
    assert len(tag_calls) == 1


def test_monthly_reset_clears_orders_count_and_limit_notified_month(client, monkeypatch):
    shop = "reset-limit-shop.myshopify.com"
    _insert_store(
        fixer_billing.DB_PATH,
        "fx_lim2",
        shop,
        orders_count=50,
        usage_month="2026-11",
        limit_notified_month="2026-11"
    )
    monkeypatch.setattr(fixer_webhooks, "execute_order_update_graphql", lambda s, t, inp: True)

    resp = client.post("/api/fixer/webhook/order", json={
        "store_id": shop,
        "id": "61001",
        "name": "#2001",
        "shipping_address": {"phone": "01012345678", "country_code": "EG"}
    })
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["validation_status"] == "valid"
    assert data["orders_used"] == 1

    with sqlite3.connect(fixer_billing.DB_PATH) as conn:
        row = conn.execute(
            "SELECT orders_count, usage_month, limit_notified_month FROM stores WHERE store_id = ?",
            (shop,)
        ).fetchone()
    assert row == (1, fixer_db.get_current_usage_month(), None)


def test_tags_add_graphql_uses_shared_api_version_and_does_not_touch_address(monkeypatch):
    captured = {}

    class DummyResp:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return json.dumps({
                "data": {"tagsAdd": {"node": {"id": "gid://shopify/Order/999"}, "userErrors": []}}
            }).encode("utf-8")

    def fake_urlopen(req, timeout=10):
        captured["url"] = req.full_url
        captured["payload"] = json.loads(req.data.decode("utf-8"))
        return DummyResp()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    ok = fixer_webhooks._execute_tags_add_graphql_impl(
        "demo.myshopify.com",
        "shpat_valid_test_token_12345",
        "gid://shopify/Order/999",
        [fixer_webhooks.FREE_LIMIT_TAG]
    )
    assert ok is True
    assert f"/admin/api/{fixer_db.SHOPIFY_API_VERSION}/graphql.json" in captured["url"]
    assert "tagsAdd" in captured["payload"]["query"]
    assert "shippingAddress" not in captured["payload"]["query"]
    assert captured["payload"]["variables"] == {
        "id": "gid://shopify/Order/999",
        "tags": [fixer_webhooks.FREE_LIMIT_TAG]
    }


def test_dashboard_shows_approaching_limit_banner_at_43_of_50(client, monkeypatch):
    shop = "approaching-shop.myshopify.com"
    _insert_store(fixer_billing.DB_PATH, "fx_lim3", shop, orders_count=43)
    monkeypatch.setattr(fixer_billing, "sync_store_subscription", lambda s, t: (None, None))
    monkeypatch.setattr(fixer_billing, "sync_recent_orders_graphql", lambda s: 0)

    resp = client.get(f"/api/fixer/dashboard?shop={shop}&fixer_id=fx_lim3")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Approaching Free Monthly Limit (43 / 50 orders):" in html
    assert "<strong>7</strong> free validated orders remaining" in html
    assert "Upgrade to Pro ($4.99/mo)" in html
    assert "Free Monthly Limit Reached" not in html


def test_dashboard_shows_limit_reached_banner_at_50_of_50(client, monkeypatch):
    shop = "reached-shop.myshopify.com"
    _insert_store(fixer_billing.DB_PATH, "fx_lim4", shop, orders_count=50)
    monkeypatch.setattr(fixer_billing, "sync_store_subscription", lambda s, t: (None, None))
    monkeypatch.setattr(fixer_billing, "sync_recent_orders_graphql", lambda s: 0)

    resp = client.get(f"/api/fixer/dashboard?shop={shop}&fixer_id=fx_lim4")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Free Monthly Limit Reached (50 / 50 orders):" in html
    assert "paused for the rest of this month" in html
    assert "Upgrade to Pro ($4.99/mo)" in html


def test_dashboard_hides_limit_banners_below_80_percent_and_for_pro(client, monkeypatch):
    shop_free = "below-limit-shop.myshopify.com"
    _insert_store(fixer_billing.DB_PATH, "fx_lim5", shop_free, orders_count=39)
    shop_pro = "pro-unlimited-shop.myshopify.com"
    _insert_store(fixer_billing.DB_PATH, "fx_lim6", shop_pro, orders_count=120, plan="pro", sub_status="active")

    monkeypatch.setattr(fixer_billing, "sync_store_subscription", lambda s, t: (None, None))
    monkeypatch.setattr(fixer_billing, "sync_recent_orders_graphql", lambda s: 0)

    html_free = client.get(f"/api/fixer/dashboard?shop={shop_free}&fixer_id=fx_lim5").get_data(as_text=True)
    assert "Approaching Free Monthly Limit" not in html_free
    assert "Free Monthly Limit Reached" not in html_free

    html_pro = client.get(f"/api/fixer/dashboard?shop={shop_pro}&fixer_id=fx_lim6").get_data(as_text=True)
    assert "Approaching Free Monthly Limit" not in html_pro
    assert "Free Monthly Limit Reached" not in html_pro
