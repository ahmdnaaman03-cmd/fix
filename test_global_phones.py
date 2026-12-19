from utils import extract_order_phone, validate_and_format_phone

def test_india_phone_formats():
    for raw in ("9876543210", "09876543210", "919876543210", "+91 98765 43210", "+91 09876543210"):
        clean, status = validate_and_format_phone(raw, default_country_code="+91")
        assert clean == "+919876543210"
        assert status == "valid"

def test_india_mobile_starting_with_91_not_truncated():
    clean, status = validate_and_format_phone("9123456789", default_country_code="+91")
    assert clean == "+919123456789"
    assert status == "valid"

def test_india_invalid_phone_rejected():
    for raw in ("1234567890", "98765", "0000000000"):
        clean, status = validate_and_format_phone(raw, default_country_code="+91")
        assert clean is None
        assert status == "invalid_format"

def test_extract_order_phone_india_and_global_cod_markets():
    raw, dial = extract_order_phone({"shipping_address": {"phone": "9876543210", "country_code": "IN"}})
    assert dial == "+91"
    assert validate_and_format_phone(raw, dial) == ("+919876543210", "valid")

    raw_pk, dial_pk = extract_order_phone({"shipping_address": {"phone": "03001234567", "country_code": "PK"}})
    assert dial_pk == "+92"
    assert validate_and_format_phone(raw_pk, dial_pk) == ("+923001234567", "valid")

    raw_ng, dial_ng = extract_order_phone({"shipping_address": {"phone": "08012345678", "country_code": "NG"}})
    assert dial_ng == "+234"
    assert validate_and_format_phone(raw_ng, dial_ng) == ("+2348012345678", "valid")

def test_unknown_country_does_not_force_egypt_validation():
    raw, dial = extract_order_phone({"shipping_address": {"phone": "+3545551234", "country_code": "IS"}})
    assert dial == ""
    assert validate_and_format_phone(raw, dial) == ("+3545551234", "valid")
