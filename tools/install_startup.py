"""Preview, or install with sudo, the 20-minute system boot service."""

import argparse
import os
from pathlib import Path
import pwd
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo


PROJECT = Path(__file__).resolve().parent.parent
SERVICE_NAME = "webetu-bot.service"
SERVICE_PATH = Path("/etc/systemd/system") / SERVICE_NAME
MARKER = "# Managed by WebEtu tools/install_startup.py"


def quoted(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def render_service(project: Path = PROJECT, run_minutes: int = 20,
                   timezone: str = "Africa/Algiers") -> str:
    if run_minutes < 0:
        raise ValueError("Runtime must be zero (continuous) or positive")
    ZoneInfo(timezone)
    if not project.is_absolute() or any(c in str(project) for c in "\r\n"):
        raise ValueError("The service project must be an absolute, single-line path")
    owner = pwd.getpwuid(project.stat().st_uid)
    if owner.pw_uid == 0:
        raise RuntimeError("The project must belong to the normal user who will run the bot")
    python = project / ".venv/bin/python"
    if not python.exists():
        raise RuntimeError("Create the project's .venv and install requirements first")
    # WorkingDirectory takes a path directly; ExecStart parses quoted arguments.
    working_directory = str(project).replace("\\", "\\\\").replace("%", "%%")
    runtime_limit = f"RuntimeMaxSec={run_minutes}min\n" if run_minutes else ""
    return f"""{MARKER}
[Unit]
Description=WebEtu Telegram meal reservation bot
Wants=network-online.target
After=network-online.target time-sync.target

[Service]
Type=exec
User={owner.pw_name}
WorkingDirectory={working_directory}
ExecStart={quoted(str(python))} {quoted(str(project / 'main.py'))} --run-for-minutes {run_minutes}
Restart={'no' if run_minutes else 'on-failure'}
RestartSec=15
{runtime_limit}TimeoutStopSec=150
KillMode=mixed
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
Environment=PYTHONUNBUFFERED=1
Environment=TZ={timezone}
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--check", action="store_true", help="Validate the generated unit without installing")
    parser.add_argument("--minutes", type=int, default=20, help="Runtime per boot; 0 runs continuously")
    parser.add_argument("--timezone", default="Africa/Algiers")
    options = parser.parse_args()
    try:
        unit = render_service(run_minutes=options.minutes, timezone=options.timezone)
    except (ValueError, KeyError) as exc:
        parser.error(str(exc))
    if not options.install and not options.check:
        print(unit)
        return
    if options.install and os.geteuid() != 0:
        parser.error("Installation requires: sudo python3 tools/install_startup.py --install")
    # Check the staged unit before touching the installed service or enabling it.
    with tempfile.TemporaryDirectory(prefix="webetu-service-check-") as directory:
        staged = Path(directory) / SERVICE_NAME
        staged.write_text(unit)
        result = subprocess.run(
            ["systemd-analyze", "verify", "--man=no", str(staged)],
            capture_output=True, text=True,
        )
        if result.returncode:
            print("Service validation failed; the installed unit was not changed.", file=sys.stderr)
            print(result.stderr.strip(), file=sys.stderr)
            raise SystemExit(1)
    if not options.install:
        print("Service validation passed.")
        return
    if SERVICE_PATH.exists() and MARKER not in SERVICE_PATH.read_text():
        parser.error(f"Refusing to replace an unmanaged service: {SERVICE_PATH}")
    # Write only the one managed service, atomically, without placing secrets
    # in its contents. .env is read by the unprivileged bot process.
    descriptor, temporary = tempfile.mkstemp(prefix=".webetu-bot-", dir=SERVICE_PATH.parent)
    try:
        with os.fdopen(descriptor, "w") as file:
            file.write(unit)
        os.chmod(temporary, 0o644)
        os.replace(temporary, SERVICE_PATH)
    finally:
        Path(temporary).unlink(missing_ok=True)
    try:
        subprocess.run(["systemctl", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "enable", SERVICE_NAME], check=True)
        subprocess.run(["systemctl", "reset-failed", SERVICE_NAME], check=False)
        subprocess.run(["systemctl", "restart", SERVICE_NAME], check=True)
    except subprocess.CalledProcessError:
        print("The service was installed, but systemd could not start it. Inspect:", file=sys.stderr)
        print(f"  systemctl status {SERVICE_NAME} --no-pager", file=sys.stderr)
        print(f"  journalctl -u {SERVICE_NAME} -n 40 --no-pager", file=sys.stderr)
        raise SystemExit(1) from None
    duration = f"{options.minutes} minutes at each PC boot" if options.minutes else "continuously, starting at PC boot"
    print(f"Installed and started. The bot will run for {duration}.")


if __name__ == "__main__":
    main()
