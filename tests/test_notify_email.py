"""Tests for the e-mail slate ping (offline: message build + unconfigured path)."""
from __future__ import annotations

from stringtheory import notify_email


def test_build_message_sets_headers_and_body():
    msg = notify_email.build_message("Subj", "the slate", "to@x.com", "from@x.com")
    assert msg["Subject"] == "Subj"
    assert msg["To"] == "to@x.com"
    assert msg["From"] == "from@x.com"
    assert msg.get_content().strip() == "the slate"


def test_send_without_config_hands_text_back(monkeypatch):
    for var in ("SMTP_USER", "SMTP_PASS"):
        monkeypatch.delenv(var, raising=False)
    status = notify_email.send("Subj", "body")
    assert status["delivered"] is False
    assert status["via"] == "unconfigured"
    assert status["text"] == "body"


def test_configured_reflects_env(monkeypatch):
    monkeypatch.setenv("SMTP_USER", "u")
    monkeypatch.setenv("SMTP_PASS", "p")
    assert notify_email.configured() is True
    monkeypatch.delenv("SMTP_PASS")
    assert notify_email.configured() is False
