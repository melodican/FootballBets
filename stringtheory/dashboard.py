"""Self-contained HTML dashboard for the STRING machine.

Reads the learning-capture positions (``analytics.py``) plus the campaign roll
and renders ONE dependency-free HTML page: headline P&L, the ride-vs-hedge
verdict, and the country league-table / market / price-band / home-away cuts —
each with its sample size and a noise flag, so a thin bucket never reads as an
edge before it has earned it.

Pure: positions (+ optional campaign) in, HTML string out. The CLI writes it to
disk (``stringtheory ledger-dashboard``, and the tail of ``ledger-sync`` so every
reconcile refreshes it). Open it in any browser — on the mini, or synced to Drive
for the phone. No network, no JS libraries, no web fonts: stdlib only, works
offline, and renders in both light and dark.
"""

from __future__ import annotations

import html
import os
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional

from . import analytics

DEFAULT_DASHBOARD_PATH = "data/dashboard.html"

# Price bands have a natural order (favourites -> dogs); everything else is
# ranked by sample size so the biggest buckets lead.
_PRICE_ORDER = ["<=1.5", "1.5-1.8", "1.8-2.2", "2.2-3.0", "3.0-5.0", ">5.0", "?"]


def _f(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _segment(rows: Iterable[dict], by: str) -> List[dict]:
    """Per-bucket stats for a column: n, strike + 95% CI, ROI, net, hedge delta."""
    buckets: Dict[str, dict] = {}
    for r in rows:
        key = (r.get(by) or "").strip() or "?"
        b = buckets.setdefault(key, {
            "key": key, "n": 0, "wins": 0, "stake": 0.0,
            "actual": 0.0, "ride": 0.0, "hedged": 0,
        })
        b["n"] += 1
        if r.get("result") == "won":
            b["wins"] += 1
        b["stake"] += _f(r.get("stake"))
        b["actual"] += _f(r.get("actual_pnl"))
        b["ride"] += _f(r.get("ride_pnl"))
        if r.get("hedged") == "yes":
            b["hedged"] += 1
    out: List[dict] = []
    for b in buckets.values():
        n = b["n"]
        lo, hi = analytics._wilson(b["wins"], n)
        b["strike"] = (b["wins"] / n) if n else 0.0
        b["lo"], b["hi"] = lo, hi
        b["roi"] = (b["actual"] / b["stake"] * 100) if b["stake"] else 0.0
        b["delta"] = b["actual"] - b["ride"]
        out.append(b)
    return out


def _order(buckets: List[dict], by: str) -> List[dict]:
    if by == "price_band":
        rank = {label: i for i, label in enumerate(_PRICE_ORDER)}
        return sorted(buckets, key=lambda b: rank.get(b["key"], 99))
    return sorted(buckets, key=lambda b: b["n"], reverse=True)


# --- tiny HTML helpers -------------------------------------------------------

def _e(text) -> str:
    return html.escape(str(text))


def _money(v: float) -> str:
    return f"\u00a3{v:,.2f}" if v >= 0 else f"-\u00a3{abs(v):,.2f}"


def _signed(v: float) -> str:
    return f"+{_money(v)}" if v >= 0 else _money(v)


def _cls(v: float) -> str:
    return "pos" if v > 0.0001 else "neg" if v < -0.0001 else "flat"


def _bar(roi: float, *, cap: float = 100.0) -> str:
    """A centred ROI bar: green right of zero, red left. Pure CSS, no deps."""
    pct = max(-cap, min(cap, roi)) / cap * 50.0   # half-width each side of centre
    if pct >= 0:
        return (f'<span class="bar"><span class="bar-mid"></span>'
                f'<span class="bar-fill pos" style="left:50%;width:{pct:.1f}%"></span></span>')
    return (f'<span class="bar"><span class="bar-mid"></span>'
            f'<span class="bar-fill neg" style="left:{50+pct:.1f}%;width:{-pct:.1f}%"></span></span>')


def _segment_table(rows: List[dict], *, by: str, title: str, subtitle: str,
                   min_n: int, label_map: Optional[Dict[str, str]] = None,
                   empty_note: str = "") -> str:
    buckets = _order(_segment(rows, by), by)
    # A dimension that never captured (all "?"/blank) gets an honest placeholder
    # rather than a table of question marks.
    real = [b for b in buckets if b["key"] not in ("?", "")]
    if not buckets or (not real and empty_note):
        body = f'<p class="empty">{_e(empty_note)}</p>'
        return _panel(title, subtitle, body)

    lines = ['<table><thead><tr>'
             '<th>Segment</th><th class="num">Bets</th><th class="num">Strike</th>'
             '<th>ROI</th><th class="num">Net</th><th class="num">Hedge \u0394</th>'
             '</tr></thead><tbody>']
    for b in buckets:
        name = (label_map or {}).get(b["key"], b["key"])
        thin = b["n"] < min_n
        ci = f'{b["lo"]*100:.0f}\u2013{b["hi"]*100:.0f}'
        noise = ' <span class="chip">thin</span>' if thin else ""
        lines.append(
            f'<tr class="{ "thin" if thin else "" }">'
            f'<td class="seg">{_e(name)}{noise}</td>'
            f'<td class="num">{b["n"]}</td>'
            f'<td class="num">{b["strike"]*100:.0f}%<span class="ci"> [{ci}]</span></td>'
            f'<td class="roi"><span class="roinum {_cls(b["roi"])}">{b["roi"]:+.0f}%</span>{_bar(b["roi"])}</td>'
            f'<td class="num {_cls(b["actual"])}">{_signed(b["actual"])}</td>'
            f'<td class="num {_cls(b["delta"])}">{_signed(b["delta"])}</td>'
            f'</tr>')
    lines.append('</tbody></table>')
    return _panel(title, subtitle, "\n".join(lines))


def _panel(title: str, subtitle: str, body: str) -> str:
    sub = f'<p class="sub">{_e(subtitle)}</p>' if subtitle else ""
    return (f'<section class="panel"><h2>{_e(title)}</h2>{sub}{body}</section>')


def _tile(label: str, value: str, *, tone: str = "flat", note: str = "") -> str:
    note_html = f'<span class="tile-note">{_e(note)}</span>' if note else ""
    return (f'<div class="tile"><span class="tile-label">{_e(label)}</span>'
            f'<span class="tile-val {tone}">{_e(value)}</span>{note_html}</div>')


_CSS = """
*{box-sizing:border-box}
:root{
  --bg:#0f1115;--panel:#161a21;--panel2:#1d222b;--line:#272c36;
  --ink:#e9ebef;--muted:#99a2b1;--faint:#6b7280;
  --pos:#2fbf6b;--neg:#f0564d;--accent:#f5b301;--bar:#252a34;
}
:root[data-theme="dark"]{
  --bg:#0f1115;--panel:#161a21;--panel2:#1d222b;--line:#272c36;
  --ink:#e9ebef;--muted:#99a2b1;--faint:#6b7280;
  --pos:#2fbf6b;--neg:#f0564d;--accent:#f5b301;--bar:#252a34;
}
@media (prefers-color-scheme:light){
  :root:not([data-theme="dark"]){
    --bg:#f5f6f8;--panel:#ffffff;--panel2:#f2f4f7;--line:#e4e7ec;
    --ink:#1b1e24;--muted:#5c6572;--faint:#8b93a1;
    --pos:#15803d;--neg:#c0392b;--accent:#b7791f;--bar:#eceef2;
  }
}
html,body{margin:0;padding:0;background:var(--bg);color:var(--ink);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  -webkit-font-smoothing:antialiased;line-height:1.45}
.wrap{max-width:860px;margin:0 auto;padding:20px 16px 56px}
header.top{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px 12px;margin-bottom:4px}
header.top h1{font-size:1.35rem;margin:0;letter-spacing:.2px}
header.top .dot{color:var(--accent)}
header.top .stamp{color:var(--faint);font-size:.8rem;margin-left:auto}
.lead{color:var(--muted);font-size:.9rem;margin:2px 0 18px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:22px}
.tile{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:12px 14px;
  display:flex;flex-direction:column;gap:3px}
.tile-label{font-size:.72rem;text-transform:uppercase;letter-spacing:.6px;color:var(--muted)}
.tile-val{font-size:1.5rem;font-weight:650;font-variant-numeric:tabular-nums}
.tile-note{font-size:.74rem;color:var(--faint)}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;
  padding:16px 16px 6px;margin-bottom:16px}
.panel h2{font-size:1rem;margin:0 0 2px;letter-spacing:.2px}
.panel .sub{color:var(--muted);font-size:.82rem;margin:0 0 10px}
.panel .empty{color:var(--muted);font-size:.9rem;background:var(--panel2);
  border:1px dashed var(--line);border-radius:10px;padding:14px;margin:4px 0 12px}
table{width:100%;border-collapse:collapse;font-size:.88rem}
th,td{text-align:left;padding:8px 6px;border-bottom:1px solid var(--line);vertical-align:middle}
th{font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:var(--muted);font-weight:600}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
tbody tr:last-child td{border-bottom:none}
td.seg{font-weight:550}
.ci{color:var(--faint);font-size:.76rem;font-variant-numeric:tabular-nums}
.pos{color:var(--pos)}.neg{color:var(--neg)}.flat{color:var(--muted)}
tr.thin td{color:var(--faint)}
tr.thin td.seg{color:var(--muted)}
.chip{font-size:.62rem;text-transform:uppercase;letter-spacing:.5px;color:var(--bg);
  background:var(--faint);border-radius:6px;padding:1px 5px;margin-left:6px;vertical-align:middle}
td.roi{min-width:150px}
.roinum{display:inline-block;width:46px;font-variant-numeric:tabular-nums;font-size:.82rem}
.bar{position:relative;display:inline-block;width:92px;height:8px;background:var(--bar);
  border-radius:5px;vertical-align:middle;margin-left:8px;overflow:hidden}
.bar-mid{position:absolute;left:50%;top:0;width:1px;height:100%;background:var(--line)}
.bar-fill{position:absolute;top:0;height:100%}
.bar-fill.pos{background:var(--pos)}.bar-fill.neg{background:var(--neg)}
.note{color:var(--faint);font-size:.78rem;margin:18px 2px 0;line-height:1.6}
.banner{background:var(--panel2);border:1px solid var(--line);border-left:3px solid var(--accent);
  border-radius:10px;padding:10px 14px;margin:0 0 20px;color:var(--muted);font-size:.84rem}
"""


def render_dashboard(rows: Iterable[dict], *, campaign=None, min_n: int = 20,
                     generated_at: Optional[datetime] = None) -> str:
    """Build the full self-contained HTML page from captured positions."""
    rows = list(rows)
    now = generated_at or datetime.now(timezone.utc)
    stamp = now.strftime("%a %d %b %Y, %H:%M UTC")

    n = len(rows)
    wins = sum(1 for r in rows if r.get("result") == "won")
    stake = sum(_f(r.get("stake")) for r in rows)
    actual = sum(_f(r.get("actual_pnl")) for r in rows)
    ride = sum(_f(r.get("ride_pnl")) for r in rows)
    hedged = sum(1 for r in rows if r.get("hedged") == "yes")
    roi = (actual / stake * 100) if stake else 0.0
    ride_roi = (ride / stake * 100) if stake else 0.0
    strike = (wins / n * 100) if n else 0.0
    hedge_effect = actual - ride

    head = (
        '<header class="top"><h1>STRING <span class="dot">\u25cf</span> The Machine</h1>'
        f'<span class="stamp">updated {_e(stamp)}</span></header>'
        '<p class="lead">Settled machine positions only \u2014 one row per market+selection, '
        'with the ride-vs-hedge counterfactual. Manual bets are excluded.</p>'
    )

    if not rows:
        body = (head + '<section class="panel"><h2>No positions captured yet</h2>'
                '<p class="sub">The ledger records each machine bet as it settles. '
                'This fills in as the machine trades \u2014 come back after a few days.</p>'
                '</section>')
        return _document(body)

    # Honest small-sample banner.
    banner = ""
    if n < min_n:
        banner = (f'<div class="banner">Only <b>{n}</b> settled position(s). Everything '
                  f'below is <b>noise</b> until the sample passes ~{min_n}. Sample sizes and '
                  '95% confidence intervals are shown so a thin bucket never reads as an edge.</div>')

    # Headline tiles.
    tiles = ['<div class="tiles">']
    tiles.append(_tile("Positions", str(n), note=f"{wins}W \u2013 {n-wins}L"))
    tiles.append(_tile("Strike rate", f"{strike:.0f}%"))
    tiles.append(_tile("Staked", _money(stake)))
    tiles.append(_tile("Banked P&L", _signed(actual), tone=_cls(actual),
                       note=f"{roi:+.1f}% ROI"))
    tiles.append(_tile("If ridden bare", _signed(ride), tone=_cls(ride),
                       note=f"{ride_roi:+.1f}% ROI"))
    tiles.append(_tile("Hedging effect", _signed(hedge_effect), tone=_cls(hedge_effect),
                       note=f"{hedged} hedged"))
    if campaign is not None:
        try:
            tiles.append(_tile("Bankroll", _money(float(campaign.bankroll)),
                               note=f"{float(campaign.profit):+.2f} total"))
            if float(getattr(campaign, "ring_fenced", 0) or 0) > 0:
                tiles.append(_tile("Banked (safe)", _money(float(campaign.ring_fenced))))
        except Exception:  # noqa: BLE001 - a dashboard must never crash on the roll
            pass
    tiles.append("</div>")

    hedge_sense = ("hedging is adding money" if hedge_effect > 0
                   else "riding bare would have won more" if hedge_effect < 0
                   else "hedging is break-even")
    ride_hedge = _panel(
        "Ride vs hedge",
        f"Banked {_signed(actual)} against {_signed(ride)} had every bet ridden to the end "
        f"\u2014 so far, {hedge_sense}.",
        f'<p class="note" style="margin-top:2px">Positive hedge \u0394 = greening won; '
        f'negative = riding bare would have won more. {hedged} of {n} position(s) hedged. '
        'The verdict that matters once the sample is real.</p>')

    league = _segment_table(
        rows, by="competition", title="\U0001f3c6 Country league table",
        subtitle="Profit by country \u2014 the promote / cut panel. Kill the non-profits.",
        min_n=min_n,
        empty_note="League names capture at arm-time from now on, so this table fills "
                   "with every new bet. Older rows (before league capture) sit under \u201c?\u201d.")

    market = _segment_table(
        rows, by="market", title="By market",
        subtitle="O0.5 (the goal-wins-it TIGER) vs Match Odds (back-the-favourite + green).",
        min_n=min_n)

    band = _segment_table(
        rows, by="price_band", title="By entry price",
        subtitle="Where the favourites came in \u2014 is there a sweet-spot price?",
        min_n=min_n)

    loc = _segment_table(
        rows, by="location", title="Home vs away",
        subtitle="Match Odds only; goals lines sit on neither side.",
        min_n=min_n,
        label_map={"home": "Home fav", "away": "Away fav", "": "Goals line", "?": "Goals line"})

    footer = (
        '<p class="note">Strike rate shows a 95% Wilson interval \u2014 the band the true rate '
        'likely sits in. ROI is on turnover. \u201cNet\u201d is what was banked per bucket; '
        '\u201cHedge \u0394\u201d is banked minus ride-bare. Nothing here is a rule until the '
        'sample earns it.<br>Generated by the STRING ledger \u2014 refreshes on every reconcile. '
        'Captures and describes; it never places or changes a bet.</p>')

    body = head + banner + "".join(tiles) + ride_hedge + league + market + band + loc + footer
    return _document(body)


def _document(body: str) -> str:
    return (
        "<!doctype html>\n<html lang=\"en\">\n<head>\n"
        "<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        "<title>STRING Machine</title>\n"
        f"<style>{_CSS}</style>\n</head>\n<body>\n"
        f'<main class="wrap">\n{body}\n</main>\n</body>\n</html>\n')


def write_dashboard(rows: Iterable[dict], path: str, *, campaign=None,
                    min_n: int = 20, generated_at: Optional[datetime] = None) -> str:
    """Render and write the dashboard HTML to ``path``; return the path."""
    html_text = render_dashboard(rows, campaign=campaign, min_n=min_n,
                                 generated_at=generated_at)
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(html_text)
    return path
