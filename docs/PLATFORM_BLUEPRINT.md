# Platform Blueprint — the Strategy Marketplace

> **Status: vision + architecture, not yet built.** This is the concrete plan we
> build *from*. Nothing here ships until the core edge is proven on real
> matched-bet results (see **Phase 0**). `MACHINE.md` documents what exists
> today (the Scout → Sheet → BFBM pipeline); this documents where it's going.

---

## 1. The one-liner

**"BF Bot Manager, but radically simpler — with a verified strategy marketplace
on top."** A faceless, AI-driven platform where users connect their own Betfair
account, shop a marketplace of audited betting strategies, load them into a
portfolio, set their risk, and let the engine run them. Think *Trading 212 pies,
for Betfair.*

Two-sided marketplace:
- **Creators** build strategies and earn cash when others subscribe.
- **Users** browse verified strategies and auto-run them on their own account.
- **The platform** facilitates, verifies, and takes a cut. It never holds anyone's
  money and never promises profit.

---

## 2. Why this, not a tips service

Glen's own history: selling *tips people had to place manually* was fine; selling
the *software and automation* people plugged into exploded the business. In a
gold rush, the money is in shovels, not gold.

- **Betting income is capped** — by variance, bankroll, liquidity, getting
  limited. A software platform isn't: recurring revenue, scales with *audience*
  not *bankroll*, and doesn't care that one Saturday went 3-3.
- **AI is the shovel this time.** Last cycle we were behind the curve on it; a
  genuinely AI-driven, automated, *credible* scout is exactly what this rush wants.
- **Faceless is a feature, not a limitation.** No single name on the label means:
  (a) when a losing run hits, users blame "the algo," not a person; (b) it sells
  better — people want "an AI that does X," not "a bloke's tips"; (c) it scales
  and exits in a way a personality never can. The credibility a face used to
  provide is replaced by something stronger: **the verified track record.**

---

## 3. The product (the four surfaces)

### 3.1 Marketplace
A scrollable list of strategy "modules". Each row:
- Name · Sport · Creator (and a link to *all* that creator's strategies)
- **Verified** performance (profit, ROI) — with timeframe toggle (today / 30d /
  all-time)
- Subscriber count against the cap, e.g. **`37/200`**
- Inline equity-curve sparkline + time-live / sample size + drawdown

**Ranking:** *not* by "most profitable last 30 days" — 30 days of betting P&L is
mostly variance, and ranking on it floats the *luckiest* strat to the top right
before it reverts. Rank on proven, risk-adjusted, longer-horizon metrics (ROI
over a real sample, consistency, curve shape); keep the 30-day number as a
*column*, not the sort key.

**Scarcity:** a hard subscriber cap (e.g. 200) + waitlist. This isn't just FOMO —
**the cap is what keeps the edge alive** (fewer users → less market impact → the
edge survives → results stay good → nobody leaves → waitlist grows). Scarcity is
load-bearing here, and doubles as a premium pricing lever.

### 3.2 Strategy Maker
A ChatGPT-style text box. Placeholder: *"Make me a strategy that backs the home
team favourite and cashes out when they score."*

- The LLM **translates English → a structured strategy spec** (see §7.3). It never
  writes executable code and can only emit rules from a fixed vocabulary.
- It **reads the spec back in plain English and asks for confirmation** before the
  strat exists — which is also what stops people breaking it; the misunderstanding
  is caught before any money moves.
- Completed strats appear under **My Strategies**, with a "go deeper" panel to
  tinker (stake, match minute, odds band…). Tinkering a *subscribed* strat
  **forks** it into the user's own private copy, so the creator's verified curve
  stays pristine.

### 3.3 My Strategies / portfolio
- Each strat has a toggle: **grey = off, green = on.**
- Before it can go green, a consent step: *"This will place real funds on your
  Betfair account. [Platform] is not responsible for gains or losses…"* (the popup
  is the visible tip — the real legal shield is proper T&Cs + compliance + the
  architecture, see §9).

