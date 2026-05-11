import hashlib
import base64
import json
import time
import os
import html
import requests
from urllib.parse import urlencode
from flask import Flask, jsonify, request

# ── Configuration ────────────────────────────────────────────────────────────
API1_URL = "https://www48.muenchen.de/buergeransicht/api/citizen/captcha-challenge/"   # returns captcha JSON
API2_URL = "https://www48.muenchen.de/buergeransicht/api/citizen/captcha-verify/"      # verifies solution
API3_URL = "https://www48.muenchen.de/buergeransicht/api/citizen/available-days-by-office/"        # replace with real endpoint

START_DATE = "2026-05-11"
END_DATE = "2026-11-11"
OFFICE_ID = 10461
SERVICE_ID = 10339028
SERVICE_COUNT = 1

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "8628293657:AAH7hY0sSGSSwfky1YNQkEmdVIKePp8Nqr8")
TELEGRAM_WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "whsec_aestha_2026_05_07_7738927208_private")
TELEGRAM_USER_ID = os.getenv("TELEGRAM_USER_ID", "7738927208")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "7738927208")

# Add any headers your API requires (auth tokens, cookies, etc.)
HEADERS = {
    "Accept": "*/*",
    "Accept-Encoding": "gzip, deflate, br, zstd",
    "Accept-Language": "en-US,en;q=0.9,ar;q=0.8,he;q=0.7,ca;q=0.6",
    "Connection": "keep-alive",
    "Host": "www48.muenchen.de",
    "If-Modified-Since": "Mon, 11 May 2026 15:49:26 GMT",
    "Origin": "https://stadt.muenchen.de",
    "Referer": "https://stadt.muenchen.de/",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-site",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36",
    "sec-ch-ua": '"Google Chrome";v="147", "Not.A/Brand";v="8", "Chromium";v="147"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"macOS"',
    "Content-Type": "application/json",
    # "Authorization": "Bearer YOUR_TOKEN",
}
# ─────────────────────────────────────────────────────────────────────────────

app = Flask(__name__)


def fetch_challenge() -> dict:
    """Step 1: Call API1 to get the captcha challenge."""
    print("[1] Fetching captcha challenge...")
    response = requests.get(API1_URL)
    response.raise_for_status()
    challenge = response.json()
    print(f"    Algorithm : {challenge['algorithm']}")
    print(f"    Challenge : {challenge['challenge']}")
    print(f"    Max number: {challenge['maxnumber']}")
    print(f"    Salt      : {challenge['salt']}")
    return challenge


def solve_captcha(challenge: dict) -> dict:
    """
    Step 2: Brute-force the proof-of-work.
    Finds n where SHA-256(salt + n) == challenge hash.
    """
    algorithm  = challenge["algorithm"]
    target     = challenge["challenge"]
    max_number = challenge["maxnumber"]
    salt       = challenge["salt"]
    signature  = challenge["signature"]

    hash_fn = algorithm.lower().replace("-", "")   # "SHA-256" -> "sha256"
    use_sha256_fast_path = hash_fn == "sha256"

    print(f"[2] Solving captcha (up to {max_number:,} iterations)...")
    start = time.time()

    for n in range(max_number + 1):
        candidate = f"{salt}{n}".encode()
        if use_sha256_fast_path:
            digest = hashlib.sha256(candidate).hexdigest()
        else:
            digest = hashlib.new(hash_fn, candidate).hexdigest()
        if digest == target:
            took_ms = int((time.time() - start) * 1000)
            print(f"    Found n={n:,} in {took_ms:,} ms")

            payload_obj = {
                "algorithm": algorithm,
                "challenge": target,
                "number":    n,
                "salt":      salt,
                "signature": signature,
                "took":      took_ms,
            }
            payload_b64 = base64.b64encode(
                json.dumps(payload_obj).encode()
            ).decode()

            return {"payload": payload_b64}

    raise RuntimeError(f"No solution found within {max_number:,} iterations.")


def verify_solution(solution: dict) -> dict:
    """Step 3: POST the solution to API2 for verification."""
    print("[3] Submitting solution...")
    response = requests.post(API2_URL, headers=HEADERS, json=solution)
    response.raise_for_status()
    result = response.json()
    print(f"    Response  : {result}")
    return result


def call_third_api(captcha_token: str, criteria: dict) -> dict:
    """Step 4: Send URL-encoded params (including captchaToken) to API3."""
    print("[4] Calling API3 with URL-encoded captchaToken...")

    payload = dict(criteria)
    payload["captchaToken"] = captcha_token
    encoded_payload = urlencode(payload, safe="")
    print(f"    Encoded   : {encoded_payload}")

    headers = dict(HEADERS)
    headers.pop("Content-Type", None)

    # API3 expects query parameters on GET.
    response = requests.get(f"{API3_URL}?{encoded_payload}", headers=headers)
    try:
        result = response.json()
    except ValueError:
        response.raise_for_status()
        raise RuntimeError(f"API3 returned non-JSON response: {response.text[:500]}")

    # If server replies with a non-JSON HTTP error, propagate it.
    if response.status_code >= 400 and not isinstance(result, dict):
        response.raise_for_status()

    return result


