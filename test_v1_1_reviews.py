import sqlite3
import pytest
import app as fixer_app
import db as fixer_db


@pytest.fixture
def client():
    fixer_app.app.config["TESTING"] = True
    fixer_db.init_db()
    with fixer_app.app.test_client() as c:
        yield c


def test_dashboard_includes_shopify_reviews_api_and_threshold(client):
    shop = "reviews-test-shop.myshopify.com"
    fixer_id = "fx_rev12345"
    with sqlite3.connect(fixer_db.DB_PATH) as conn:
        conn.execute("DELETE FROM stores WHERE store_id = ?", (shop,))
        conn.execute("DELETE FROM order_logs WHERE store_id = ?", (shop,))
        conn.execute(
            "INSERT INTO stores (fixer_id, store_id, plan, subscription_status, orders_count) VALUES (?, ?, 'free', 'downgraded', 2)",
            (fixer_id, shop)
        )
        conn.execute(
            "INSERT INTO order_logs (fixer_id, store_id, order_id, order_name, raw_phone, clean_phone, status) VALUES (?, ?, '9001', '#9001', '01012', NULL, 'invalid_format')",
            (fixer_id, shop)
        )
        conn.commit()

    resp = client.get(f"/api/fixer/dashboard?shop={shop}&fixer_id={fixer_id}")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    assert "window.shopify.reviews.request()" in html
    assert "const fixerRiskedCount = 1;" in html
    assert "const reviewEligible = (fixerRiskedCount >= 1) || (fixerTotalProcessed >= 10);" in html
    assert 'id="downgraded-banner"' in html
    assert "dismissDowngradeBanner()" in html
