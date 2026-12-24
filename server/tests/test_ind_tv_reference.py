"""The source and moving average inputs checked against TradingView's own formulas, written here from Pine's reference
manual (ta.sma, ta.ema, ta.rma, ta.wma, ta.vwma, ta.stdev, ta.dev, ta.tr, ta.atr, ta.rsi, the hl2/hlc3/ohlc4/hlcc4
built-ins) and the built-in indicators' scripts (Bollinger Bands, Keltner Channels, RSI, CCI, MACD, ATR, Momentum, ROC,
Williams %R), not from ta.py: each new type and the Keltner band styles on the same bars, on the bars where TradingView
has a value. The warm-up bars are NinjaTrader's here (an average over the bars there are, where TradingView has none
yet), as the app's indicators have always been; an RSI's own first values differ the same way, so its smoothing line is
checked as the average of this RSI. web/ta.js gives the same values as ta.py (test_ta.py), so this holds for the chart."""
import math
from types import SimpleNamespace

import pytest

from chartsrv import ta
from test_ta import make_bars

BARS = [SimpleNamespace(**b) for b in make_bars(900, seed=23)]
NA = None


# ---- Pine, bar by bar: a series is a list, None where Pine has na ---------------------------------------------------------
def src(name):
    return {"open": lambda b: b.o, "high": lambda b: b.h, "low": lambda b: b.l, "close": lambda b: b.c,
            "hl2": lambda b: (b.h + b.l) / 2, "hlc3": lambda b: (b.h + b.l + b.c) / 3,
            "ohlc4": lambda b: (b.o + b.h + b.l + b.c) / 4, "hlcc4": lambda b: (b.h + b.l + 2 * b.c) / 4}[name]


def window(xs, i, n):
    w = xs[i - n + 1:i + 1] if i >= n - 1 else None
    return None if w is None or any(x is None for x in w) else w


def sma(xs, n):
    return [None if (w := window(xs, i, n)) is None else sum(w) / n for i in range(len(xs))]


def ema(xs, n):   # pine_ema: alpha = 2 / (length + 1); sum := na(sum[1]) ? src : alpha * src + (1 - alpha) * nz(sum[1])
    out, a, s = [], 2 / (n + 1), None
    for x in xs:
        s = None if x is None else x if s is None else a * x + (1 - a) * s
        out.append(s)
    return out


def rma(xs, n):   # pine_rma: alpha = 1 / length; sum := na(sum[1]) ? ta.sma(src, length) : alpha * src + (1 - alpha) * nz(sum[1])
    out, s, seed = [], None, sma(xs, n)
    for i, x in enumerate(xs):
        s = seed[i] if s is None else (1 / n) * x + (1 - 1 / n) * s
        out.append(s)
    return out


def wma(xs, n):   # pine_wma: weights length - i for the value i bars back, over their sum
    out = []
    for i in range(len(xs)):
        w = window(xs, i, n)
        out.append(None if w is None else sum((k + 1) * x for k, x in enumerate(w)) / (n * (n + 1) / 2))
    return out


def vwma(xs, vols, n):   # ta.sma(src * volume, length) / ta.sma(volume, length)
    a, b = sma([None if x is None else x * v for x, v in zip(xs, vols)], n), sma(vols, n)
    return [None if p is None or q in (None, 0) else p / q for p, q in zip(a, b)]


def stdev(xs, n):   # pine_stdev: the square root of the mean squared deviation from ta.sma (biased)
    m = sma(xs, n)
    return [None if m[i] is None else math.sqrt(sum((x - m[i]) ** 2 for x in window(xs, i, n)) / n) for i in range(len(xs))]


def dev(xs, n):   # pine_dev: the mean absolute deviation from ta.sma
    m = sma(xs, n)
    return [None if m[i] is None else sum(abs(x - m[i]) for x in window(xs, i, n)) / n for i in range(len(xs))]