def send_telegram_message(text: str) -> None:
    """Send a Telegram message to the configured user/chat."""
    if not TELEGRAM_BOT_TOKEN:
        print("[Telegram] Skipped: TELEGRAM_BOT_TOKEN is missing.")
        return

    chat_id = TELEGRAM_CHAT_ID or TELEGRAM_USER_ID
    if not chat_id:
        print("[Telegram] Skipped: TELEGRAM_CHAT_ID / TELEGRAM_USER_ID is missing.")
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text[:4096],  # Telegram max message length
        "disable_web_page_preview": True,
        "parse_mode": "HTML",
    }

    try:
        response = requests.post(url, json=payload, timeout=20)
        response.raise_for_status()
        body = response.json()
        if not body.get("ok"):
            raise RuntimeError(f"Telegram API returned ok=false: {body}")
        print("[Telegram] Notification sent.")
    except Exception as exc:
        print(f"[Telegram] Notification failed: {exc}")


def build_telegram_message(api3_result: dict) -> str:
    """Build a playful, formatted Telegram message."""
    compact_json = json.dumps(api3_result, ensure_ascii=False)
    preview = compact_json[:1400]
    if len(compact_json) > len(preview):
        preview += "..."
    preview = html.escape(preview)

    return (
        "🎉 <b>Appointment Scout Report</b>\n"
        "Oooh, something changed and it looks promising!\n\n"
        "<b>Server says</b>\n"
        f"<pre>{preview}</pre>\n"
        "Time to take a peek 👇"
        "https://stadt.muenchen.de/buergerservice/terminvereinbarung.html#/services/10339028/locations/10461"
    )


def has_no_appointment(api3_result: dict) -> bool:
    """Return True when API3 explicitly indicates no availability."""
    errors = api3_result.get("errors", []) if isinstance(api3_result, dict) else []
    return any(e.get("errorCode") == "noAppointmentForThisDay" for e in errors)


def get_default_criteria() -> dict:
    return {
        "startDate": START_DATE,
        "endDate": END_DATE,
        "officeId": OFFICE_ID,
        "serviceId": SERVICE_ID,
        "serviceCount": SERVICE_COUNT,
    }


def build_criteria_from_input(raw: dict | None) -> dict:
    criteria = get_default_criteria()
    if not raw:
        return criteria

    for key in ("startDate", "endDate", "officeId", "serviceId", "serviceCount"):
        if key in raw and raw[key] is not None:
            criteria[key] = raw[key]

    return criteria


def run_check(criteria: dict | None = None) -> dict:
    """Run the full appointment check flow and return a structured result."""
    active_criteria = build_criteria_from_input(criteria)

    challenge = fetch_challenge()
    solution  = solve_captcha(challenge)
    result    = verify_solution(solution)

    token = result.get("token")
    if not token:
        raise RuntimeError(f"API2 response has no token: {result}")

    api3_result = call_third_api(token, active_criteria)
    no_appointment = has_no_appointment(api3_result)

    telegram_sent = False
    if no_appointment:
        print("\nNo appointments found for the current criteria.")
        print(
            "    "
            f"startDate={active_criteria['startDate']}, "
            f"endDate={active_criteria['endDate']}, "
            f"officeId={active_criteria['officeId']}, "
            f"serviceId={active_criteria['serviceId']}"
        )
        print("    API3 response:", api3_result)
    else:
        telegram_text = build_telegram_message(api3_result)
        send_telegram_message(telegram_text)
        telegram_sent = True
        print("\n✓ Done.", api3_result)

    return {
        "ok": True,
        "noAppointment": no_appointment,
        "telegramSent": telegram_sent,
        "criteria": active_criteria,
        "api3Result": api3_result,
    }


@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "asbh-checker"}), 200


@app.post("/check")
def check():
    """
    Trigger one appointment check run.
    Optional JSON body can override default criteria:
    {
      "startDate": "YYYY-MM-DD",
      "endDate": "YYYY-MM-DD",
      "officeId": 10461,
      "serviceId": 10339028,
      "serviceCount": 1
    }
    """
    body = request.get_json(silent=True) or {}
    try:
        result = run_check(criteria=body)
        return jsonify(result), 200
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


def main():
    result = run_check()
    print("\nRun summary:", json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    if os.getenv("RUN_FLASK", "0") == "1":
        port = int(os.getenv("PORT", "8080"))
        app.run(host="0.0.0.0", port=port)
    else:
        main()
