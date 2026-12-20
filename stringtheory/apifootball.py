"""Thin API-Football (api-sports.io) client + normaliser into the shortlist model.

Auth: the key is read from the ``API_FOOTBALL_KEY`` environment variable — it
never lives in code or git. Two access styles are supported:

* **direct**  : host ``v3.football.api-sports.io``, header ``x-apisports-key``
* **rapidapi**: host ``api-football-v1.p.rapidapi.com``, header ``x-rapidapi-key``

Network note: this cloud container's egress policy currently blocks api-sports.io,
so run the live fetch on your own machine (or allow-list the host). The client is
written against API-Football v3's documented schema; the pure normaliser and the
scoring engine are fully testable offline with cached JSON.
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional

from .shortlist import Fixture, TeamForm
from .inplay import LiveStats

DIRECT_HOST = "https://v3.football.api-sports.io"
RAPIDAPI_HOST = "https://api-football-v1.p.rapidapi.com/v3"

# Map how API-Football labels a competition to our on/off-method buckets.
# league.type is "League" or "Cup"; national-team comps carry country "World".
def _competition_type(league: dict) -> str:
    country = (league.get("country") or "").strip().lower()
    if country in ("world", "") or "international" in country:
        return "international"
    return "cup" if (league.get("type") or "").lower() == "cup" else "league"


@dataclass
class Client:
    api_key: Optional[str] = None
    mode: str = "direct"                 # "direct" | "rapidapi"
    # Injectable fetcher for testing; defaults to real HTTP.
    fetch: Optional[Callable[[str, str, dict], dict]] = None

    def __post_init__(self):
        if self.api_key is None:
            self.api_key = os.environ.get("API_FOOTBALL_KEY")
        if self.fetch is None:
            self.fetch = self._http_get

    @property
    def _base(self) -> str:
        return RAPIDAPI_HOST if self.mode == "rapidapi" else DIRECT_HOST

    def _headers(self) -> dict:
        if self.mode == "rapidapi":
            return {"x-rapidapi-key": self.api_key or "",
                    "x-rapidapi-host": "api-football-v1.p.rapidapi.com"}
        return {"x-apisports-key": self.api_key or ""}

    def _http_get(self, path: str, params: dict) -> dict:
        query = urllib.parse.urlencode(params)
        url = f"{self._base}{path}?{query}"
        req = urllib.request.Request(url, headers=self._headers())
        with urllib.request.urlopen(req, timeout=30) as resp:   # nosec - user-run
            return json.loads(resp.read().decode("utf-8"))

    # --- endpoints ---
    def fixtures_by_date(self, date: str) -> List[dict]:
        return self.fetch("/fixtures", {"date": date}).get("response", [])

    def standings(self, league_id: int, season: int) -> List[dict]:
        data = self.fetch("/standings", {"league": league_id, "season": season})
        resp = data.get("response", [])
        if not resp:
            return []
        # response[0].league.standings is a list of groups; flatten.
        groups = resp[0].get("league", {}).get("standings", [])
        return [row for group in groups for row in group]

    def live_fixtures(self) -> List[dict]:
        """All fixtures currently in play."""
        return self.fetch("/fixtures", {"live": "all"}).get("response", [])

    def fixture_by_id(self, fixture_id: int) -> List[dict]:
        return self.fetch("/fixtures", {"id": fixture_id}).get("response", [])

    def fixture_statistics(self, fixture_id: int) -> List[dict]:
        return self.fetch("/fixtures/statistics",
                          {"fixture": fixture_id}).get("response", [])

    def team_recent(self, team_id: int, last: int = 10) -> List[dict]:
        """A team's most recent ``last`` fixtures (any competition), for O0.5 history."""
        return self.fetch("/fixtures",
                          {"team": team_id, "last": last}).get("response", [])

    def league_season_fixtures(self, league_id: int, season: int) -> List[dict]:
        """Every fixture (played + scheduled) for a league-season, for backtests.

        One request covers a whole season, so a backtest over a handful of
        leagues is cheap on the API — unlike the per-team recent pulls.
        """
        return self.fetch("/fixtures",
                          {"league": league_id, "season": season}).get("response", [])

    def odds(self, fixture_id: int) -> List[dict]:
        """Pre-match odds for a fixture (bookmakers/markets), if the plan serves them."""
        return self.fetch("/odds", {"fixture": fixture_id}).get("response", [])

    def fixture_events(self, fixture_id: int) -> List[dict]:
        """Timeline events for a fixture (goals/cards/subs with minute)."""
        return self.fetch("/fixtures/events", {"fixture": fixture_id}).get("response", [])

    def live_stats(self, fixture_id: int) -> Optional[LiveStats]:
        """Fetch one in-play fixture + its statistics → a LiveStats snapshot."""
        fx = self.fixture_by_id(fixture_id)
        if not fx:
            return None
        stats_raw = self.fixture_statistics(fixture_id)
        return live_stats_from_raw(fx[0], stats_raw)


