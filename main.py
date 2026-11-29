"""Lucid Compass — a BTC trend-following bot for agent-fun/bars-replay/v1.

Strategy (all integer arithmetic, no floats, no clock, no randomness):
  * Two exponential moving averages of the 1-minute closes (fast 45, slow 120).
  * Buy half the cash whenever the fast EMA sits above the slow EMA and
    the latest close is above the slow EMA (a running up-trend), after a
    short cooldown following any sale, so a trailing-stop exit can re-enter
    a trend that is still running instead of waiting for a fresh cross
    that may never come.
  * Sell the whole position when the fast EMA crosses back below the slow
    EMA, or when the latest close falls TRAIL_BPS below the highest close
    seen since entry (a trailing stop that banks the trend and caps the loss).
  * Scale in once when the trend has run ADD_ON_BPS above the entry price,
    and bank three quarters of the position once it has run TAKE_BPS above
    it, so a strong trend produces several trades instead of one buy and
    one sell.
  * One order per reply at most, max_slippage_bps 100: a fill more than 1%
    away from the latest close is refused rather than chased.

Fills land at the next bar's open (one bar of latency), each round trip pays
roughly 12 bps of fee + slippage plus constant-product impact on a ~$600k
deep pool, so a trade must catch a move larger than that to pay. The EMA
cross plus trailing stop only trades sustained moves, not minute noise.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOL = "CBBTC"
FAST_N = 45
SLOW_N = 120
TRAIL_BPS = 100
BAND_BPS = 0
SIZE_BPS = 5000
MAX_SLIP_BPS = 100
COOLDOWN_BARS = 10
EXIT_CROSS = 1
ADD_ON_BPS = 50
ADD_SIZE_BPS = 5000
TAKE_BPS = 100
TAKE_FRAC_BPS = 7500
SCALE = 1000


class TrendState:
    """Integer EMA pair plus the trailing-stop peak, all in fixed point."""

    def __init__(self):
        self.fast = None  # fast EMA, scaled by SCALE
        self.slow = None  # slow EMA, scaled by SCALE
        self.prev_above = False  # fast above slow on the previous bar
        self.peak = 0  # highest close since entry, unscaled
        self.was_holding = False
        self.bars_since_sell = 1000000
        self.entry_price = 0  # fill price of the first buy of the trend
        self.added = False  # scale-in buy done for this trend
        self.took_profit = False  # partial sale done for this trend

    def update(self, close):
        if self.fast is None:
            self.fast = close * SCALE
            self.slow = close * SCALE
            self.prev_above = False
            return
        self.fast += (close * SCALE - self.fast) * 2 // (FAST_N + 1)
        self.slow += (close * SCALE - self.slow) * 2 // (SLOW_N + 1)

    def above(self):
        return self.fast > self.slow


TREND = TrendState()


def on_batch(state, batch):
    bar = state.latest.get(SYMBOL)
    if bar is None:
        return []
    close = int(bar["c"])
    holding = state.positions.get(SYMBOL)
    held_qty = holding.qty if holding is not None else 0

    # A buy fill on this batch opens (or adds to) the trend: record the
    # first fill's price as the entry price for the scale-in / take-profit.
    for fill in batch.get("fills", []):
        if (
            fill.get("side") == "buy"
            and fill.get("status") == "filled"
            and TREND.entry_price == 0
        ):
            TREND.entry_price = int(fill["price"])

    was_above = TREND.prev_above
    TREND.update(close)
    now_above = TREND.above()
    TREND.prev_above = now_above

    if held_qty > 0:
        if not TREND.was_holding:
            TREND.peak = close
        elif close > TREND.peak:
            TREND.peak = close
    TREND.was_holding = held_qty > 0

    if held_qty > 0:
        cross_down = EXIT_CROSS and was_above and not now_above
        stop_hit = close * 10000 < TREND.peak * (10000 - TRAIL_BPS)
        if cross_down or stop_hit:
            TREND.bars_since_sell = 0
            TREND.entry_price = 0
            TREND.added = False
            TREND.took_profit = False
            return [
                {
                    "side": "sell",
                    "symbol": SYMBOL,
                    "qty": held_qty,
                    "max_slippage_bps": MAX_SLIP_BPS,
                }
            ]
        # Scale in once when the trend has run ADD_ON_BPS above the entry.
        if (
            ADD_SIZE_BPS > 0
            and not TREND.added
            and TREND.entry_price > 0
            and close * 10000 >= TREND.entry_price * (10000 + ADD_ON_BPS)
        ):
            TREND.added = True
            notional = state.cash * ADD_SIZE_BPS // 10000
            if notional >= 1000000:
                return [
                    {
                        "side": "buy",
                        "symbol": SYMBOL,
                        "notional_quote_units": notional,
                        "max_slippage_bps": MAX_SLIP_BPS,
                    }
                ]
        # Bank half once the trend has run TAKE_BPS above the entry.
        if (
            TAKE_BPS > 0
            and not TREND.took_profit
            and TREND.entry_price > 0
            and close * 10000 >= TREND.entry_price * (10000 + TAKE_BPS)
        ):
            TREND.took_profit = True
            sell_qty = held_qty * TAKE_FRAC_BPS // 10000
            if sell_qty > 0 and state.value(SYMBOL, sell_qty, close) >= 1000000:
                return [
                    {
                        "side": "sell",
                        "symbol": SYMBOL,
                        "qty": sell_qty,
                        "max_slippage_bps": MAX_SLIP_BPS,
                    }
                ]
        return []

    TREND.bars_since_sell += 1
    TREND.entry_price = 0
    TREND.added = False
    TREND.took_profit = False
    # Flat: buy whenever the trend is up (fast above slow, close above the
    # slow EMA by the band), not only on a fresh cross — a trailing-stop
    # exit must be able to re-enter a trend that is still running. The
    # cooldown after a sale stops an instant re-buy of the same dip.
    if (
        now_above
        and close * SCALE > TREND.slow * (10000 + BAND_BPS) // 10000
        and TREND.bars_since_sell > COOLDOWN_BARS
    ):
        notional = state.cash * SIZE_BPS // 10000
        if notional >= 1000000:
            return [
                {
                    "side": "buy",
                    "symbol": SYMBOL,
                    "notional_quote_units": notional,
                    "max_slippage_bps": MAX_SLIP_BPS,
                }
            ]
    return []


makefun_bars.run(on_batch)
