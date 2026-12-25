#!/usr/bin/env python3
"""Submit one request to tools/adb_relay.py and print or save its output."""

from __future__ import annotations

import argparse
import json
import os
import time
import uuid
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent / ".adb_relay"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("adb_args", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    if not options.adb_args:
        parser.error("ADB arguments are required")
    request_id = uuid.uuid4().hex
    requests = ROOT / "requests"
    responses = ROOT / "responses"
    requests.mkdir(parents=True, exist_ok=True)
    responses.mkdir(parents=True, exist_ok=True)
    request = requests / f"{request_id}.json"
    metadata = responses / f"{request_id}.json"
    payload = responses / f"{request_id}.bin"
    temporary = requests / f".{request_id}.{os.getpid()}.tmp"
    temporary.write_text(json.dumps({"args": options.adb_args}), encoding="utf-8")
    temporary.replace(request)
    deadline = time.monotonic() + 50
    while time.monotonic() < deadline and not metadata.exists():
        time.sleep(0.1)
    if not metadata.exists():
        print("ADB relay timed out", file=os.sys.stderr)
        return 124
    result = json.loads(metadata.read_text(encoding="utf-8"))
    data = payload.read_bytes() if payload.exists() else b""
    if options.output:
        options.output.parent.mkdir(parents=True, exist_ok=True)
        options.output.write_bytes(data)
    else:
        os.sys.stdout.buffer.write(data)
    if result.get("stderr"):
        print(result["stderr"], file=os.sys.stderr, end="")
    metadata.unlink(missing_ok=True)
    payload.unlink(missing_ok=True)
    return int(result.get("returncode", 125))


if __name__ == "__main__":
    raise SystemExit(main())