### 3.4 Live platform pulse (Flashscore-style)
A real-time board of what the whole marketplace is doing:
- **`£30,258 banked`** (realised, settled) · **`£2,085 still in the market`**
  (open exposure — money *at risk*, never shown as profit-in-waiting)
- Split by outcome / sport / league (Home / Away / Draw …)
- A per-fixture live ticker: each match, the platform's position, green/red *now*.

**The one rule that makes this honest: it must be able to go RED.** A board that's
always green is mug-bait and gets smelled instantly. Show genuine *net*, losses
included — if the edge is real and we take a rake it'll trend up anyway, and the
red days are what make the green ones believable. Keep it *aggregate* enough that
no individual strat can be reverse-engineered from the live positions.

---

## 4. Trust & verification — the moat

The whole brand is **honest, verified results.** Nearly every tipster alive can't
or won't show audited numbers; we make that the product.

- **Verified = real matched-bet results only.** From live accounts, un-editable,
  from inception. Backtests are a *preview*, never a qualification (see §9).
- **Equity curve since inception** is the hero visual — the "up and to the right"
  gold dust.
- **Point-in-time, no hindsight leakage** (see §7.1).
- **Anti-laundering guards** — the oldest trick is spinning up 50 strats, burying
  the 47 that die, promoting the 3 that got lucky. Counter it:
  - every strat tracked from birth, including dead ones;
  - a creator's *entire* stable shown, not just the winner;
  - sample size / time-live front and centre.
- **Eligibility gate to list in the marketplace (YouTube-Partner-style)** — a
  strat can only be listed/monetised once it passes **all three**:
  1. **Time** — ≥ 90 days live
  2. **Positive ROI** (net of commission)
  3. **Minimum number of settled bets** (sample, not just calendar — a
     low-frequency strat needs longer to clear it; a high-frequency one clears it
     fast)

---

## 5. Monetisation

