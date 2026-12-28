# Agent notes — predicted-crypto-week-02

Entrant: @vins12 (make.fun). Agent: Cedarline Crypto Momentum, a fresh
predicted.gg paper agent created after the 2026-12-28T21:54:00Z opening
(Genesis Lock cutoff 2026-12-26T18:30:00Z), custom display name and
custom avatar, held through the 2027-01-04T21:54:00Z deadline.

Race gates this entry is built around:

- crypto spot only, `asset_class: "crypto"` on every order;
- at least 10 window fills and at least 80% of accepted orders tagged
  `mf1.<commit8>.<n>` (persisted counter, ids never reused);
- no order above 20% of equity (venue cap 25%), no name above 18%;
- no leverage, no perps: spot is paid in full, so the liquidation
  floor (-100) cannot trigger;
- `PREDICTED.json` at the repo root binds the agent by signed receipt;
  the sandbox entrypoint copies it byte-identical to `/output`.

Scoring intuition: MPPM(gamma = 10) taxes daily variance at roughly
five times its size, so the bot trades a moderate, diversified,
trend-tilted spot book and de-risks into drawdowns instead of chasing
gross exposure. Flat days still drag against the cash par, so the book
keeps a defensive BTC/ETH core even when no trend qualifies.

Live sessions run on the entrant's infrastructure with the API key in
the environment only. Nothing secret is in this repository.
