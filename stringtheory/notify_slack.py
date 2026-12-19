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


def mention_prefix(mention_user_id: Optional[str] = None) -> str:
    """Return ``"<@ID> "`` for the configured Slack user, or ``""``.

    Slack pushes @mentions to the phone aggressively but is conservative about
    plain app/webhook posts in a channel (they often never reach mobile, even
    with 'All new posts' on). Prefixing every alert with the user's mention is
    what makes each bet actually buzz the pocket. Set ``SLACK_MENTION_USER_ID``
    (e.g. ``U0CTPNXH58X``) in the environment to turn it on.
    """
    uid = (mention_user_id or os.environ.get("SLACK_MENTION_USER_ID") or "").strip()
    if not uid:
        return ""
    # Already in <@...> form? use as-is; else wrap a bare member id.
    token = uid if uid.startswith("<@") else f"<@{uid}>"
    return f"{token} "


def send(
    text: str,
    *,
    webhook_url: Optional[str] = None,
    mention: Optional[bool] = None,
    mention_user_id: Optional[str] = None,
) -> dict:
    """POST ``text`` to the Slack incoming webhook if configured.

    Returns a small status dict ``{"delivered": bool, "via": ..., "text": ...}``.
    Never raises on a missing URL or a network hiccup — a notification must not
    be able to sink the pipeline that fires real bets.

    ``mention`` controls the @mention prefix that forces a mobile push:
    ``None`` (default) adds it whenever ``SLACK_MENTION_USER_ID`` is set,
    ``True`` forces it, ``False`` suppresses it. The prefix is skipped if the
    text already contains the mention, so callers can't double it up.
    """
    webhook_url = webhook_url or os.environ.get("SLACK_WEBHOOK_URL")
    if not webhook_url:
        return {"delivered": False, "via": "relay", "text": text}

    if mention is not False:
        prefix = mention_prefix(mention_user_id)
        if prefix and prefix.strip() not in text:
            text = prefix + text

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
