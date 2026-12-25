"""Request signing reproduced from the supplied app's ONOU Axios interceptor."""

import hashlib
import hmac
import json
import time
import uuid
from typing import Any


def signed_request(key: str, body: Any = None, *, unix_time: float | None = None) -> tuple[bytes, dict[str, str]]:
    # Sign the exact UTF-8 bytes that are transmitted, matching JSON.stringify.
    content = b"" if body is None else json.dumps(
        body, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    timestamp = str(int(time.time() if unix_time is None else unix_time))
    nonce = str(uuid.uuid4())
    message = timestamp.encode() + b"|" + nonce.encode() + b"|" + content
    signature = hmac.new(key.encode(), message, hashlib.sha256).hexdigest()
    return content, {
        "X-Timestamp": timestamp,
        "X-Nonce": nonce,
        "X-Signature": signature,
        "Content-Type": "application/json",
    }