def tr(bars):   # ta.tr(true): high - low where there is no close before
    return [b.h - b.l if i == 0 else max(b.h - b.l, abs(b.h - bars[i - 1].c), abs(b.l - bars[i - 1].c)) for i, b in enumerate(bars)]


def ma(kind, xs, n, bars=BARS):
    return {"sma": sma, "ema": ema, "rma": rma, "wma": wma}[kind](xs, n) if kind != "vwma" else vwma(xs, [b.v for b in bars], n)


def rsi(xs, n):   # ta.rsi: RMAs of the gains and losses; 100 with no loss, 0 with no gain
    ch = [None] + [xs[i] - xs[i - 1] for i in range(1, len(xs))]
    up, down = rma([None if c is None else max(c, 0) for c in ch], n), rma([None if c is None else -min(c, 0) for c in ch], n)
    return [None if u is None or d is None else 100 if d == 0 else 0 if u == 0 else 100 - 100 / (1 + u / d) for u, d in zip(up, down)]


# ---- the app's values -------------------------------------------------------------------------------------------------
def ours(kind, **p):
    spec = ta.IND[kind]
    params = {**{k: dv for k, dv, *_ in spec["params"]}, **p}
    r = ta.runner(kind, params)
    return [r.step(b) for b in BARS]


def col(vals, j):
    return [v[j] for v in vals]


def same(got, want, start=0, tol=1e-9):
    """From bar start, wherever TradingView has a value: equal to tol of the value (relative) or absolute near 0."""
    n = 0
    for i in range(start, len(want)):
        if want[i] is None:
            continue
        assert got[i] is not None and abs(got[i] - want[i]) <= tol * max(1.0, abs(want[i])), (i, got[i], want[i])
        n += 1
    assert n > len(want) // 2
    return n


SOURCES = ["open", "high", "low", "close", "hl2", "hlc3", "ohlc4", "hlcc4"]


@pytest.mark.parametrize("s", SOURCES)
def test_the_averages_of_each_source(s):
    xs = [src(s)(b) for b in BARS]
    same(col(ours("ema", len=21, src=s), 0), ema(xs, 21))
    same(col(ours("sma", len=50, src=s), 0), sma(xs, 50))
    same(col(ours("wma", len=14, src=s), 0), wma(xs, 14))
    same(col(ours("smma", len=14, src=s), 0), rma(xs, 14))
    same(col(ours("vwma", len=14, src=s), 0), vwma(xs, [b.v for b in BARS], 14))
    # Momentum, ROC and Williams %R of the source: src - src[length]; 100 * that / src[length]; 100 * (src - highest high)
    # / (highest high - lowest low)
    mom = [None if i < 10 else xs[i] - xs[i - 10] for i in range(len(xs))]
    same(col(ours("mom", len=10, src=s), 0), mom)
    same(col(ours("roc", len=9, src=s), 0), [None if i < 9 else 100 * (xs[i] - xs[i - 9]) / xs[i - 9] for i in range(len(xs))])
    hi = [None if i < 13 else max(b.h for b in BARS[i - 13:i + 1]) for i in range(len(BARS))]
    lo = [None if i < 13 else min(b.l for b in BARS[i - 13:i + 1]) for i in range(len(BARS))]
    same(col(ours("willr", len=14, src=s), 0), [None if h is None else 100 * (x - h) / (h - low) for x, h, low in zip(xs, hi, lo)])
    # RSI and CCI of the source (CCI: (src - ta.sma) / (0.015 * ta.dev)); RSI after NinjaTrader's first values die out
    same(col(ours("rsi", len=14, src=s), 0), rsi(xs, 14), start=400, tol=1e-7)
    m, d = sma(xs, 20), dev(xs, 20)
    same(col(ours("cci", len=20, src=s), 0), [None if a is None else (x - a) / (0.015 * e) for x, a, e in zip(xs, m, d)])


