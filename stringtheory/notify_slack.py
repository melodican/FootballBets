"""Post a message to Slack via an incoming-webhook URL.

One way in: set ``SLACK_WEBHOOK_URL`` in the environment on the Mac (never in
git). When it's set, :func:`send` POSTs the text to the channel that webhook
targets; when it isn't, :func:`send` just hands the text back so nothing breaks.

The webhook URL is a secret (anyone with it can post to the channel), so it
lives only in the environment — nothing here is logged or committed.
"""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Optional, Sequence


def configured() -> bool:
    return bool(os.environ.get("SLACK_WEBHOOK_URL"))


def send(text: str, *, webhook_url: Optional[str] = None) -> dict:
    """POST ``text`` to the Slack incoming webhook if configured.

    Returns a small status dict ``{"delivered": bool, "via": ..., "text": ...}``.
    Never raises on a missing URL or a network hiccup — a notification must not
    be able to sink the pipeline that fires real bets.
    """
    webhook_url = webhook_url or os.environ.get("SLACK_WEBHOOK_URL")
    if not webhook_url:
        return {"delivered": False, "via": "relay", "text": text}

    payload = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # nosec - user-run
            body = resp.read().decode("utf-8").strip()
        return {"delivered": body == "ok", "via": "slack", "text": text}
    except Exception as exc:  # noqa: BLE001 - surface, never crash the run
        return {"delivered": False, "via": "error", "text": text, "error": str(exc)}


def format_armed(tips: Sequence, *, date: Optional[str] = None) -> str:
    """Build the 'bets are live' Slack message from the fireable tips.

    One line per tip — the game, the market and the selection we backed — so the
    moment the Scout publishes, Glen sees exactly what BFBM is about to fire on.
    """
    when = f" for {date}" if date else ""
    if not tips:
        return f":warning: *STRING* — no bets armed{when} (nothing resolved to fire)."

    lines = [f":dart: *STRING — {len(tips)} bet(s) armed{when}*"]
    for t in tips:
        event = getattr(t, "event_name", "") or "?"
        market = getattr(t, "market_type", "") or ""
        selection = getattr(t, "selection_name", "") or market
        lines.append(f"• {event} — {market}: *{selection}*")
    return "\n".join(lines)
