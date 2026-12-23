from pathlib import Path
import re
from db import SHOPIFY_API_VERSION


def test_shopify_api_version_unified_to_2026_10():
    assert SHOPIFY_API_VERSION == "2026-10"
    root = Path(__file__).parent
    for fname in ("webhooks.py", "billing.py", "oauth.py"):
        content = (root / fname).read_text(encoding="utf-8")
        assert "/admin/api/2026-01/" not in content, f"Legacy 2026-01 URL found in {fname}"
        assert "/admin/api/{SHOPIFY_API_VERSION}/graphql.json" in content


def test_shopify_app_toml_matches_code_api_version():
    toml_text = (Path(__file__).parent / "shopify.app.toml").read_text(encoding="utf-8")
    match = re.search(r'api_version\s*=\s*"([^"]+)"', toml_text)
    assert match is not None, "api_version not found in shopify.app.toml"
    assert match.group(1) == SHOPIFY_API_VERSION
