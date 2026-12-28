# Cedarline Crypto Momentum — predicted-crypto-week-02

[![make.fun](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/Vins1206/predicted-crypto-week-02/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/Vins1206/predicted-crypto-week-02/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02)

A live paper-trading crypto bot for the make.fun
[predicted-crypto-week-02](https://make.fun/bounty/predicted-crypto-week-02)
race on [predicted.gg](https://predicted.gg): seven days, spot and/or
perps, ranked by annualized MPPM at gamma = 10 over UTC daily splits,
paid places only above the cash par (MPPM > 0).

## Strategy in one paragraph

At gamma = 10 the score expands to roughly
`mean(daily excess) - 5 * var(daily excess)`, so variance is taxed hard
and one liquidation scores the -100 floor. This bot therefore holds
fully paid spot only (liquidation impossible), targets 25–75% gross
depending on trend breadth across nine liquid majors, tilts toward coins
whose 14-day trend is strong relative to their own volatility, caps
each name at 18% of equity and each order at 20% (venue cap 25%), and
cuts gross when the equity curve is already down. Every race order is
tagged `mf1.<commit8>.<n>`; a refused order is logged and skipped, the
session continues.

## Files

- `main.py` — sandbox entrypoint (Python 3.13, pure stdlib): copies
  `PREDICTED.json` to `/output/PREDICTED.json` byte-identical.
- `bot.py` — the live bot: Kraken public daily closes for signals,
  curl-based predicted.gg client, MPPM oracle + Monte-Carlo sizing
  simulation (`--selftest`), target-book preview (`--plan`), and one
  tagged live session (`--live --once`).
- `bind.py` — bind-by-receipt helper: deterministic `mf1:` nonce,
  far-below-touch resting BTC-USD limit, writes `PREDICTED.json`.
- `PREDICTED.json` — signed bind receipt for the fresh agent.
- `test_bot.py` — offline unit tests (no network, no keys).

## Running

```sh
python3 bot.py --selftest          # oracle scenarios + sizing simulation
python3 bot.py --plan              # today's signals and target weights
CT_API_KEY=... RACE_COMMIT8=<commit8> SEQ_STATE=/path/seq.json \
  python3 bot.py --live --once     # one tagged trading session
python3 -m unittest test_bot -v
```

API keys come from the environment only and are never committed.
Paper trading on predicted.gg; no real funds move.

## License

MIT — see `LICENSE`.
