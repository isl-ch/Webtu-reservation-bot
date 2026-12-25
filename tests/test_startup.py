import asyncio
from unittest.mock import AsyncMock, MagicMock

import main
from tests.test_client import settings
from tools.install_startup import render_service
from tools.install_startup import PROJECT


def test_boot_service_is_enabled_at_actual_boot_and_runs_twenty_minutes():
    unit = render_service()
    assert "WantedBy=multi-user.target" in unit
    assert "--run-for-minutes 20" in unit
    assert "RuntimeMaxSec=20min" in unit
    assert "Restart=no" in unit
    assert "User=root" not in unit
    assert f"WorkingDirectory={PROJECT}\n" in unit
    assert 'WorkingDirectory="' not in unit
    assert f'ExecStart="{PROJECT}/.venv/bin/python"' in unit


def test_runtime_checks_reminder_and_stops_polling_after_twenty_minutes(monkeypatch):
    async def run():
        started = asyncio.Event()
        stopped = asyncio.Event()
        bot = MagicMock()
        bot.session.close = AsyncMock()
        dispatcher = MagicMock()

        async def polling(*args, **kwargs):
            started.set()
            await stopped.wait()

        async def stop():
            stopped.set()

        async def clock(delay):
            assert delay == 20 * 60
            await started.wait()

        dispatcher.start_polling = AsyncMock(side_effect=polling)
        dispatcher.stop_polling = AsyncMock(side_effect=stop)
        db = MagicMock()
        db.initialize = AsyncMock()
        client = MagicMock()
        client.close = AsyncMock()
        scheduler = MagicMock()
        scheduler.check_due = AsyncMock()
        monkeypatch.setattr(main, "Bot", MagicMock(return_value=bot))
        monkeypatch.setattr(main, "Dispatcher", MagicMock(return_value=dispatcher))
        monkeypatch.setattr(main, "Database", MagicMock(return_value=db))
        monkeypatch.setattr(main, "WebEtuClient", MagicMock(return_value=client))
        monkeypatch.setattr(main, "ReminderScheduler", MagicMock(return_value=scheduler))
        monkeypatch.setattr(main.asyncio, "sleep", clock)
        await main.run_bot(settings(), run_minutes=20)
        scheduler.check_due.assert_awaited_once()
        dispatcher.stop_polling.assert_awaited_once()
        scheduler.stop.assert_called_once()
        client.close.assert_awaited_once()
        bot.session.close.assert_awaited_once()

    asyncio.run(run())
