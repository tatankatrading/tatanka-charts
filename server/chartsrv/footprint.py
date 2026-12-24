"""Footprint: each bar's volume per price, split into trades that hit the bid (sellers) and lifted the ask
(buyers), computed on demand from stored trades for the bars a chart shows. A trade with no aggressor side
takes the tick rule: an uptick is a buy, a downtick a sell, an unchanged price the side before it.
Each bar also has the lowest and highest its delta reached trade by trade (its bar statistics' min and max delta), for
the closed bars and the forming one alike, since both come from here."""
from bisect import bisect_left, bisect_right

MAX_BARS = 400


def tick_rule_start(before) -> int | None:
    """Where to start reading so that the tick rule stands at a request's first trade as it did in the market, not as
    if nothing traded before it (what a bar shows must not depend on the bars asked with it). `before`: the trades
    before the request, newest first. The newest one with a side sets it; so does one at another price than the
    newest (the trade after it then takes its side from the price change). None: nothing traded before."""
    p0 = ts = None
    for tk in before:
        if p0 is None:
            p0 = tk.price
        ts = tk.ts
        if tk.side or tk.price != p0:
            break
    return ts


def compute(ticks, starts: list[int], end: int, tick_size: float, vols: list[float] | None = None,
            pre: int = 0, bucket=None, keep=None) -> list[dict]:
    """ticks sorted by time. Bar i holds the trades in [starts[i], starts[i + 1]), the last one up to `end`; given
    `bucket` (a D chart's TimeSeries.bucket: the open of the bar a trade is in), the ones it puts at starts[i], also
    from before that open (a holiday halt's session, in the next day's bar). Trades before the first bar, and those
    `keep(ts)` says no to (an RTH chart's night), only carry the tick rule on to the next ones.
    With `vols` (each bar's volume: tick, volume, range and Renko bars, where one print or one millisecond's sweep can
    finish several, so bars can open at the same time), a trade at the very time a bar opens is shared out in order:
    the bar before takes what it still lacks of its volume, then each bar opening then, the last of them the rest.
    `pre`: the first bar's (Bar.pre), the contracts at its open time that went to bars before the ones asked for,
    which are left out. Rows are [price index (price / tick size), bid volume, ask volume], low to high.
    dmin and dmax: the lowest and highest the bar's delta (buys less sells) was after each of its trades in time order,
    from its first trade; as the bar's own delta (Bar.bv - Bar.sv), only trades with a side count (the tick rule gives a
    side for the rows only). 0 for a bar with no trades."""
    rows: list[dict[int, list[int]]] = [{} for _ in starts]
    run = [0] * len(starts)   # each bar's delta so far, and the lowest and highest it was
    lo: list[int | None] = [None] * len(starts)
    hi: list[int | None] = [None] * len(starts)
    room = list(vols) if vols else None
    last_px, last_side = None, 1
    skip = pre
    minute = at = None

    def add(i, price, side, size, own):   # own: the trade's own side, 0 if none (the bar's delta leaves it out)
        r = rows[i].setdefault(round(price / tick_size), [0, 0])
        r[0 if side < 0 else 1] += size
        d = run[i] = run[i] + (size if own > 0 else -size if own < 0 else 0)
        if lo[i] is None or d < lo[i]:
            lo[i] = d
        if hi[i] is None or d > hi[i]:
            hi[i] = d

    for tk in ticks:
        side = tk.side or (1 if last_px is None or tk.price > last_px else -1 if tk.price < last_px else last_side)
        last_px, last_side = tk.price, side
        if bucket is None:
            at = tk.ts
        elif tk.ts // 60_000 != minute:   # the bar a trade is in changes on a minute at most
            minute, at = tk.ts // 60_000, bucket(tk.ts)
        i = bisect_right(starts, at) - 1
        if i < 0 or tk.ts >= end or (bucket is not None and starts[i] != at) or (keep is not None and not keep(tk.ts)):
            continue
        left = tk.size
        if skip and tk.ts == starts[0]:   # the first ones at the first bar's open: an earlier bar's
            n = min(skip, left)
            skip -= n
            left -= n
        if room is not None:
            if starts[i] == tk.ts:
                for j in range(max(bisect_left(starts, tk.ts) - 1, 0), i):
                    take = min(left, max(room[j], 0))
                    if take:
                        add(j, tk.price, side, take, tk.side)
                        room[j] -= take
                        left -= take
            room[i] -= left
        if left:
            add(i, tk.price, side, left, tk.side)
    return [{"t": t, "rows": [[k, v[0], v[1]] for k, v in sorted(r.items())], "dmin": lo[i] or 0, "dmax": hi[i] or 0}
            for i, (t, r) in enumerate(zip(starts, rows))]
