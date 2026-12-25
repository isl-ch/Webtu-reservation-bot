#!/usr/bin/env python3
"""Host-side filesystem relay for sandboxed ADB clients.

Run this outside the sandbox. Requests and responses are exchanged as files;
host shell evaluation is never used.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent / ".adb_relay"
REQUESTS = ROOT / "requests"
RESPONSES = ROOT / "responses"
ALLOWED = {"devices", "get-state", "wait-for-device", "shell", "exec-out", "logcat", "pull"}
BLOCKED_FRAGMENTS = {"reboot", "uninstall", "install", "pm clear", "rm -", "wipe", "factory_reset"}


def process(path: Path) -> None:
    response_meta = RESPONSES / f"{path.stem}.json"
    response_data = RESPONSES / f"{path.stem}.bin"
    try:
        request = json.loads(path.read_text(encoding="utf-8"))
        args = request.get("args")
        if not isinstance(args, list) or not args or not all(isinstance(x, str) for x in args):
            raise ValueError("args must be a non-empty string array")
        if args[0] not in ALLOWED:
            raise ValueError(f"ADB command not allowed: {args[0]}")
        flattened = " ".join(args).lower()
        if any(fragment in flattened for fragment in BLOCKED_FRAGMENTS):
            raise ValueError("potentially destructive ADB command rejected")
        completed = subprocess.run(
            ["adb", *args], capture_output=True, timeout=45, check=False
        )
        response_data.write_bytes(completed.stdout)
        response_meta.write_text(json.dumps({
            "returncode": completed.returncode,
            "stderr": completed.stderr.decode("utf-8", errors="replace"),
        }), encoding="utf-8")
    except Exception as exc:
        response_data.write_bytes(b"")
        response_meta.write_text(json.dumps({"returncode": 125, "stderr": str(exc)}), encoding="utf-8")
    finally:
        path.unlink(missing_ok=True)


def main() -> None:
    REQUESTS.mkdir(parents=True, exist_ok=True)
    RESPONSES.mkdir(parents=True, exist_ok=True)
    print(f"ADB filesystem relay ready: {ROOT}", flush=True)
    try:
        while True:
            for path in sorted(REQUESTS.glob("*.json")):
                process(path)
            time.sleep(0.15)
    except KeyboardInterrupt:
        print("ADB filesystem relay stopped", flush=True)


if __name__ == "__main__":
    main()

