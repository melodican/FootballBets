"""Betfair API-NG market lookup — resolves pre-match MarketIds so BFBM can fire.

(Separate from ``betfair.py``, which reconstructs P&L from settled-bet exports.
This module only talks to the live API to turn a fixture + market into the
Betfair ``MarketId`` string that BF Bot Manager needs to place a bet.)

BF Bot Manager will not place a bet without a present ``MarketId``, so the Scout
looks each selection's market up here and writes the id into the feed.

We use a FREE **"delayed" Application Key**: it can read the market catalogue
(all we need — the id, event and market type) but cannot place bets, and its
prices are delayed. Neither limit matters: BFBM does the actual betting on its
own live connection; we only need the id.

Secrets come from the environment, never code or git:

  BETFAIR_APP_KEY        the 1.0-DELAY Application Key
  BETFAIR_USERNAME       Betfair login (the account that OWNS the app key)
  BETFAIR_PASSWORD       Betfair password
  BETFAIR_SESSION_TOKEN  (optional) a ready ssoid — skips the login step

Network note: Betfair's API sits behind Cloudflare, which refuses datacentre
IPs, so this runs on Glen's Mac (a normal home connection), not the cloud
container. The pure matching/parsing logic below is fully unit-tested offline.
"""
from __future__ import annotations

import json
import os
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .bfbm import split_event

# UK endpoints.
LOGIN_URL = "https://identitysso.betfair.com/api/login"
BETTING_URL = "https://api.betfair.com/exchange/betting/rest/v1.0"
SOCCER_EVENT_TYPE = "1"

# Team-name aliases, applied AFTER accent-stripping/lowercasing, to bridge the
# gap between API-Football's spelling and Betfair's. Extend as misses surface —
# the resolver logs every fixture it can't match, so the list stays honest.
_ALIASES = {
    "bayern munchen": "bayern munich",
    "internazionale": "inter",
    "inter milan": "inter",
    "paris saint germain": "psg",
    "manchester united": "man utd",
    "manchester city": "man city",
    "wolverhampton wanderers": "wolves",
    "tottenham hotspur": "tottenham",
    "brighton hove albion": "brighton",
}


def _normalise_team(name: str) -> str:
    """Lowercase, strip accents and a trailing ' fc', then alias-map.

    Deliberately conservative: we only fold what's safe, and lean on the
    fuzzy contains-match plus the alias table for the rest.
    """
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower()
    s = "".join(ch if (ch.isalnum() or ch.isspace()) else " " for ch in s)
    s = " ".join(s.split())
    if s.endswith(" fc"):
        s = s[:-3].strip()
    return _ALIASES.get(s, s)


def _team_match(a: str, b: str) -> bool:
    """True if two normalised team names are the same or one contains the other."""
    if not a or not b:
        return False
    return a == b or a in b or b in a


# Club-name noise: structural words that Betfair's shorter event names usually
# drop (so searching on them hides the market). Short prefixes like "fc"/"sc"
# are excluded by the length>=4 rule in _best_token; this set catches the 4+
# suffixes/qualifiers. Pure-number tokens (07, 1899) are dropped by .isalpha().
_NOISE_TOKENS = {
    "city", "town", "united", "county", "rovers", "albion", "wanderers",
    "athletic", "hotspur", "club", "calcio", "sittard",
}


def _best_token(name_norm: str) -> str:
    """The single most distinctive search word in a normalised team name.

    Betfair's textQuery needs EVERY supplied word to appear in the market, so
    sending all of "bayer leverkusen eintracht frankfurt" hides a market Betfair
    simply calls "Leverkusen v Frankfurt". We instead search on one strong word
    (the longest real word, skipping structural noise), and let the home+away
    fuzzy match pick the right market from what comes back.
    """
    toks = [t for t in name_norm.split()
            if t.isalpha() and len(t) >= 4 and t not in _NOISE_TOKENS]
    if not toks:  # all-noise/short (e.g. a bare "fc"): fall back to any word
        toks = name_norm.split()
    best = ""
    for t in toks:                    # longest; on a tie keep the last (city-ish)
        if len(t) >= len(best):
            best = t
    return best


