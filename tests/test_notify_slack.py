"""Tests for the Slack 'bets are live' ping (offline: message build + guards)."""
from __future__ import annotations

from stringtheory import bfbm, notify_slack


def _tip(event, market, selection):
    t = bfbm.make_tip("STRING", event, "O0.5")  # placeholder, fields set below
    t.event_name = event
    t.market_type = market
    t.selection_name = selection
    return t


def test_configured_reflects_env(monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/x")
    assert notify_slack.configured() is True
    monkeypatch.delenv("SLACK_WEBHOOK_URL")
    assert notify_slack.configured() is False


def test_send_without_config_hands_text_back(monkeypatch):
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    status = notify_slack.send("hello")
    assert status["delivered"] is False
    assert status["via"] == "relay"
    assert status["text"] == "hello"


def test_format_armed_lists_each_bet():
    tips = [
        _tip("Defence Force FC v Club Sando", "MATCH_ODDS", "Defence Force FC"),
        _tip("Defence Force FC v Club Sando", "OVER_UNDER_05", "Over 0.5 Goals"),
    ]
    msg = notify_slack.format_armed(tips, date="2026-12-19")
    assert "2 bet(s) armed for 2026-12-19" in msg
    assert "Defence Force FC v Club Sando — MATCH_ODDS: *Defence Force FC*" in msg
    assert "OVER_UNDER_05: *Over 0.5 Goals*" in msg


def test_format_armed_handles_empty():
    msg = notify_slack.format_armed([], date="2026-12-19")
    assert "no bets armed" in msg


def test_mention_prefix_from_env(monkeypatch):
    monkeypatch.setenv("SLACK_MENTION_USER_ID", "U0CTPNXH58X")
    assert notify_slack.mention_prefix() == "<@U0CTPNXH58X> "
    monkeypatch.delenv("SLACK_MENTION_USER_ID")
    assert notify_slack.mention_prefix() == ""


def test_mention_prefix_accepts_wrapped_form(monkeypatch):
    monkeypatch.setenv("SLACK_MENTION_USER_ID", "<@U0CTPNXH58X>")
    assert notify_slack.mention_prefix() == "<@U0CTPNXH58X> "


def test_send_prepends_mention_when_configured(monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/x")
    monkeypatch.setenv("SLACK_MENTION_USER_ID", "U0CTPNXH58X")
    captured = {}

    def fake_urlopen(req, timeout=0):  # noqa: ANN001
        captured["body"] = req.data.decode("utf-8")

        class _Resp:
            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

            def read(self_):
                return b"ok"

        return _Resp()

    monkeypatch.setattr(notify_slack.urllib.request, "urlopen", fake_urlopen)
    status = notify_slack.send("bet matched")
    assert status["delivered"] is True
    assert "<@U0CTPNXH58X> bet matched" in captured["body"]
    assert status["text"].startswith("<@U0CTPNXH58X> ")


def test_send_does_not_double_mention(monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/x")
    monkeypatch.setenv("SLACK_MENTION_USER_ID", "U0CTPNXH58X")

    def fake_urlopen(req, timeout=0):  # noqa: ANN001
        class _Resp:
            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

            def read(self_):
                return b"ok"

        return _Resp()

    monkeypatch.setattr(notify_slack.urllib.request, "urlopen", fake_urlopen)
    status = notify_slack.send("<@U0CTPNXH58X> already mentioned")
    assert status["text"].count("<@U0CTPNXH58X>") == 1


def test_send_mention_false_suppresses(monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/x")
    monkeypatch.setenv("SLACK_MENTION_USER_ID", "U0CTPNXH58X")

    def fake_urlopen(req, timeout=0):  # noqa: ANN001
        class _Resp:
            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

            def read(self_):
                return b"ok"

        return _Resp()

    monkeypatch.setattr(notify_slack.urllib.request, "urlopen", fake_urlopen)
    status = notify_slack.send("no ping please", mention=False)
    assert status["text"] == "no ping please"
