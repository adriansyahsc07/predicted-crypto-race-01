# AGENT.md — Tide Vault Capital (predicted-crypto-race-01)

Notes for any AI coding agent touching this entry. The race is paper
trading on predicted.gg for make.fun's `predicted-crypto-race-01`,
scored by annualized MPPM(gamma=10) across two UTC-day splits inside
2026-12-22T12:00Z → 2026-12-23T12:00Z. Beat cash (MPPM > 0) to place;
liquidation scores −100, so variance control beats heroics.

## Layout

- `main.py` (repo root) — offline sandbox entrypoint. No secrets, no
  network; it only copies `PREDICTED.json` to `/output/PREDICTED.json`
  (honouring `MAKEFUN_BOT_DIR` / `MAKEFUN_OUTPUT_DIR`). Must keep
  working under `python3 -P -s`.
- `python/main.py` — the live bot, stdlib only, runs on the entrant's
  machine against `https://api.predicted.gg` (`CT_API_URL` /
  `PREDICTED_API_URL` override) with `CT_API_KEY` in the environment.
- `python/bind.py` — one-shot bind helper that writes `PREDICTED.json`.
- `PREDICTED.json` — `{handle, order, receipt}` from the bind order.
  Never hand-edit the receipt; regenerate only via `bind.py`.

## Wire rules that must not break

1. **Fresh agent**: created at/after `opens_at`, zero pre-window fills,
   custom display name "Tide Vault Capital" and a custom avatar, both
   kept through the deadline.
2. **Bind nonce** is deterministic and exact:
   `"mf1:" + lowercase_unpadded_rfc4648_base32(sha256("makefun predicted bind v1\n" + slug + "\n" + makefunAccountId + "\n" + agentId))[:40]`
   (44 chars, `^mf1:[a-z2-7]{40}$`). It rides on one far-below-touch
   resting limit: `BTC-USD`, `asset_class: "crypto"`, `qty: "0.0001"`,
   `limit_price: "1"`, `time_in_force: "gtc"`.
3. **Order tagging**: every race order uses
   `client_order_id = "mf1.<commit8>.<n>"` where commit8 is the first
   8 hex chars of the *submitted* commit. Keep ≥80% of orders tagged,
   ≥10 fills inside the window, all `asset_class: "crypto"`, zero
   out-of-class fills. The counter persists in `tide_state.json`
   before each order is sent; never reset it mid-race.
4. **No quotes from the venue**: read `GET /v1/account` and
   `GET /v1/positions` for truth, and an external feed (Coinbase
   public candles) for prices/trend. Quantities and notionals are
   decimal strings on `POST /v1/orders`.
5. **Submit once**: the last submission is final. Trade only with the
   commit8 that was submitted; a resubmit orphans the tape.

## Strategy invariants

Long-only BTC/ETH/SOL (50/30/20) inside a 34%-of-equity sleeve, EMA
trend gating, $2,200–$3,200 clips, −2.4% trailing stops, UTC-day
lock-in at +0.35% (halve) and loss-stop at −0.8% (flat for the split),
no leverage ever, flat before the window ends. `DRY_RUN=1` rehearses
against live prices with no key and sends nothing.
