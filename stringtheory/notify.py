"""Push a message to Telegram — or hand it back for Oracle to relay.

Two ways to get an alert to Glen's phone:

1. **Direct** — set ``TELEGRAM_BOT_TOKEN`` and ``TELEGRAM_CHAT_ID`` (env vars on
   the Mac, never in git) and this POSTs straight to the Telegram Bot API.
2. **Via Oracle** — set nothing, and ``send`` just returns the text; Oracle
   relays it into the chat it already shares with Glen.

Credentials live only in the environment. Nothing here is logged or committed.
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Optional

API = "https://api.telegram.org"


def configured() -> bool:
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


def send(text: str, *, token: Optional[str] = None, chat_id: Optional[str] = None,
         parse_mode: str = "Markdown") -> dict:
    """Send ``text`` to Telegram if configured; else return it for Oracle to relay.

    Returns a small status dict: ``{"delivered": bool, "text": ..., "via": ...}``.
    Never raises on a missing config — a no-network run just hands the text back.
    """
    token = token or os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat_id):
        return {"delivered": False, "via": "relay", "text": text}

    url = f"{API}/bot{token}/sendMessage"
    payload = urllib.parse.urlencode({
        "chat_id": chat_id, "text": text, "parse_mode": parse_mode,
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    req = urllib.request.Request(url, data=payload)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:   # nosec - user-run
            ok = json.loads(resp.read().decode("utf-8")).get("ok", False)
        return {"delivered": bool(ok), "via": "telegram", "text": text}
    except Exception as exc:  # noqa: BLE001 - surface, don't crash the loop
        return {"delivered": False, "via": "error", "text": text, "error": str(exc)}
