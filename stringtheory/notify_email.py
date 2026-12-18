"""E-mail the one daily 'here's today's slate' ping — no new app, no Telegram.

Betfair's own alerts cover Glen once a bet fires; the only gap the machine needs
to fill is the initial moment the Scout publishes the day's selections. E-mail is
the lightest way to cover it: a single message to his inbox, or nothing at all
(the Google Sheet is the real output).

Config via environment variables on the Mac (never in git), mirroring notify.py:

    SMTP_HOST   (default smtp.gmail.com)
    SMTP_PORT   (default 587, STARTTLS)
    SMTP_USER   the sending account
    SMTP_PASS   an app password (for Gmail, a 16-char App Password, NOT the login)
    NOTIFY_EMAIL_TO    where to send (default: SMTP_USER)
    NOTIFY_EMAIL_FROM  from address (default: SMTP_USER)

Pure stdlib (smtplib + email), so nothing to install. Never raises — a missing
config or a dead connection just hands back a status dict, so the daily run can't
be brought down by the notifier.
"""
from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from typing import Optional


def configured() -> bool:
    return bool(os.environ.get("SMTP_USER") and os.environ.get("SMTP_PASS"))


def build_message(subject: str, body: str, to_addr: str,
                  from_addr: str) -> EmailMessage:
    """Build a plain-text e-mail (pure — the testable core)."""
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg.set_content(body)
    return msg


def send(subject: str, body: str, *, host: Optional[str] = None,
         port: Optional[int] = None, user: Optional[str] = None,
         password: Optional[str] = None, to_addr: Optional[str] = None,
         from_addr: Optional[str] = None) -> dict:
    """Send the slate by e-mail if configured; else hand the text back.

    Returns ``{"delivered": bool, "via": ..., "text": ...}`` and never raises.
    """
    user = user or os.environ.get("SMTP_USER")
    password = password or os.environ.get("SMTP_PASS")
    if not (user and password):
        return {"delivered": False, "via": "unconfigured", "text": body}

    host = host or os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = port or int(os.environ.get("SMTP_PORT", "587"))
    to_addr = to_addr or os.environ.get("NOTIFY_EMAIL_TO") or user
    from_addr = from_addr or os.environ.get("NOTIFY_EMAIL_FROM") or user

    msg = build_message(subject, body, to_addr, from_addr)
    try:
        with smtplib.SMTP(host, port, timeout=20) as server:   # nosec - user-run
            server.starttls()
            server.login(user, password)
            server.send_message(msg)
        return {"delivered": True, "via": "email", "text": body}
    except Exception as exc:  # noqa: BLE001 - surface, don't crash the daily run
        return {"delivered": False, "via": "error", "text": body, "error": str(exc)}
