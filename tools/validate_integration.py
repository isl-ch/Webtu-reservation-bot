"""Read-only account, catering and restaurant validation; never reserves meals.

Run: python -m tools.validate_integration [--adb-relay]
"""

import argparse
import asyncio
from pathlib import Path
import shlex
import sys
import tempfile

import httpx

from config import Settings
from webetu.client import WebEtuClient, WebEtuError


class AdbRelayTransport(httpx.AsyncBaseTransport):
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        # Use the phone's network only, preserving the signed request bytes.
        with tempfile.TemporaryDirectory(prefix="webetu-validation-") as directory:
            output = Path(directory) / "response"
            args = ["/system/bin/curl", "-sS", "--connect-timeout", "10",
                    "--max-time", "25", "-X", request.method]
            for name, value in request.headers.items():
                if name.lower() not in {"host", "content-length", "accept-encoding"}:
                    args.extend(["-H", f"{name}: {value}"])
            if request.content:
                args.extend(["--data-binary", request.content.decode("utf-8")])
            args.extend(["-D", "-", "-w", "\n%{http_code}", str(request.url)])
            process = await asyncio.create_subprocess_exec(
                sys.executable, "tools/adb_request.py", "--output", str(output),
                "shell", shlex.join(args),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            await process.communicate()
            if process.returncode or not output.exists():
                raise httpx.ConnectError("ADB relay unavailable", request=request)
            raw = output.read_bytes()
            body, _, status = raw.rpartition(b"\n")
            if not status.isdigit():
                raise httpx.ConnectError("Phone returned no HTTP status", request=request)
            # Preserve Date for clock calibration without printing cookies.
            headers = {}
            while body.startswith(b"HTTP/"):
                block, separator, remaining = body.partition(b"\r\n\r\n")
                if not separator:
                    raise httpx.ConnectError("Invalid response headers from phone", request=request)
                body = remaining
                for line in block.decode("utf-8", errors="replace").splitlines()[1:]:
                    name, separator, value = line.partition(":")
                    if separator and name.lower() in {"date", "content-type"}:
                        headers[name.lower()] = value.strip()
            return httpx.Response(int(status), content=body, headers=headers, request=request)


async def validate(use_relay: bool) -> int:
    settings = Settings.load()
    client = WebEtuClient(settings, transport=AdbRelayTransport() if use_relay else None)
    try:
        await client.authenticate()
        print("WebEtu and ONOU authentication: OK")
        catalog = client.restaurant_catalog
        print("Student restaurant catalogue populated at login: " + str(catalog is not None))
        restaurants = await client.restaurants()
        print(f"Available restaurants: {len(restaurants)}")
        from webetu.models import Meal
        for meal in Meal:
            print(f"{meal.value}: {len(catalog.for_meal(meal))} restaurants")
        for restaurant in restaurants:
            print(restaurant.name)
        print("Reservation dates: " + ", ".join(d.isoformat() for d in await client.eligible_dates()))
        print("No reservation submitted.")
        return 0
    except WebEtuError as exc:
        print(f"Validation failed: {exc}")
        return 1
    finally:
        await client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb-relay", action="store_true")
    options = parser.parse_args()
    raise SystemExit(asyncio.run(validate(options.adb_relay)))