@pytest.mark.parametrize("basis", ["sma", "ema", "rma", "wma", "vwma"])
@pytest.mark.parametrize("s", ["close", "hl2", "ohlc4"])
def test_bollinger_with_each_basis(basis, s):
    """TradingView's: basis = ma(src, length, type), dev = mult * ta.stdev(src, length) (about the SMA, whatever the
    basis)."""
    xs = [src(s)(b) for b in BARS]
    got, mid, sd = ours("boll", len=20, dev=2, src=s, ma={"basis": basis}), ma(basis, xs, 20), stdev(xs, 20)
    want = [[None if m is None or e is None else m + k * 2 * e for m, e in zip(mid, sd)] for k in (1, 0, -1)]
    for j in range(3):
        same(col(got, j), want[j])


@pytest.mark.parametrize("bands", ["atr", "tr", "range"])
@pytest.mark.parametrize("basis", ["ema", "sma"])
@pytest.mark.parametrize("s", ["close", "hlc3", "ohlc4"])
def test_keltner_band_styles(bands, basis, s):
    """TradingView's: ma = esma(src, length) (EMA, or SMA without "Use exponential MA"); rangema = ta.atr(atrlength)
    for Average True Range, ta.tr(true) for True Range, ta.rma(high - low, length) for Range; ma +- rangema * mult."""
    xs = [src(s)(b) for b in BARS]
    mid = ema(xs, 20) if basis == "ema" else sma(xs, 20)
    rng = {"atr": rma(tr(BARS), 10), "tr": tr(BARS), "range": rma([b.h - b.l for b in BARS], 20)}[bands]
    got = ours("kelt", len=20, mult=2, src=s, ma={"basis": basis, "bands": bands}, atrLen=10)
    for j, k in enumerate((1, 0, -1)):
        same(col(got, j), [None if m is None or r is None else m + k * r * 2 for m, r in zip(mid, rng)])
    # an ATR length of its own
    got = ours("kelt", len=20, mult=2, src=s, ma={"basis": basis, "bands": "atr"}, atrLen=5)
    same(col(got, 0), [None if m is None or r is None else m + r * 2 for m, r in zip(mid, rma(tr(BARS), 5))])


def test_keltner_by_hand():
    """Three bars, close source, EMA(2) basis, multiplier 1: the true range from the close before (10 to 15 is 5, not 4),
    the range's RMA(2) seeded with its SMA, and TradingView's ATR(2) of the true range."""
    bars = [SimpleNamespace(t=0, o=10, h=11, l=9, c=10, v=1), SimpleNamespace(t=1, o=11, h=15, l=11, c=14, v=1),
            SimpleNamespace(t=2, o=14, h=14, l=12, c=13, v=1)]

    def run(**p):
        r = ta.runner("kelt", {"len": 2, "mult": 1, "src": "close", "ma": {"basis": "ema", **p.pop("ma", {})}, **p})
        return [r.step(b) for b in bars]
    e1 = 14 * 2 / 3 + 10 / 3
    e2 = 13 * 2 / 3 + e1 / 3
    assert [round(v[1], 12) for v in run(ma={"bands": "tr"})] == [10, round(e1, 12), round(e2, 12)]
    assert [round(v[0] - v[1], 12) for v in run(ma={"bands": "tr"})] == [2, 5, 2]            # 11 - 9; 15 - 10; 14 - 12
    assert [round(v[0] - v[1], 12) for v in run(ma={"bands": "range"})][1:] == [3, 2.5]      # SMA(2, 4) = 3, then (3 + 2) / 2
    assert [round(v[0] - v[1], 12) for v in run(ma={"bands": "atr"}, atrLen=2)][1:] == [3.5, 2.75]   # (2 + 5) / 2, then (3.5 + 2) / 2


