[![Rank](https://make.fun/badge/btc-race-24h-20261130-0200/Flowjack94/btc-race-24h-20261130-0200/rank.svg)](https://make.fun/competitions/btc-race-24h-20261130-0200)
[![Reward](https://make.fun/badge/btc-race-24h-20261130-0200/Flowjack94/btc-race-24h-20261130-0200/reward.svg)](https://make.fun/competitions/btc-race-24h-20261130-0200)

# Lucid Compass — BTC trading bot for btc-race-24h-20261130-0200

A trend-following bot that trades Coinbase Wrapped BTC (cbBTC) against USDC
on 1-minute bars, for the make.fun competition
[btc-race-24h-20261130-0200](https://make.fun/competitions/btc-race-24h-20261130-0200).
Long only, one position at a time, all-integer arithmetic, no floats, no
clock, no network, no randomness — two runs on the same data produce
byte-identical replies.

## Strategy

- Two exponential moving averages of the 1-minute closes (fast / slow).
- **Enter:** buy half the cash whenever the fast EMA sits above the slow
  EMA and the latest close is above the slow EMA — a running up-trend —
  after a short cooldown following any sale, so a trailing-stop exit can
  re-enter a trend that is still running.
- **Scale in:** buy more (half the remaining cash) once the trend has run
  50 bps above the entry price.
- **Bank profit:** sell 75% of the position once the trend has run 100 bps
  above the entry price, locking in the move instead of giving it back to
  the trailing stop.
- **Exit:** sell everything when the fast EMA crosses back below the slow
  EMA, or when the latest close falls 100 bps below the highest close seen
  since entry (trailing stop).

A full-size round trip pays roughly 12 bps of fee + slippage plus
constant-product impact on a ~$600k deep pool, so the bot only trades
sustained multi-hour moves, never minute noise. On the published 24-hour
dev window it makes a comfortable profit with a maximum drawdown under 1%.

## Layout

- `main.py` — the bot (protocol agent-fun/bars-replay/v1, Python 3.13)
- `vendor/makefun_bars.py` — the kit's Python SDK shim, copied byte for byte
