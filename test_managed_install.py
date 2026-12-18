import io
import hmac
import json
import time
import base64
import hashlib
import sqlite3
import urllib.parse
import pytest
import db as fixer_db
import app as fixer_app
import utils as fixer_utils
import oauth as fixer_oauth
import billing as fixer_billing


@pytest.fixture
def client(tmp_path, monkeypatch):
    test_db = str(tmp_path / "test_managed.db")
    monkeypatch.setattr("db.DB_PATH", test_db)
    monkeypatch.setattr("oauth.DB_PATH", test_db)
    monkeypatch.setattr("routes.DB_PATH", test_db)
    monkeypatch.setattr("webhooks.DB_PATH", test_db)
    monkeypatch.setattr("billing.DB_PATH", test_db)
    monkeypatch.setattr("app.DB_PATH", test_db)

    application = fixer_app.create_app()
    application.config["TESTING"] = True
    with application.test_client() as c:
        yield c


def _make_jwt(payload, secret):
    def _b64u(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode("utf-8")).rstrip(b"=").decode("utf-8")
    h = _b64u({"alg": "HS256", "typ": "JWT"})
    p = _b64u(payload)
    sig = base64.urlsafe_b64encode(
        hmac.new(secret.encode("utf-8"), f"{h}.{p}".encode("utf-8"), hashlib.sha256).digest()
    ).rstrip(b"=").decode("utf-8")
    return f"{h}.{p}.{sig}"


def _sign_oauth(params, secret):
    sorted_params = "&".join(f"{k}={v}" for k, v in sorted(params.items()) if k != "hmac")
    sig = hmac.new(secret.encode("utf-8"), sorted_params.encode("utf-8"), hashlib.sha256).hexdigest()
    return urllib.parse.urlencode({**params, "hmac": sig})


class _FakeHTTPResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_managed_install_dashboard_auto_exchanges_id_token(client, monkeypatch):
    secret = "staging_secret_123"
    api_key = "staging_api_key_456"
    shop = "managed-shop.myshopify.com"

    monkeypatch.setenv("SHOPIFY_API_SECRET", secret)
    monkeypatch.setenv("SHOPIFY_API_KEY", api_key)
    monkeypatch.setattr(fixer_db, "SHOPIFY_API_SECRET", secret)
    monkeypatch.setattr(fixer_db, "SHOPIFY_API_KEY", api_key)
    monkeypatch.setattr(fixer_billing, "sync_store_subscription", lambda s, t=None: (None, None))
    monkeypatch.setattr(fixer_billing, "sync_recent_orders_graphql", lambda s: None)

    captured = {}

    def fake_urlopen(req, timeout=10):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeHTTPResponse({
            "access_token": "shpat_exchanged_offline_token_999",
            "refresh_token": "shprt_refresh_token_999"
        })

    monkeypatch.setattr(fixer_oauth.urllib.request, "urlopen", fake_urlopen)

    now = int(time.time())
    id_token = _make_jwt(
        {"aud": api_key, "dest": f"https://{shop}", "exp": now + 120, "nbf": now - 10},
        secret
    )

    resp = client.get(f"/api/fixer/dashboard?shop={shop}&id_token={id_token}")
    assert resp.status_code == 200
    assert "Fixer Order" in resp.get_data(as_text=True)

    assert captured["url"] == f"https://{shop}/admin/oauth/access_token"
    assert captured["body"]["grant_type"] == "urn:ietf:params:oauth:grant-type:token-exchange"
    assert captured["body"]["subject_token"] == id_token
    assert captured["body"]["subject_token_type"] == "urn:ietf:params:oauth:token-type:id_token"
    assert captured["body"]["requested_token_type"] == "urn:shopify:params:oauth:token-type:offline-access-token"
    assert captured["body"]["expiring"] == 1

    with sqlite3.connect(fixer_billing.DB_PATH) as conn:
        row = conn.execute(
            "SELECT fixer_id, access_token, refresh_token, plan FROM stores WHERE store_id = ?",
            (shop,)
        ).fetchone()
    assert row is not None
    assert row[0].startswith("fx_")
    assert row[1] == "shpat_exchanged_offline_token_999"
    assert row[2] == "shprt_refresh_token_999"
    assert row[3] == "free"


def test_managed_install_hmac_bootstrap_and_session_ping_exchange(client, monkeypatch):
    secret = "staging_secret_123"
    api_key = "staging_api_key_456"
    shop = "bootstrap-shop.myshopify.com"

    monkeypatch.setenv("SHOPIFY_API_SECRET", secret)
    monkeypatch.setenv("SHOPIFY_API_KEY", api_key)
    monkeypatch.setattr(fixer_db, "SHOPIFY_API_SECRET", secret)
    monkeypatch.setattr(fixer_db, "SHOPIFY_API_KEY", api_key)
    monkeypatch.setattr(fixer_utils, "SHOPIFY_API_SECRET", secret)

    def fake_urlopen(req, timeout=10):
        return _FakeHTTPResponse({
            "access_token": "shpat_ping_exchanged_token_777",
            "refresh_token": "shprt_ping_refresh_777"
        })

    monkeypatch.setattr(fixer_oauth.urllib.request, "urlopen", fake_urlopen)

    qs = _sign_oauth({"shop": shop, "timestamp": str(int(time.time()))}, secret)
    boot_resp = client.get(f"/api/fixer/dashboard?{qs}")
    assert boot_resp.status_code == 200
    assert "window.shopify.idToken()" in boot_resp.get_data(as_text=True)

    now = int(time.time())
    id_token = _make_jwt(
        {"aud": api_key, "dest": f"https://{shop}", "exp": now + 120, "nbf": now - 10},
        secret
    )
    ping_resp = client.post(
        f"/api/fixer/session-ping?shop={shop}",
        headers={"Authorization": f"Bearer {id_token}"},
        json={"exchange": True}
    )
    assert ping_resp.status_code == 200
    data = ping_resp.get_json()
    assert data["status"] == "session_verified"
    assert data["token_ready"] is True
    assert data["fixer_id"].startswith("fx_")


def test_managed_install_rejects_invalid_token(client, monkeypatch):
    secret = "staging_secret_123"
    api_key = "staging_api_key_456"
    shop = "bad-token-shop.myshopify.com"

    monkeypatch.setenv("SHOPIFY_API_SECRET", secret)
    monkeypatch.setenv("SHOPIFY_API_KEY", api_key)
    monkeypatch.setattr(fixer_db, "SHOPIFY_API_SECRET", secret)
    monkeypatch.setattr(fixer_db, "SHOPIFY_API_KEY", api_key)

    dash_resp = client.get(f"/api/fixer/dashboard?shop={shop}&id_token=fake.bad.token")
    assert dash_resp.status_code == 403

    ping_resp = client.post(
        f"/api/fixer/session-ping?shop={shop}",
        headers={"Authorization": "Bearer fake.bad.token"},
        json={"exchange": True}
    )
    assert ping_resp.status_code == 401
