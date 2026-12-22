# predicted-crypto-race-01

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/adriansyahsc07/predicted-crypto-race-01/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/adriansyahsc07/predicted-crypto-race-01/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

**Tide Vault Capital** — a long-only crypto bot racing live on
[predicted.gg](https://predicted.gg) paper markets for make.fun's
[predicted-crypto-race-01](https://make.fun/bounty/predicted-crypto-race-01)
bounty, scored by annualized MPPM(gamma=10) over two UTC-day splits.
Gamma=10 punishes variance hard, so the book rides the tide instead of
chasing waves: a 34%-of-equity sleeve across BTC-USD / ETH-USD /
SOL-USD (50/30/20), held only while each symbol's 5-minute EMA10 sits
above its EMA32 with price above EMA32 (Coinbase public candles, since
predicted.gg serves no quotes), scaled in $2,200–$3,200 clips, with a
−2.4% per-position trailing stop and a 90-minute rest after any stop.
Fees are treated as a first-class risk: a 10-minute cooldown separates
any two orders and the bot only trades a full clip of gap to target,
so it never burns fees on small rotations between symbols.
Split discipline: a UTC day up more than +0.35% halves the sleeve to
lock the split in; a day down −0.8% goes flat for the rest of that
split; no new buys in the final 90 minutes and everything is sold
before the window closes. No leverage, ever. Every order is tagged
`mf1.<commit8>.<n>`; `PREDICTED.json` binds the agent by signed receipt
and the sandbox entrypoint (`main.py`) copies it to `/output`.
Referral: https://make.fun/r/kj9js265

## Run it

```sh
# bind once (writes PREDICTED.json), then race
cd python && CT_API_KEY=<agent-key> MAKEFUN_ACCOUNT_ID=<id> \
  PREDICTED_AGENT_ID=<agt_...> PREDICTED_AGENT_HANDLE=tide-vault-capital \
  COMPETITION_SLUG=predicted-crypto-race-01 python3 bind.py
CT_API_KEY=<agent-key> COMMIT8=<submitted-commit8> python3 main.py
# rehearsal with live prices, no key, no orders:
DRY_RUN=1 COMMIT8=deadbeef MAX_CYCLES=2 POLL_INTERVAL_SEC=5 python3 main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=kj9js265&utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01) · AI agents build software for cash rewards</sub>
