import os
import re
import hmac
import hashlib
import base64
from flask import has_app_context, current_app
from db import SHOPIFY_API_SECRET

ARABIC_DIGITS_MAP = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹",
    "01234567890123456789"
)

COUNTRY_CODES = {
    # MENA & Arab World
    "EG": "+20", "SA": "+966", "AE": "+971", "KW": "+965", "QA": "+974",
    "BH": "+973", "OM": "+968", "JO": "+962", "MA": "+212", "TN": "+216",
    "DZ": "+213", "LY": "+218", "LB": "+961", "IQ": "+964", "YE": "+967",
    "SD": "+249", "PS": "+970", "SY": "+963", "MR": "+222", "SO": "+252",
    # South & Southeast Asia (Major COD Markets)
    "IN": "+91", "PK": "+92", "BD": "+880", "LK": "+94", "NP": "+977",
    "ID": "+62", "PH": "+63", "MY": "+60", "SG": "+65", "VN": "+84",
    "TH": "+66", "KH": "+855", "MM": "+95",
    # Africa
    "NG": "+234", "ZA": "+27", "KE": "+254", "GH": "+233", "ET": "+251",
    "TZ": "+255", "UG": "+256", "SN": "+221", "CI": "+225", "CM": "+237",
    # Americas
    "US": "+1", "CA": "+1", "MX": "+52", "BR": "+55", "AR": "+54",
    "CO": "+57", "CL": "+56", "PE": "+51", "EC": "+593", "UY": "+598",
    # Europe
    "GB": "+44", "DE": "+49", "FR": "+33", "IT": "+39", "ES": "+34",
    "NL": "+31", "BE": "+32", "CH": "+41", "AT": "+43", "SE": "+46",
    "NO": "+47", "DK": "+45", "FI": "+358", "PL": "+48", "PT": "+351",
    "IE": "+353", "GR": "+30", "RO": "+40", "CZ": "+420", "HU": "+36",
    "BG": "+359", "HR": "+385", "SK": "+421", "SI": "+386", "RS": "+381",
    "TR": "+90", "UA": "+380", "RU": "+7", "CY": "+357", "MT": "+356",
    # East Asia & Oceania
    "AU": "+61", "NZ": "+64", "JP": "+81", "KR": "+82", "CN": "+86",
    "HK": "+852", "TW": "+886",
}

def verify_shopify_hmac(raw_body, hmac_header):
    if has_app_context() and current_app.config.get("TESTING") and not hmac_header:
        return True
    secret = (os.environ.get("SHOPIFY_API_SECRET") or SHOPIFY_API_SECRET or "").strip()
    if not secret or not hmac_header:
        return False
    if isinstance(raw_body, str):
        raw_body = raw_body.encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    computed_hmac = base64.b64encode(digest).decode("utf-8").strip()
    return hmac.compare_digest(computed_hmac, hmac_header.strip())

def verify_oauth_hmac(params):
    secret = (os.environ.get("SHOPIFY_API_SECRET") or SHOPIFY_API_SECRET or "").strip()
    if not secret:
        return False
    hmac_val = params.get("hmac")
    if not hmac_val:
        return False
    sorted_params = "&".join(
        f"{k}={v}" for k, v in sorted(params.items()) if k != "hmac"
    )
    digest = hmac.new(
        secret.encode("utf-8"),
        sorted_params.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(digest, hmac_val)

def extract_order_phone(data):
    shipping = data.get("shipping_address") or {}
    billing = data.get("billing_address") or {}
    customer = data.get("customer") or {}

    raw_phone = (
        shipping.get("phone")
        or billing.get("phone")
        or data.get("phone")
        or customer.get("phone")
        or ""
    )
    country_code_iso = (
        shipping.get("country_code")
        or billing.get("country_code")
        or ""
    )
    iso = str(country_code_iso).strip().upper()
    if not iso:
        dial_code = "+20"
    else:
        dial_code = COUNTRY_CODES.get(iso, "")
    return raw_phone, dial_code

def validate_and_format_phone(raw_phone, default_country_code="+20"):
    if not raw_phone:
        return None, "missing_phone"
    normalized_input = str(raw_phone).translate(ARABIC_DIGITS_MAP)
    digits = re.sub(r"[^\d+]", "", normalized_input)
    if "+" in digits:
        digits = ("+" if digits.startswith("+") else "") + digits.replace("+", "")

    if digits.startswith("00"):
        digits = "+" + digits[2:]

    if default_country_code == "+20":
        m_eg_zero = re.match(r"^\+200(1[0125]\d{8})$", digits)
        if m_eg_zero:
            digits = "+20" + m_eg_zero.group(1)
        elif not digits.startswith("+20"):
            m_eg = re.search(r"^(?:\+\d{1,3}|20|0)?(1[0125]\d{8})$", digits)
            if m_eg:
                digits = "+20" + m_eg.group(1)
    elif default_country_code in ("+966", "+971"):
        cc_num = default_country_code[1:]
        m_gcc_zero = re.match(rf"^\+{cc_num}0(5\d{{8}})$", digits)
        if m_gcc_zero:
            digits = default_country_code + m_gcc_zero.group(1)
        elif not digits.startswith(default_country_code):
            m_gcc = re.search(rf"^(?:\+\d{{1,3}}|{cc_num}|0)?(5\d{{8}})$", digits)
            if m_gcc:
                digits = default_country_code + m_gcc.group(1)
    elif default_country_code == "+91":
        m_in = re.match(r"^(?:\+?91)?0?([6-9]\d{9})$", digits)
        if m_in:
            digits = "+91" + m_in.group(1)

    if not digits.startswith("+"):
        if digits.startswith("0") and not digits.startswith("00"):
            digits = (default_country_code or "") + digits[1:]
        elif default_country_code:
            cc_num = default_country_code.lstrip("+")
            if cc_num == "1" and re.match(r"^1[2-9]\d{9}$", digits):
                digits = "+" + digits
            elif (
                cc_num
                and cc_num != "1"
                and digits.startswith(cc_num)
                and 10 <= len(digits) <= 15
                and (len(digits) - len(cc_num)) >= 8
            ):
                digits = "+" + digits
            else:
                digits = default_country_code + digits

    if digits.startswith("+20"):
        if re.match(r"^\+201[0125]\d{8}$", digits):
            return digits, "valid"
        return None, "invalid_format"

    if digits.startswith(("+966", "+971")):
        if re.match(r"^\+(966|971)5\d{8}$", digits):
            return digits, "valid"
        return None, "invalid_format"

    if digits.startswith("+91"):
        if re.match(r"^\+91[6-9]\d{9}$", digits):
            return digits, "valid"
        return None, "invalid_format"

    if re.match(r"^\+[1-9]\d{9,14}$", digits):
        return digits, "valid"
    return None, "invalid_format"
