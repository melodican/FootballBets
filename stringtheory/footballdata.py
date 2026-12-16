"""football-data.org (v4) client + normaliser into the shortlist model.

A free, legitimate alternative to API-Football for the major leagues. The free
tier covers 12 competitions including the English top two and the big-five
European leagues, with league tables (position, played, goals, form) — exactly
what the Top-vs-Whipping-Boys scorer needs — at 10 requests/minute, no card.

Auth: the token is read from the ``FOOTBALL_DATA_TOKEN`` environment variable
and sent as the ``X-Auth-Token`` header. Get one free at football-data.org.

Coverage note: this carries only the leagues on football-data's free tier (see
FREE_COMPETITIONS). Glen's smaller leagues (Nordics, Swiss, Belgian, Scottish,
J1, English Leagues One/Two) are not on it — those stay on manual mode, or move
to API-Football Pro later. The normaliser (``_fixture_from_match``) is pure and
unit-tested, so it is correct before a token ever exists.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, Iterable, List, Optional

try:  # local time for kickoff display; falls back to UTC if unavailable
    from zoneinfo import ZoneInfo
    _LONDON = ZoneInfo("Europe/London")
except Exception:  # pragma: no cover
    _LONDON = None

from datetime import datetime, timezone

from .shortlist import Fixture, TeamForm

BASE = "https://api.football-data.org/v4"

# Glen's leagues that exist on football-data.org's FREE tier -> competition code.
# Codes are football-data's own (PL, ELC, ...). The rest of his book is not on
# the free tier and is served by manual mode (or API-Football Pro).
FREE_COMPETITIONS: Dict[str, str] = {
    "Premier League": "PL",     # England
    "Championship":    "ELC",   # England
    "La Liga":         "PD",    # Spain (Primera Division)
    "Serie A":         "SA",    # Italy
    "Bundesliga":      "BL1",   # Germany
    "Ligue 1":         "FL1",   # France
    "Eredivisie":      "DED",   # Netherlands
    "Primeira Liga":   "PPL",   # Portugal
}
DEFAULT_CODES = tuple(FREE_COMPETITIONS.values())


class Client:
    """Minimal football-data.org v4 client with 429 (rate-limit) backoff."""

    def __init__(self, token: Optional[str] = None):
        self.token = token if token is not None else os.environ.get("FOOTBALL_DATA_TOKEN")

    def fetch(self, path: str, params: Optional[dict] = None, *, retries: int = 3) -> dict:
        url = BASE + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"X-Auth-Token": self.token or ""})
        for attempt in range(retries):
            try:
                with urllib.request.urlopen(req, timeout=25) as r:
                    return json.load(r)
            except urllib.error.HTTPError as exc:
                # Free tier allows 10 req/min; on 429 wait and retry.
                if exc.code == 429 and attempt < retries - 1:
                    wait = int(exc.headers.get("X-RequestCounter-Reset", "6")) or 6
                    time.sleep(min(wait, 60))
                    continue
                raise
        return {}

    def standings(self, code: str) -> List[dict]:
        """Return the TOTAL table rows for a competition code, or []."""
        data = self.fetch(f"/competitions/{code}/standings")
        for group in data.get("standings", []):
            if group.get("type") == "TOTAL":
                return group.get("table", [])
        # some competitions only return one group
        groups = data.get("standings", [])
        return groups[0].get("table", []) if groups else []

    def matches(self, date: str, codes: Iterable[str]) -> List[dict]:
        """Matches on a single day across the given competition codes."""
        data = self.fetch("/matches", {"dateFrom": date, "dateTo": date,
                                        "competitions": ",".join(codes)})
        return data.get("matches", [])


# --- pure normalisers (unit-tested; no network) ---------------------------

def _kickoff(utc_date: str) -> str:
    """ISO UTC -> local 'HH:MM' (Europe/London), falling back to UTC."""
    if not utc_date:
        return ""
    try:
        dt = datetime.fromisoformat(utc_date.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if _LONDON is not None:
            dt = dt.astimezone(_LONDON)
        return dt.strftime("%H:%M")
    except Exception:
        return utc_date[11:16] if len(utc_date) >= 16 else ""


def _team_from_row(row: dict) -> TeamForm:
    """Build a TeamForm from a standings table row."""
    team = row.get("team", {})
    # football-data form is like "W,W,D,L,W" (commas); our model wants "WWDLW".
    form = (row.get("form") or "").replace(",", "").replace(" ", "")
    return TeamForm(
        name=team.get("shortName") or team.get("name", "?"),
        rank=row.get("position"),
        points=row.get("points"),
        played=row.get("playedGames", 0) or 0,
        goals_for=row.get("goalsFor", 0) or 0,
        goals_against=row.get("goalsAgainst", 0) or 0,
        form=form,
    )


def _fixture_from_match(match: dict, tables: Dict[str, List[dict]]) -> Fixture:
    """Build a Fixture from a match + the standings tables keyed by comp code."""
    comp = match.get("competition", {})
    code = comp.get("code", "")
    rows = tables.get(code, [])
    by_id = {r.get("team", {}).get("id"): r for r in rows}
    league_size = len(rows) or 20

    def side(team: dict) -> TeamForm:
        row = by_id.get(team.get("id"))
        if row:
            return _team_from_row(row)
        # No table row (e.g. promoted side missing) -> name only, scorer skips it.
        return TeamForm(name=team.get("shortName") or team.get("name", "?"))

    return Fixture(
        league_name=comp.get("name", "?"),
        country=(match.get("area", {}) or {}).get("name", "?"),
        competition_type="league",
        home=side(match.get("homeTeam", {})),
        away=side(match.get("awayTeam", {})),
        kickoff=_kickoff(match.get("utcDate", "")),
        league_size=league_size,
        fixture_id=match.get("id"),
    )


def normalise(matches: List[dict], tables: Dict[str, List[dict]]) -> List[Fixture]:
    return [_fixture_from_match(m, tables) for m in matches]


# --- live path -------------------------------------------------------------

def fixtures_for_date(date: str, client: Optional[Client] = None,
                      codes: Optional[Iterable[str]] = None) -> List[Fixture]:
    """Fetch the day's fixtures + tables for the free-tier leagues.

    Cost: 1 matches request + 1 standings request per competition in play that
    day (<= 8) — well within the free 10 requests/minute, with 429 backoff.
    """
    client = client or Client()
    if not client.token:
        # Tokenless requests return 200 with empty data, which would look like
        # "no games today". Fail loudly so callers fall back to the sample/manual.
        raise RuntimeError("FOOTBALL_DATA_TOKEN not set — get a free token at football-data.org")
    codes = list(codes) if codes is not None else list(DEFAULT_CODES)
    matches = client.matches(date, codes)
    in_play = {m.get("competition", {}).get("code") for m in matches}
    tables: Dict[str, List[dict]] = {}
    for code in codes:
        if code in in_play:
            try:
                tables[code] = client.standings(code)
            except Exception:
                tables[code] = []
    return normalise(matches, tables)