def _event_query(home: str, away: str) -> str:
    """Betfair textQuery for a fixture: the home team's one strongest word.

    One high-signal word maximises recall (Betfair returns the market as long as
    that word is in its name); the away team is used only for precision later, so
    its spelling can differ freely.
    """
    token = _best_token(_normalise_team(home))
    if token:
        return token
    return f"{_normalise_team(home)} {_normalise_team(away)}".strip()


def catalogue_index(markets: List[dict]) -> Dict[Tuple[str, str, str], str]:
    """Build {(home_norm, away_norm, marketType): marketId} from a catalogue.

    Pure: takes the listMarketCatalogue response list, returns a lookup. Entries
    missing an event name, market type or id are skipped.
    """
    idx: Dict[Tuple[str, str, str], str] = {}
    for m in markets:
        event = (m.get("event") or {}).get("name") or ""
        mtype = (m.get("description") or {}).get("marketType") or ""
        market_id = m.get("marketId") or ""
        if not (event and mtype and market_id):
            continue
        try:
            home, away = split_event(event)
        except ValueError:
            continue
        idx[(_normalise_team(home), _normalise_team(away), mtype)] = market_id
    return idx


def match_market_id(index: Dict[Tuple[str, str, str], str],
                    event_name: str, market_type: str) -> Optional[str]:
    """Find the MarketId for one event+market in a catalogue index, or None."""
    try:
        home, away = split_event(event_name)
    except ValueError:
        return None
    h, a = _normalise_team(home), _normalise_team(away)
    exact = index.get((h, a, market_type))
    if exact:
        return exact
    for (ih, ia, mt), market_id in index.items():
        if mt == market_type and _team_match(h, ih) and _team_match(a, ia):
            return market_id
    return None


def catalogue_entries(markets: List[dict]
                      ) -> Dict[Tuple[str, str, str], dict]:
    """Build {(home_norm, away_norm, marketType): entry} from a catalogue.

    Richer than :func:`catalogue_index`: each ``entry`` is
    ``{"market_id", "event_id", "runners"}`` where ``runners`` is a list of
    ``(selection_id, runner_name)`` — everything BFBM needs to fire a bet by id.
    Needs the catalogue fetched with the RUNNER_DESCRIPTION projection.
    """
    idx: Dict[Tuple[str, str, str], dict] = {}
    for m in markets:
        event = (m.get("event") or {}).get("name") or ""
        event_id = str((m.get("event") or {}).get("id") or "")
        mtype = (m.get("description") or {}).get("marketType") or ""
        market_id = m.get("marketId") or ""
        if not (event and mtype and market_id):
            continue
        try:
            home, away = split_event(event)
        except ValueError:
            continue
        runners: List[Tuple[str, str]] = []
        for r in (m.get("runners") or []):
            sid = r.get("selectionId")
            if sid is None:
                continue
            runners.append((str(sid), r.get("runnerName") or ""))
        idx[(_normalise_team(home), _normalise_team(away), mtype)] = {
            "market_id": market_id, "event_id": event_id, "runners": runners,
        }
    return idx


def match_entry(index: Dict[Tuple[str, str, str], dict],
                event_name: str, market_type: str) -> Optional[dict]:
    """Find the catalogue entry for one event+market (exact then fuzzy), or None."""
    try:
        home, away = split_event(event_name)
    except ValueError:
        return None
    h, a = _normalise_team(home), _normalise_team(away)
    exact = index.get((h, a, market_type))
    if exact:
        return exact
    for (ih, ia, mt), entry in index.items():
        if mt == market_type and _team_match(h, ih) and _team_match(a, ia):
            return entry
    return None


