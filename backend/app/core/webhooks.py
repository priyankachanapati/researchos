"""Svix webhook signature verification (the scheme Clerk uses for webhooks).

Signed content is ``{svix-id}.{svix-timestamp}.{raw body}``, HMAC-SHA256 with the
base64-decoded part of the ``whsec_`` secret. ``svix-signature`` holds one or more
space-separated ``v1,<base64>`` signatures (several during secret rotation).
Timestamps outside the tolerance window are rejected to stop replays.
"""

import base64
import hashlib
import hmac
import time


class WebhookVerificationError(Exception):
    pass


def verify_svix_signature(
    *,
    secret: str,
    body: bytes,
    msg_id: str | None,
    timestamp: str | None,
    signature_header: str | None,
    tolerance_seconds: int = 300,
    now: float | None = None,
) -> None:
    if not msg_id or not timestamp or not signature_header:
        raise WebhookVerificationError("missing svix headers")
    try:
        ts = int(timestamp)
    except ValueError as exc:
        raise WebhookVerificationError("invalid timestamp") from exc
    current = time.time() if now is None else now
    if abs(current - ts) > tolerance_seconds:
        raise WebhookVerificationError("timestamp outside tolerance")

    raw_secret = secret.removeprefix("whsec_")
    try:
        key = base64.b64decode(raw_secret)
    except ValueError as exc:
        raise WebhookVerificationError("invalid secret") from exc

    signed = msg_id.encode() + b"." + timestamp.encode() + b"." + body
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()

    for candidate in signature_header.split():
        version, _, sig = candidate.partition(",")
        if version == "v1" and hmac.compare_digest(sig, expected):
            return
    raise WebhookVerificationError("no matching signature")