# --- normalisation (pure; testable offline) ----------------------------------

def _team_from_standing(row: dict) -> TeamForm:
    team = row.get("team", {})
    allrec = row.get("all", {})
    goals = allrec.get("goals", {})
    return TeamForm(
        name=team.get("name", "?"),
        rank=row.get("rank"),
        points=row.get("points"),
        played=allrec.get("played", 0) or 0,
        goals_for=goals.get("for", 0) or 0,
        goals_against=goals.get("against", 0) or 0,
        form=(row.get("form") or "")[-10:],
    )


def odds_bookmaker_count(raw_odds: List[dict]) -> int:
    """How many bookmakers the /odds response carries (0 = no odds for this game)."""
    if not raw_odds:
        return 0
    return len(raw_odds[0].get("bookmakers", []) or [])


def goal_minutes(raw_events: List[dict]) -> List[int]:
    """Minutes of the Goal events in a /fixtures/events response, in order.

    The input the priced O0.5 backtest needs: when the first goal landed tells us
    whether a game was still 0-0 at 55' (the only spot the live bet fires).
    """
    mins: List[int] = []
    for ev in raw_events or []:
        if (ev.get("type") or "").lower() == "goal":
            elapsed = (ev.get("time", {}) or {}).get("elapsed")
            if elapsed is not None:
                mins.append(int(elapsed))
    return sorted(mins)


def recent_total_goals(raw_fixtures: List[dict]) -> List[int]:
    """Total goals (home+away) per FINISHED recent match, most-recent-first.

    Pure: takes a ``/fixtures?team=..&last=..`` response list, keeps only decided
    games (FT/AET/PEN), sorts newest-first by kickoff, and returns their totals —
    the input both O0.5 gates need (a 0 is a 0-0; >=1 is a game with a goal).
    """
    decided = [fx for fx in raw_fixtures
               if (fx.get("fixture", {}).get("status", {}).get("short") or "")
               in ("FT", "AET", "PEN")]
    decided.sort(key=lambda fx: fx.get("fixture", {}).get("date", "") or "",
                 reverse=True)
    totals: List[int] = []
    for fx in decided:
        g = fx.get("goals", {})
        h, a = g.get("home"), g.get("away")
        if h is None or a is None:
            continue
        totals.append(int(h) + int(a))
    return totals


def normalise(fixtures_raw: List[dict],
              standings_by_league: Dict[int, List[dict]],
              recent_by_team: Optional[Dict[int, List[int]]] = None) -> List[Fixture]:
    """Turn raw API-Football fixtures + standings into Fixture objects.

    ``standings_by_league`` maps league_id -> list of standing rows (as returned
    by ``Client.standings``). Teams are matched to their standing row by team id.
    ``recent_by_team`` (optional) maps team_id -> recent match total goals, which
    is attached to each side for the O0.5 base-rate gate.
    """
    recent_by_team = recent_by_team or {}
    out: List[Fixture] = []
    for fx in fixtures_raw:
        league = fx.get("league", {})
        teams = fx.get("teams", {})
        home = teams.get("home", {})
        away = teams.get("away", {})
        rows = standings_by_league.get(league.get("id"), [])
        by_id = {r.get("team", {}).get("id"): r for r in rows}

        def form_for(team):
            row = by_id.get(team.get("id"))
            tf = _team_from_standing(row) if row else TeamForm(name=team.get("name", "?"))
            tf.recent_goals = list(recent_by_team.get(team.get("id"), []))
            return tf

        out.append(
            Fixture(
                league_name=league.get("name", "?"),
                country=league.get("country", "?"),
                competition_type=_competition_type(league),
                home=form_for(home),
                away=form_for(away),
                kickoff=(fx.get("fixture", {}).get("date", "") or "")[11:16],
                league_size=len(rows) or 20,
                fixture_id=fx.get("fixture", {}).get("id"),
                goals_so_far=_goals_so_far(fx),
            )
        )
    return out


# API-Football status.short values that mean the match is under way or decided,
# so its goal count is real (not a yet-to-start 0-0 placeholder).
_LIVE_OR_DONE = {"1H", "HT", "2H", "ET", "BT", "P", "LIVE", "FT", "AET", "PEN"}