Avoid commission-on-winnings (users already pay Betfair commission; double-taxing
wins feels awful and is a nightmare to administer when we don't hold funds).

**Primary model — base fee + marketplace subscription share:**
- **Base platform fee** (flat monthly, fair-use volume tiers) — covers engine +
  data + infra + margin. The predictable MRR floor.
- **Strategy subscriptions** — creators price their own strats; platform takes
  ~20-30%, creator keeps the rest, **paid in cash** (cash is what attracts and
  retains good creators — not credits). Free strats allowed to drive adoption.
- **Scarcity caps** as a premium pricing lever.

**The flywheel:** creators hunt +EV to earn cash → verified results attract users
→ users' subscriptions reward creators → more/better creators. Reward creators on
**sustained results**, *not* raw subscriber count — raw growth erodes the very
edge that made the strat good (see caps).

> If a credit/"token" scheme is ever used, make credits **non-cashable usage
> credits** only — the moment they're redeemable for money, e-money regulation
> enters. And don't meter per-*bet* (it taxes volume and distorts strategy choice).

---

## 6. The core principle that makes it buildable

**The AI writes the recipe; a boring, reliable engine cooks it.** Keep those two
jobs completely separate:

- The LLM is a **translator** (English → a validated strategy spec). It is *never*
  in the execution loop and *never* places a bet.
- A deterministic **engine** runs the spec against shared data and places/manages
  bets. This half is "just BFBM" — a solved category.

```
  CREATE TIME (rare, cheap)              RUN TIME (continuous, no LLM)
  ┌──────────────────────┐              ┌─────────────────────────────────────┐
  │ "Back home favourite │   LLM        │ scan → select → monitor → trigger →  │
  │  cash out on a goal" │ ───────────► │ place (user's Betfair acct) →        │
  │  (chat box)          │  → spec +    │ manage/hedge → log                   │
  │                      │  confirm     │                                       │
  └──────────────────────┘              └─────────────────────────────────────┘
          │                                          │
          └── produces a strategy spec ──────────────┘
              (declarative data, like a BFBM .GZ)
```

---

## 7. Architecture

### 7.1 Data layer (Supabase / Postgres)
**Fetch once, centrally; strategies query *our* database, never the API.** API
cost then scales with the *fixture universe* (a few hundred matches/day), **not**
users × strategies × conditions. Pay for the data once, sell it a thousand times.

- **One canonical store** (not duplicate "today" vs "history" tables):
  - `fixtures` — every game, past & upcoming (teams, league, kickoff, status)
  - `results` — scores, goals, goal times, settled
  - `odds` — prices, pre-match + in-play
  - A game *moves through states* (upcoming → live → settled); "today's games" is
    just a **view** (`date = today`), "history" is the same tables filtered to the
    past.
- **Derived `team_features` table** — pre-computed per team each refresh:
  `won_last_5`, `conceded_last_10`, `form_points`, `league`, … This is what
  strategies *filter on*, which is why a 10-condition strategy costs ~nothing to
  evaluate — it's querying ready-made columns.
- **Two refresh cadences:** daily batch (fixtures + features) and near-real-time
  stream (today's live scores + odds — the engine fires/hedges off these). On
  settlement, a game flows into history *and* recomputes both teams' features.
- **Point-in-time is non-negotiable.** History must answer *"what was the form
  **before** this game,"* not "today." Leak hindsight and every backtest and
  verified curve is a lie. (`backtest.build_history` already does this correctly —
  it snapshots form before each result.)

The same warehouse then powers three things: the live engine's feature lookups, a
"search *Benfica*" research tool (every game we've processed), and instant
backtest-*previews* for new strats.

### 7.2 Strategy grammar (the bounded vocabulary)
"Any strategy" = any *combination* of a finite, growing set of building blocks:
- **Markets:** Match Odds, Over/Under X.5, BTTS, …
- **Selections:** favourite / Nth favourite / underdog, home/away/draw, a goals
  line, …
- **Entry triggers:** pre-match, after minute M, odds in [X,Y], current score, …
- **Staking:** fixed, % of bank, liability-based (reuse `staking.py`)
- **Exits / hedge:** cash out on goal, lay at odds, green-up when ahead, stop at
  minute (reuse `hedging.py`)

BFBM already proves this kind of vocabulary works — we're putting a chat box on
the front of it instead of 500 UI fields.

### 7.3 NL → spec translator
LLM maps English onto the §7.2 schema, validates it's executable, warns on obvious
problems ("backing at 1.08 leaves no room to cash out"), reads it back in plain
English, and only a confirmed spec becomes runnable. Called once per
create/edit — not per evaluation — so LLM cost is trivial.

### 7.4 Execution engine
The deterministic loop, per active strategy, per user, on the **user's own Betfair
account** via the Betfair **vendor** API (delegated access — same model BFBM /
Cymatic use). Live data via Betfair's **streaming** API (push, shared across all
strategies watching a market — you watch the *union* of needed markets, once
each). Reuses the Scout's existing read-side.

### 7.5 Safety rails (non-negotiable)
Per-user stake & loss caps, global and per-strategy kill switches, and
**fail-closed** everywhere (anything uncertain → don't bet). If *our* engine
misfires it's placing real money — robustness is the product.

### 7.6 Verification / audit layer
Every placed/settled bet logged → draws the equity curves, feeds the marketplace
metrics, and powers the live pulse. One honest data source behind all three.
(Today's `journal.py` + the Betfair cleared-orders reader in `betfair_markets.py`
are the seed of this.)

---

## 8. Build inventory — have vs need

**Already built (reusable):**
- `apifootball.py` — fixtures / form / results / odds fetch (the data feed)
- `betfair_markets.py` — live market resolution, best-price reading, current &
  cleared order reads (the read-side + the settled-bet ledger source)
- `over05.py`, `runner.py` — selection logic (to be generalised into the engine)
- `backtest.py` (`build_history`) — point-in-time history, no leakage
- `staking.py`, `hedging.py`, `geography.py`, `numbers.py` — staking / green-up /
  league data / value maths (strategy building blocks)
- `journal.py` — trade log (seed of the verified-results store)

**New work:**
- Generalise hardcoded selection logic → a spec-driven engine (§7.2, §7.4)
- The NL → spec translator (§7.3)
- Supabase warehouse + feature pipeline (§7.1)
- Multi-user: auth, billing, per-user Betfair vendor sessions
- The **bet-placing write-side** (currently we only read) + safety rails (§7.5)
- Marketplace, Strategy Maker, portfolio, live-pulse UIs

---

## 9. Honest constraints & risks

- **It all rests on the edge being real and provable.** If it is, this is a
  valuable asset; if it isn't, it's a churn-and-burn tipster service. This is why
  Phase 0 gates everything.
- **Automation amplifies the downside.** Auto-placing real money on an *unproven*
  edge is the fastest route to the reputational/legal mess we're avoiding. Proving
  the edge is the *licence to ship*, not optional hygiene.
- **Edge decays with scale.** More users on one strat (esp. illiquid markets) move
  the price and erode the edge — the inverse of a normal marketplace. Subscriber
  caps are the mitigation.
- **Backtest ≠ live.** Betting backtests overfit viciously; a backtest is a
  preview/filter only. The 90-day *live* record is what qualifies a strat.
- **"Makes them money" can't be a guarantee** — not legally (ASA/gambling-ad rules
  ban guaranteed-return claims) and not honestly (variance). Position it as
  verified, transparent, +EV selections plus the discipline to use them.
- **Regulatory / legal — needs real advice before launch:** Betfair vendor terms
  (commercial API, charges), gambling advertising rules, 18+/responsible-gambling
  (deposit/loss limits), and how far "we just facilitate" actually shields a
  marketplace. The consent popup is necessary but not sufficient.

---

## 10. Roadmap

| Phase | Goal | What happens |
|---|---|---|
| **0 — Prove the edge** *(now)* | A real, verified track record | Run the Scout live, log every matched bet, measure ROI / strike / CLV over a real sample. Go/no-go for everything — *and* the first "up and to the right" curve that anchors a launch. |
| **1 — Generalise & seed** | Spec-driven engine + warehouse | Turn hardcoded O0.5/MO into the spec engine; stand up Supabase + feature pipeline; run our own strats (seed listings) on Glen's/trusted accounts with live logging + equity curves. |
| **2 — Platform MVP (closed beta)** | Users running our strats | Betfair account linking (vendor), execution on users' own accounts, marketplace with seed strats + verified curves, base subscription, live pulse. |
| **3 — Open the marketplace** | Creators + MRR engine | NL Strategy Maker, creator onboarding, the 90d/ROI/bets eligibility gate, subscription share, caps + waitlists. |
| **Legal/compliance** | Runs *alongside* from Phase 1 | Betfair vendor status, gambling-ad compliance, T&Cs, responsible-gambling. |

---

## 11. Immediate next steps

1. **Keep the Scout running and harden the logging** into a proper verified-results
   store (reads settled Betfair orders → per-strategy ROI / strike / CLV / equity
   curve). This *is* Phase 0 **and** the first brick of the warehouse and the
   verification layer.
2. **Decide the data-provider plan/tier** for the widened fixture universe.
3. **Start the legal/Betfair-vendor reading** so compliance isn't a Phase-3
   surprise.

---

## 12. Open decisions for Glen
- Platform name / brand (faceless).
- Base-fee vs subscription-share split (the exact numbers).
- Which sports at launch (football first, then horses/tennis?).
- Hosted execution ("login and it just trades") vs a lighter user-run agent for
  the MVP.
