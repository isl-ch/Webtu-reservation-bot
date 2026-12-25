import hashlib
import hmac
from unittest.mock import patch

from webetu.signing import signed_request


def test_signs_exact_utf8_body_and_fresh_nonce() -> None:
    with patch("webetu.signing.time.time", return_value=1700000000), patch(
        "webetu.signing.uuid.uuid4", return_value="nonce-1"
    ):
        content, headers = signed_request("test-key", {"name": "مطعم", "details": ["one"]})
    assert content == '{"name":"مطعم","details":["one"]}'.encode()
    expected = hmac.new(
        b"test-key", b"1700000000|nonce-1|" + content, hashlib.sha256
    ).hexdigest()
    assert headers["X-Signature"] == expected
    assert headers["X-Timestamp"] == "1700000000"
    assert headers["X-Nonce"] == "nonce-1"


def test_get_signs_empty_body() -> None:
    content, headers = signed_request("test-key")
    assert content == b""
    assert headers["X-Signature"] == hmac.new(
        b"test-key", f'{headers["X-Timestamp"]}|{headers["X-Nonce"]}|'.encode(),
        hashlib.sha256,
    ).hexdigest()