def _goals_so_far(fx: dict) -> Optional[int]:
    """Total goals in a live/finished match, else None (not started / unknown).

    Keeps the O0.5 feed off dead markets: a game that already has a goal has no
    Over-0.5 left to back. A live game still at 0-0 returns 0 (a candidate for
    the 55' rule); a not-yet-kicked-off game returns None (also a candidate).
    """
    status = ((fx.get("fixture", {}).get("status", {}) or {}).get("short") or "")
    if status not in _LIVE_OR_DONE:
        return None
    g = fx.get("goals", {}) or {}
    h, a = g.get("home"), g.get("away")
    if h is None or a is None:
        return None
    return int(h) + int(a)


def _as_int(value) -> int:
    """Coerce an API-Football stat value ('81%', '16', None) to an int."""
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip().rstrip("%")
    try:
        return int(float(s)) if s else 0
    except ValueError:
        return 0


# API-Football stat labels -> our LiveStats fields.
_STAT_KEYS = {
    "ball possession": "possession",
    "attacks": "attacks",
    "dangerous attacks": "dangerous",
    "shots on goal": "shots_on",
    "shots on target": "shots_on",
}


def live_stats_from_raw(fixture_obj: dict, stats_raw: List[dict]) -> LiveStats:
    """Turn a live /fixtures object + /fixtures/statistics into a LiveStats.

    Pure and offline-testable. ``stats_raw`` is the statistics ``response``
    list: one entry per team, each ``{team:{id}, statistics:[{type,value}]}``.
    """
    fixture = fixture_obj.get("fixture", {})
    teams = fixture_obj.get("teams", {})
    goals = fixture_obj.get("goals", {})
    home_id = teams.get("home", {}).get("id")

    def collect(entry: dict) -> dict:
        out: dict = {}
        for s in entry.get("statistics", []):
            key = _STAT_KEYS.get(str(s.get("type", "")).strip().lower())
            if key:
                out[key] = _as_int(s.get("value"))
        return out

    home_s: dict = {}
    away_s: dict = {}
    for entry in stats_raw:
        tid = entry.get("team", {}).get("id")
        (home_s if tid == home_id else away_s).update(collect(entry))

    return LiveStats(
        minute=_as_int(fixture.get("status", {}).get("elapsed")),
        home_goals=_as_int(goals.get("home")), away_goals=_as_int(goals.get("away")),
        home_attacks=home_s.get("attacks", 0), away_attacks=away_s.get("attacks", 0),
        home_dangerous=home_s.get("dangerous", 0), away_dangerous=away_s.get("dangerous", 0),
        home_possession=home_s.get("possession", 0), away_possession=away_s.get("possession", 0),
        home_shots_on=home_s.get("shots_on", 0), away_shots_on=away_s.get("shots_on", 0),
    )


def load_watched_leagues(path: str = "data/leagues.json") -> Optional[set]:
    """Return the set of on-method league IDs to pull, or None if the config is
    missing (meaning: no filter — fall back to every league in play)."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        ids = {int(lg["id"]) for lg in data.get("leagues", []) if "id" in lg}
        return ids or None
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return None


def fixtures_for_date(date: str, client: Optional[Client] = None,
                      season: Optional[int] = None,
                      leagues: Optional[Iterable[int]] = None,
                      with_recent: bool = False, recent_last: int = 10) -> List[Fixture]:
    """Live path: fetch fixtures + the standings for each league in play.

    If ``leagues`` is given (a set/iterable of API-Football league IDs), only
    fixtures in those leagues are kept and only their tables are fetched — so a
    morning run costs ~1 + (leagues in play) requests instead of 100+.

    ``with_recent`` additionally pulls each team's last ``recent_last`` results
    (one request per team, so it adds up) to populate the O0.5 base-rate history.
    Only teams in on-method (tradeable) leagues are fetched, to keep the bill down.
    """
    from . import geography
    client = client or Client()
    raw = client.fixtures_by_date(date)
    season = season or int(date[:4])
    if leagues is not None:
        wanted = set(leagues)
        raw = [fx for fx in raw if fx.get("league", {}).get("id") in wanted]
    standings: Dict[int, List[dict]] = {}
    for fx in raw:
        lid = fx.get("league", {}).get("id")
        if lid is not None and lid not in standings:
            try:
                standings[lid] = client.standings(lid, fx["league"].get("season", season))
            except Exception:
                standings[lid] = []

    recent_by_team: Dict[int, List[int]] = {}
    if with_recent:
        wanted_ids: set = set()
        for fx in raw:
            league = fx.get("league", {})
            if _competition_type(league) != "league":
                continue
            if not geography.assess_country(league.get("country", "?")).tradeable:
                continue
            for side in ("home", "away"):
                tid = fx.get("teams", {}).get(side, {}).get("id")
                if tid is not None:
                    wanted_ids.add(tid)
        for tid in wanted_ids:
            try:
                recent_by_team[tid] = recent_total_goals(client.team_recent(tid, recent_last))
            except Exception:
                recent_by_team[tid] = []

    return normalise(raw, standings, recent_by_team)