@pytest.mark.parametrize("kind", ["sma", "bb", "ema", "rma", "wma", "vwma", "none"])
@pytest.mark.parametrize("osc", ["rsi", "cci"])
def test_the_smoothing_line_of_rsi_and_cci(kind, osc):
    """TradingView's Smoothing: ma(osc, length, type) for the line ("SMA + Bollinger Bands": the SMA, and the bands
    ta.stdev(osc, length) * BB StdDev either side), over the oscillator as drawn here. RSI's EMA is NinjaTrader's Avg,
    which starts from 50: the same once that has died out."""
    p = {"len": 14, "smooth": 9, "bbDev": 1.5} if osc == "rsi" else {"len": 20, "maLen": 9, "bbDev": 1.5}
    got = ours(osc, **p, ma={"smooth": kind})
    x = col(got, 0)
    if kind == "none":
        assert all(v[1:] == [None, None, None] for v in got)
        return
    line = sma(x, 9) if kind == "bb" else ma(kind, x, 9)
    same(col(got, 1), line, start=200 if osc == "rsi" and kind == "ema" else 0, tol=1e-9)
    if kind == "bb":
        sd = stdev(x, 9)
        same(col(got, 2), [None if m is None else m + 1.5 * e for m, e in zip(line, sd)])
        same(col(got, 3), [None if m is None else m - 1.5 * e for m, e in zip(line, sd)])
    else:
        assert all(v[2] is None and v[3] is None for v in got)


@pytest.mark.parametrize("osc_type", ["sma", "ema"])
@pytest.mark.parametrize("sig_type", ["sma", "ema"])
def test_macd_types(osc_type, sig_type):
    """TradingView's: fast_ma and slow_ma by the oscillator type, signal by its type, histogram = macd - signal."""
    xs = [(b.h + b.l) / 2 for b in BARS]
    f = sma if osc_type == "sma" else ema
    m = [None if a is None or b is None else a - b for a, b in zip(f(xs, 12), f(xs, 26))]
    sig = (sma if sig_type == "sma" else ema)(m, 9)
    got = ours("macd", src="hl2", ma={"osc": osc_type, "signal": sig_type})
    # an EMA signal over SMAs starts where they do in TradingView, here from the first bar (NinjaTrader's): the same once
    # that start has died out
    start = 200 if (osc_type, sig_type) == ("sma", "ema") else 0
    same(col(got, 0), m)
    same(col(got, 1), sig, start)
    same(col(got, 2), [None if a is None or b is None else a - b for a, b in zip(m, sig)], start)


@pytest.mark.parametrize("kind", ["rma", "sma", "ema", "wma"])
def test_atr_smoothing(kind):
    """TradingView's ATR: ma_function(ta.tr(true), length) by its Smoothing; RMA is NinjaTrader's (Wilder's)."""
    same(col(ours("atr", len=14, ma={"smooth": kind}), 0), ma(kind, tr(BARS), 14))


@pytest.mark.parametrize("kind", ["ema", "sma", "wma", "hma", "vwma", "dema", "tema", "smma", "boll", "rsi", "macd", "stochrsi",
                                  "willr", "mom", "roc", "linreg"])
def test_a_source_is_read_where_the_close_was(kind):
    """Each indicator that reads a source in place of the close, set to one, gives what it gives at the close on bars
    whose close is that source. (Keltner's and CCI's sources are checked against TradingView's formulas above.)"""
    for s in ("open", "high", "hl2", "hlcc4"):
        f = src(s)
        sub = [SimpleNamespace(t=b.t, o=b.o, h=b.h, l=b.l, c=f(b), v=b.v) for b in BARS]
        params = {k: dv for k, dv, *_ in ta.IND[kind]["params"]}
        a, b = ta.runner(kind, {**params, "src": s}), ta.runner(kind, {**params, "src": "close"})
        for x, y in zip(BARS, sub):
            u, v = a.step(x), b.step(y)
            assert all((p is None and q is None) or abs(p - q) <= 1e-9 * max(1.0, abs(q)) for p, q in zip(u, v)), (kind, s, u, v)