def match_selection_id(runners: List[Tuple[str, str]],
                       selection_name: str) -> Optional[str]:
    """Map our selection name to a Betfair runner's SelectionId, or None.

    Exact (case-insensitive) first — covers "Over 0.5 Goals" and "The Draw"
    verbatim. Then a team-name fuzzy/alias fallback for Match Odds, where the
    stats feed's spelling may differ from Betfair's runner name.
    """
    if not selection_name:
        return None
    want = selection_name.strip().lower()
    for sid, rname in runners:
        if rname.strip().lower() == want:
            return sid
    wteam = _normalise_team(selection_name)
    for sid, rname in runners:
        if _team_match(wteam, _normalise_team(rname)):
            return sid
    return None


def _day_window(date: Optional[str]) -> Optional[dict]:
    """Betfair marketStartTime window for a YYYY-MM-DD date, or None for no limit."""
    if not date:
        return None
    return {"from": f"{date}T00:00:00Z", "to": f"{date}T23:59:59Z"}


@dataclass
class Client:
    app_key: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    session_token: Optional[str] = None

    def __post_init__(self):
        self.app_key = self.app_key or os.environ.get("BETFAIR_APP_KEY")
        self.username = self.username or os.environ.get("BETFAIR_USERNAME")
        self.password = self.password or os.environ.get("BETFAIR_PASSWORD")
        self.session_token = self.session_token or os.environ.get("BETFAIR_SESSION_TOKEN")

    # --- auth ---
    def login(self) -> str:
        if not (self.app_key and self.username and self.password):
            raise RuntimeError("Betfair login needs BETFAIR_APP_KEY, "
                               "BETFAIR_USERNAME and BETFAIR_PASSWORD.")
        data = urllib.parse.urlencode(
            {"username": self.username, "password": self.password}).encode("utf-8")
        req = urllib.request.Request(LOGIN_URL, data=data, headers={
            "X-Application": self.app_key,
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        })
        with urllib.request.urlopen(req, timeout=30) as resp:  # nosec - user-run
            body = json.loads(resp.read().decode("utf-8"))
        if body.get("status") != "SUCCESS":
            raise RuntimeError(f"Betfair login failed: "
                               f"{body.get('status')} / {body.get('error')}")
        self.session_token = body["token"]
        return self.session_token

    def _post(self, path: str, payload: dict):
        if not self.session_token:
            self.login()
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(BETTING_URL + path, data=data, headers={
            "X-Application": self.app_key or "",
            "X-Authentication": self.session_token or "",
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
        with urllib.request.urlopen(req, timeout=30) as resp:  # nosec - user-run
            return json.loads(resp.read().decode("utf-8"))

    # --- endpoints ---
    def list_market_catalogue(self, text_query: str, market_types: List[str],
                              date: Optional[str] = None,
                              max_results: int = 200) -> List[dict]:
        market_filter = {
            "eventTypeIds": [SOCCER_EVENT_TYPE],
            "marketTypeCodes": list(market_types),
            "textQuery": text_query,
        }
        window = _day_window(date)
        if window:
            market_filter["marketStartTime"] = window
        payload = {
            "filter": market_filter,
            "maxResults": max_results,
            "marketProjection": ["EVENT", "MARKET_DESCRIPTION",
                                 "RUNNER_DESCRIPTION", "MARKET_START_TIME"],
            "sort": "FIRST_TO_START",
        }
        return self._post("/listMarketCatalogue/", payload)

    def list_market_book(self, market_ids: List[str]) -> List[dict]:
        """Live best-back prices for a set of MarketIds (for favourite confirmation).

        Returns listMarketBook entries with EX_BEST_OFFERS. The delayed key's
        prices lag a little, but the IDENTITY of a Match Odds favourite is stable
        pre-match — we only need to know which runner is shortest, not an exact
        tick — so the delay is harmless here. Read-only; the delayed key suffices.
        """
        ids = [str(m) for m in dict.fromkeys(market_ids) if m]
        if not ids:
            return []
        out: List[dict] = []
        for i in range(0, len(ids), 40):           # Betfair caps listMarketBook ids
            chunk = ids[i:i + 40]
            resp = self._post("/listMarketBook/", {
                "marketIds": chunk,
                "priceProjection": {"priceData": ["EX_BEST_OFFERS"]},
            })
            out.extend(resp or [])
        return out

    def describe_markets(self, market_ids: List[str]) -> Dict[str, dict]:
        """Look up event / market / runner NAMES for a set of MarketIds.

        Current and cleared orders don't carry readable descriptions under the
        delayed key (``itemDescription`` comes back null), so the bet-watcher and
        ledger enrich from the catalogue instead — the same call that already
        names runners for the resolver. Returns, keyed by MarketId::

            {"1.234": {"event": "A v B", "marketType": "MATCH_ODDS",
                       "marketName": "Match Odds", "competition": "La Liga",
                       "runners": {"8036565": "Defence Force FC"}}}

        ``competition`` is the league/competition name (for per-league learning);
        it's best-effort and may be "" when Betfair doesn't return one.

        Chunked to 50 ids/request; never raises on a bad chunk (skips it).
        """
        out: Dict[str, dict] = {}
        ids = [str(m) for m in dict.fromkeys(market_ids) if m]
        for i in range(0, len(ids), 50):
            chunk = ids[i:i + 50]
            try:
                resp = self._post("/listMarketCatalogue/", {
                    "filter": {"marketIds": chunk},
                    "maxResults": len(chunk),
                    "marketProjection": ["EVENT", "MARKET_DESCRIPTION",
                                         "RUNNER_DESCRIPTION", "COMPETITION"],
                })
            except Exception:  # noqa: BLE001 - enrichment is best-effort
                continue
            for mk in resp or []:
                mid = str(mk.get("marketId") or "")
                if not mid:
                    continue
                runners = {}
                for r in mk.get("runners") or []:
                    sid = str(r.get("selectionId") or "")
                    if sid:
                        runners[sid] = r.get("runnerName") or sid
                out[mid] = {
                    "event": (mk.get("event") or {}).get("name") or "",
                    "marketType": (mk.get("description") or {}).get("marketType") or "",
                    "marketName": mk.get("marketName") or "",
                    "competition": (mk.get("competition") or {}).get("name") or "",
                    "runners": runners,
                }
        return out

    def list_current_orders(self, *, order_projection: str = "ALL",
                            include_item_description: bool = True,
                            page_size: int = 100) -> List[dict]:
        """Every current (open) order on the account, with item descriptions.

        Pages through ``moreAvailable`` so a busy day's orders all come back. Each
        order carries an ``itemDescription`` (event/market/runner names), so the
        bet-watcher can post readable lines without a second catalogue call. This
        is read-only account data, so the free delayed key is enough — reading our
        own orders needs only a logged-in session, not bet-placing rights.
        """
        orders: List[dict] = []
        from_record = 0
        while True:
            resp = self._post("/listCurrentOrders/", {
                "orderProjection": order_projection,
                "includeItemDescription": include_item_description,
                "fromRecord": from_record,
                "recordCount": page_size,
            })
            batch = resp.get("currentOrders") or []
            orders.extend(batch)
            if not batch or not resp.get("moreAvailable"):
                break
            from_record += len(batch)
        return orders

    def list_cleared_orders(self, *, bet_status: str = "SETTLED",
                            settled_from: Optional[str] = None,
                            settled_to: Optional[str] = None,
                            event_type_ids: Optional[List[str]] = None,
                            include_item_description: bool = True,
                            page_size: int = 500) -> List[dict]:
        """Settled (cleared) orders on the account — the automation ledger's source.

        Each cleared order carries the EXACT matched price, settled size, gross
        profit and win/lose outcome, and (with item descriptions) the event /
        market / runner names — so the ledger needs no manual CSV export. The
        hedge leg comes back as its own LAY order on the same selection, so the
        exact green-up price and amount are there too. Paged via moreAvailable;
        read-only account data, so the delayed key is enough.

        ``settled_from`` / ``settled_to`` are ISO instants (e.g.
        ``2026-12-19T00:00:00Z``) bounding the settled date.
        """
        orders: List[dict] = []
        from_record = 0
        while True:
            payload: dict = {
                "betStatus": bet_status,
                "includeItemDescription": include_item_description,
                "fromRecord": from_record,
                "recordCount": page_size,
            }
            if event_type_ids:
                payload["eventTypeIds"] = list(event_type_ids)
            if settled_from or settled_to:
                rng = {}
                if settled_from:
                    rng["from"] = settled_from
                if settled_to:
                    rng["to"] = settled_to
                payload["settledDateRange"] = rng
            resp = self._post("/listClearedOrders/", payload)
            batch = resp.get("clearedOrders") or []
            orders.extend(batch)
            if not batch or not resp.get("moreAvailable"):
                break
            from_record += len(batch)
        return orders


def client_from_env() -> Client:
    """Build a Client from the BETFAIR_* environment variables."""
    return Client()


# --- Match Odds price confirmation -------------------------------------------
# The selection layer (runner._strong_favourite) is a table-shape pre-filter; it
# can't see the market. These close the loop at resolve time, on the mini, where
# live prices are in hand: back a team ONLY when the market itself has it the
# clear favourite — never the side the league table merely ranks higher.

# Longest price we'll back a market favourite at, by venue. Glen gives much more
# credence to a favourite AT HOME, so a home favourite is allowed a little longer
# (2.2 — covers Stoke at 2.1) than an away favourite (2.0 — covers Lugano at
# 1.96, but an away side must be a clear, short favourite to qualify). These are
# ceilings on top of the hard rule that the backed team must be the market's
# shortest price (its actual favourite), never merely the higher-ranked side.
MAX_FAV_PRICE_HOME = 2.2
MAX_FAV_PRICE_AWAY = 2.0


def best_back_prices(market_book_entry: dict) -> Dict[str, float]:
    """{selectionId: best available back price} from one listMarketBook entry.

    Pure: runners with no back offer are omitted (no price = can't confirm).
    """
    out: Dict[str, float] = {}
    for r in (market_book_entry or {}).get("runners") or []:
        sid = str(r.get("selectionId") or "")
        offers = ((r.get("ex") or {}).get("availableToBack") or [])
        if sid and offers:
            price = offers[0].get("price")
            if price:
                out[sid] = price
    return out


def confirm_favourite(prices: Dict[str, float], backed_selection_id: str,
                      max_fav_price: float = MAX_FAV_PRICE_AWAY) -> bool:
    """True iff the backed runner is the market's clear, genuine favourite.

    The backed selection must be UNIQUELY the shortest-priced runner (strictly
    below every other priced runner — a tie is a coin-flip, not a favourite) and
    no longer than ``max_fav_price``. Fails closed on missing/zero prices, so a
    market we can't read never confirms a bet.
    """
    if not prices or not backed_selection_id:
        return False
    backed = prices.get(str(backed_selection_id))
    if not backed or backed <= 1.0:
        return False
    others = [p for sid, p in prices.items()
              if sid != str(backed_selection_id) and p]
    if not others:
        return False
    return backed <= max_fav_price and all(backed < o for o in others)


# "Fade the fallen giant" underdog band: back the in-form side only when the
# market makes it a genuine but not hopeless underdog. Below the floor it's not an
# underdog (no mispricing to exploit); above the ceiling it's a longshot, not a
# fade. The whole play is UNPROVEN (the backtest rated it marginal), so the band
# is deliberately tight.
FADE_PRICE_FLOOR = 2.2
FADE_PRICE_CEILING = 4.5


def confirm_underdog(prices: Dict[str, float], backed_selection_id: str,
                     floor: float = FADE_PRICE_FLOOR,
                     ceiling: float = FADE_PRICE_CEILING) -> bool:
    """True iff the backed runner is a genuine market underdog in the fade band.

    The backed selection's live price must sit within [floor, ceiling] AND it must
    not be the shortest-priced runner (an underdog is never the favourite). Fails
    closed on missing/zero prices — a market we can't read never confirms a bet.
    """
    if not prices or not backed_selection_id:
        return False
    backed = prices.get(str(backed_selection_id))
    if not backed or backed <= 1.0:
        return False
    if not (floor <= backed <= ceiling):
        return False
    others = [p for sid, p in prices.items()
              if sid != str(backed_selection_id) and p]
    # Must be an underdog: at least one other runner is shorter (the favourite).
    return any(o < backed for o in others)


def _venue_cap(tip) -> float:
    """The price ceiling for this Match Odds tip, by whether we back home or away.

    Home favourites earn more credence (MAX_FAV_PRICE_HOME); anything not clearly
    the home side — the away favourite, or a name we can't place — gets the
    stricter away cap. Reads the backed team off the event name, so no extra data
    is needed at confirm time.
    """
    try:
        home, _away = split_event(tip.event_name)
    except ValueError:
        return MAX_FAV_PRICE_AWAY
    if _team_match(_normalise_team(tip.selection_name), _normalise_team(home)):
        return MAX_FAV_PRICE_HOME
    return MAX_FAV_PRICE_AWAY


def price_confirm_tips(tips, prices_by_market: Dict[str, Dict[str, float]]):
    """Split tips into (kept, dropped) by Match Odds price confirmation.

    Non-MATCH_ODDS tips pass through untouched. A MATCH_ODDS tip is kept only
    when the market's live prices confirm its backed selection is the clear
    favourite (see :func:`confirm_favourite`) within the venue ceiling (home
    favourites get more latitude than away). Fails closed: a MATCH_ODDS market
    with no prices supplied is dropped, never bet blind. Pure — the live fetch
    happens in the caller.
    """
    kept, dropped = [], []
    for tip in tips:
        if tip.market_type != "MATCH_ODDS":
            kept.append(tip)
            continue
        prices = prices_by_market.get(str(tip.market_id)) if tip.market_id else None
        if prices and confirm_favourite(prices, tip.selection_id, _venue_cap(tip)):
            kept.append(tip)
        else:
            dropped.append(tip)
    return kept, dropped


def resolve_tips(tips, client, date: Optional[str] = None
                 ) -> Tuple[int, List[Tuple[str, str]]]:
    """Fill each tip's ``event_id``/``market_id``/``selection_id`` from Betfair.

    One catalogue call per event. For each tip we find the market (by event +
    market type) AND the runner within it (by selection name), because BFBM bets
    on the id trio, not names. Returns (resolved_count, misses) where misses is
    [(event_name, market_type)] for selections we couldn't fully map — logged by
    the caller so aliases can be added. A tip that already carries a market_id
    (e.g. a manual override) is left untouched.
    """
    by_event: Dict[str, list] = {}
    for tip in tips:
        by_event.setdefault(tip.event_name, []).append(tip)

    resolved = 0
    misses: List[Tuple[str, str]] = []
    for event_name, group in by_event.items():
        try:
            home, away = split_event(event_name)
        except ValueError:
            misses.extend((event_name, t.market_type) for t in group)
            continue
        market_types = sorted({t.market_type for t in group})
        # Search on one strong, accent-folded/alias-applied word (see
        # _event_query): sending every word makes Betfair's AND-match hide any
        # market whose name is shorter than ours (e.g. "Stoke" vs "Stoke City").
        query = _event_query(home, away)
        markets = client.list_market_catalogue(
            text_query=query, market_types=market_types, date=date)
        index = catalogue_entries(markets)
        for tip in group:
            if tip.market_id:
                continue
            entry = match_entry(index, tip.event_name, tip.market_type)
            if not entry:
                misses.append((tip.event_name, tip.market_type))
                continue
            sid = match_selection_id(entry["runners"], tip.selection_name)
            if not sid:
                # Market found but the runner didn't match — a half-miss that
                # still can't be bet, so record it for alias/name attention.
                misses.append((tip.event_name, tip.market_type))
                continue
            tip.market_id = entry["market_id"]
            tip.selection_id = sid
            tip.event_id = entry["event_id"]
            resolved += 1
    return resolved, misses
