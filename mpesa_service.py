import os
import time
import base64
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

# Configure via environment variables (defaults are Safaricom Sandbox placeholders)
ENV = os.getenv("MPESA_ENV", "sandbox").lower()
BASE_URL = "https://api.safaricom.co.ke" if ENV == "production" else "https://sandbox.safaricom.co.ke"

CONSUMER_KEY = os.getenv("MPESA_CONSUMER_KEY", "")
CONSUMER_SECRET = os.getenv("MPESA_CONSUMER_SECRET", "")
SHORTCODE = os.getenv("MPESA_SHORTCODE", "174379")
PASSKEY = os.getenv("MPESA_PASSKEY", "")
CALLBACK_URL = os.getenv("MPESA_CALLBACK_URL", "https://example.com/api/payments/callback")

_token_cache = {"token": None, "expires_at": 0}

def normalize_phone(phone: str) -> str:
    digits = "".join(ch for ch in str(phone) if ch.isdigit())
    if digits.startswith("0") and len(digits) == 10:
        return "254" + digits[1:]
    if digits.startswith("7") or digits.startswith("1"):
        if len(digits) == 9:
            return "254" + digits
    if digits.startswith("254") and len(digits) == 12:
        return digits
    raise ValueError("Phone must be in format 07XXXXXXXX, 01XXXXXXXX, or 2547XXXXXXXX")

def get_access_token() -> str:
    if not CONSUMER_KEY or not CONSUMER_SECRET:
        raise RuntimeError("Set MPESA_CONSUMER_KEY and MPESA_CONSUMER_SECRET environment variables first.")
    now = time.time()
    if _token_cache["token"] and now < _token_cache["expires_at"]:
        return _token_cache["token"]

    auth_str = base64.b64encode(f"{CONSUMER_KEY}:{CONSUMER_SECRET}".encode()).decode()
    resp = requests.get(
        f"{BASE_URL}/oauth/v1/generate?grant_type=client_credentials",
        headers={"Authorization": f"Basic {auth_str}"},
        timeout=15
    )
    resp.raise_for_status()
    data = resp.json()
    _token_cache["token"] = data["access_token"]
    _token_cache["expires_at"] = now + max(60, int(data.get("expires_in", 3599)) - 120)
    return _token_cache["token"]

def initiate_stk_push(phone: str, amount: float, account_ref: str, description: str = "WiFi Payment") -> dict:
    msisdn = normalize_phone(phone)
    whole_amount = int(round(float(amount)))
    if whole_amount < 1:
        raise ValueError("Amount must be at least KES 1.")
    if not PASSKEY:
        raise RuntimeError("Set MPESA_PASSKEY environment variable first.")

    token = get_access_token()
    timestamp = datetime.now(ZoneInfo("Africa/Nairobi")).strftime("%Y%m%d%H%M%S")
    password_raw = f"{SHORTCODE}{PASSKEY}{timestamp}"
    password_b64 = base64.b64encode(password_raw.encode()).decode()

    payload = {
        "BusinessShortCode": SHORTCODE,
        "Password": password_b64,
        "Timestamp": timestamp,
        "TransactionType": "CustomerPayBillOnline",
        "Amount": whole_amount,
        "PartyA": msisdn,
        "PartyB": SHORTCODE,
        "PhoneNumber": msisdn,
        "CallBackURL": CALLBACK_URL,
        "AccountReference": account_ref[:12],
        "TransactionDesc": description[:13]
    }

    resp = requests.post(
        f"{BASE_URL}/mpesa/stkpush/v1/processrequest",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json=payload,
        timeout=20
    )
    resp.raise_for_status()
    return resp.json()
