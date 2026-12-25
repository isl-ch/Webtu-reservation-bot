import io
from unittest.mock import patch

from dotenv import dotenv_values

from tools.setup_server import configure, render_env
from tools.install_startup import render_service


def test_env_roundtrip_preserves_secret_characters_without_interpolation():
    values = {"TELEGRAM_BOT_TOKEN": "123:a'\\quoted${not_interpolated}",
              "TIMEZONE": "Africa/Algiers", "WEBETU_ONOU_SIGNING_KEY": "key with spaces"}
    assert dotenv_values(stream=io.StringIO(render_env(values).decode()), interpolate=False) == values


def test_setup_collects_config_without_requesting_webetu_password():
    answers = ["test-configured-key", "123456:" + "a" * 32, "42", "secure-bot-password", "secure-bot-password",
               "Africa/Algiers", "20"]
    with patch("tools.setup_server.ask", side_effect=answers) as prompt, patch(
        "tools.setup_server.yes_no", side_effect=[False, True]
    ):
        config = configure({"WEBETU_ONOU_SIGNING_KEY": "test-configured-key"})
    assert config["AUTHORIZED_TELEGRAM_USER_ID"] == "42"
    assert config["BOT_RUN_MINUTES"] == "20"
    assert config["WEBETU_DRY_RUN"] == "true"
    assert "WEBETU_PASSWORD" not in config
    assert "WEBETU_USERNAME" not in config
    assert "secure-bot-password" not in config["BOT_ACCESS_PASSWORD_HASH"]
    assert config["WEBETU_ONOU_SIGNING_KEY"] == "test-configured-key"
    assert prompt.call_args_list[0].kwargs["secret"] is True
    assert "README" in prompt.call_args_list[0].args[0]


def test_missing_integration_key_is_requested_privately_without_guessing_it(monkeypatch, capsys):
    monkeypatch.delenv("WEBETU_ONOU_SIGNING_KEY", raising=False)
    answers = ["", "bad\nkey", "test-authorized-key", "123456:" + "a" * 32, "42",
               "secure-bot-password", "secure-bot-password", "Africa/Algiers", "20"]
    with patch("tools.setup_server.ask", side_effect=answers) as prompt, patch(
        "tools.setup_server.yes_no", side_effect=[False, True]
    ):
        config = configure({})
    assert config["WEBETU_ONOU_SIGNING_KEY"] == "test-authorized-key"
    assert all(call.kwargs["secret"] for call in prompt.call_args_list[:3])
    output = capsys.readouterr().out
    assert "https://github.com/isl-ch/Webtu-reservation-bot" in output
    assert "test-authorized-key" not in output


def test_service_respects_setup_timezone_and_continuous_or_timed_runtime():
    timed = render_service(run_minutes=30, timezone="Africa/Algiers")
    assert "--run-for-minutes 30" in timed
    assert "RuntimeMaxSec=30min" in timed
    continuous = render_service(run_minutes=0, timezone="Africa/Algiers")
    assert "RuntimeMaxSec=" not in continuous
    assert "Restart=on-failure" in continuous
    assert "Environment=TZ=Africa/Algiers" in continuous
