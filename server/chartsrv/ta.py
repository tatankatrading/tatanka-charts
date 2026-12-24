"""Technical indicators as NinjaTrader 8 computes them, one bar at a time: the same formulas as the chart's
(web/ta.js), so an indicator alert fires on the value the chart shows; a test runs both on the same bars. A runner's
step(bar, commit) returns its outputs for a bar (anything with t, o, h, l, c, v); commit False is the forming bar's
value without moving on. Where NinjaTrader has no such indicator (SuperTrend, Ichimoku, relative volume) or its exact
code is not followed (SMMA's first bars, the regression channel's band), the usual definition is used, as
TradingView's. Trade dates and the clock are CME's (17:00 CT), as for every instrument charted live. TradingView's other
inputs (the source, moving average types and a few numbers, IND's src, ma and xp) are the chart's too, absent meaning the
indicator as NinjaTrader has it. Runners keep a source by its name, so a worker can take them pickled."""
import math
from datetime import date, datetime, timedelta

from .sessions import CT, fold_trade_date


def _zero(x: float) -> bool:   # NinjaTrader's ApproxCompare(0) == 0
    return abs(x) < 1e-10


class Buf:
    """A look-back series: at(0) the newest value, at(k) k bars before; kept to what the longest look-back needs."""

    def __init__(self, keep: int):
        self.a: list = []
        self.keep = max(2, keep)

    def push(self, x):
        self.a.append(x)

    def pop(self):
        self.a.pop()

    def at(self, k: int):
        return self.a[len(self.a) - 1 - k]

    def trim(self):
        if len(self.a) > 2 * self.keep + 256:
            del self.a[:len(self.a) - self.keep]


def _max(buf: Buf, m: int) -> float:
    x = -math.inf
    for k in range(m):
        x = max(x, buf.at(k))
    return x


def _min(buf: Buf, m: int) -> float:
    x = math.inf
    for k in range(m):
        x = min(x, buf.at(k))
    return x


# ---- NinjaTrader's EMA, SMA, RSI, ATR and MACD -----------------------------------------------------------------------
class Ema:
    def __init__(self, n):
        self.k, self.v = 2 / (1 + n), None

    def step(self, x, commit=True):
        v = x if self.v is None else x * self.k + (1 - self.k) * self.v
        if commit:
            self.v = v
        return v


class Sma:
    def __init__(self, n):
        self.n, self.buf, self.sum = n, [], 0.0

    def step(self, x, commit=True):
        k = len(self.buf)
        s = self.sum + x - (self.buf[k - self.n] if k >= self.n else 0)
        if commit:
            self.buf.append(x)
            self.sum = s
            if len(self.buf) > 4 * self.n + 64:
                del self.buf[:len(self.buf) - self.n]
        return s / min(k + 1, self.n)


class Rsi:
    def __init__(self, n, smooth=3):
        self.n, self.c1, self.i, self.prev = n, 2 / (1 + smooth), 0, 0.0
        self.sma_up, self.sma_down = Sma(n), Sma(n)
        self.avg_up = self.avg_down = self.avg = 0.0

    def step(self, x, commit=True):
        n, i = self.n, self.i
        up = 0.0 if i == 0 else max(x - self.prev, 0.0)
        down = 0.0 if i == 0 else max(self.prev - x, 0.0)
        s_up, s_down = self.sma_up.step(up, commit), self.sma_down.step(down, commit)
        avg_up, avg_down, avg, rsi = self.avg_up, self.avg_down, self.avg, None
        if i == 0:
            if n < 3:
                avg = 50.0
        elif i + 1 < n:
            if i + 1 == n - 1:
                avg = 50.0
        else:
            if i + 1 == n:
                avg_down, avg_up = s_down, s_up
            else:
                avg_down, avg_up = (avg_down * (n - 1) + down) / n, (avg_up * (n - 1) + up) / n
            rsi = 100.0 if avg_down == 0 else 100 - 100 / (1 + avg_up / avg_down)
            avg = self.c1 * rsi + (1 - self.c1) * avg
        if commit:
            self.i, self.prev, self.avg_up, self.avg_down, self.avg = i + 1, x, avg_up, avg_down, avg
        return (None, None) if rsi is None else (rsi, avg)


class Atr:
    def __init__(self, n):
        self.n, self.i, self.v, self.close = n, 0, 0.0, 0.0

    def step(self, b, commit=True):
        if self.i == 0:
            v = b.h - b.l
        else:
            m = min(self.i + 1, self.n)
            v = ((m - 1) * self.v + max(abs(b.l - self.close), b.h - b.l, abs(b.h - self.close))) / m
        if commit:
            self.i, self.v, self.close = self.i + 1, v, b.c
        return v


class Macd:
    """osc and signal: TradingView's Oscillator and Signal line MA types (sma or ema)."""

    def __init__(self, fast=12, slow=26, smooth=9, osc="ema", signal="ema"):
        self.fast, self.slow, self.avg = ma_run(osc, fast), ma_run(osc, slow), ma_run(signal, smooth)

    def step(self, x, commit=True):
        m = self.fast.step(x, commit) - self.slow.step(x, commit)
        a = self.avg.step(m, commit)
        return m, a, m - a


# ---- sources and moving averages ---------------------------------------------------------------------------------------
def _open(b):
    return b.o


def _high(b):
    return b.h


def _low(b):
    return b.l


def _c(b):
    return b.c


def _hl2(b):
    return (b.h + b.l) / 2


def _hlc3(b):
    return (b.h + b.l + b.c) / 3


def _ohlc4(b):
    return (b.o + b.h + b.l + b.c) / 4


def _hlcc4(b):
    return (b.h + b.l + b.c + b.c) / 4


# The price an indicator reads from a bar (TradingView's Source input), as the chart's IND_SRC.
SRC = {"open": _open, "high": _high, "low": _low, "close": _c, "hl2": _hl2, "hlc3": _hlc3, "ohlc4": _ohlc4, "hlcc4": _hlcc4}


class Wma:
    def __init__(self, n):
        self.n, self.x, self.i = n, Buf(n), 0

    def step(self, x, commit=True):
        self.x.push(x)
        back = min(self.n - 1, self.i)
        val, w = 0.0, 0
        for k in range(back, -1, -1):
            val += (k + 1) * self.x.at(back - k)
            w += k + 1
        if commit:
            self.i += 1
            self.x.trim()
        else:
            self.x.pop()
        return val / w


class Hma:
    def __init__(self, n):
        self.a, self.b, self.d = Wma(max(1, n // 2)), Wma(n), Wma(max(1, math.floor(math.sqrt(n))))

    def step(self, x, commit=True):
        return self.d.step(2 * self.a.step(x, commit) - self.b.step(x, commit), commit)


class Vwma:
    """The inputs weighted by their bar's volume (vol) over the last n bars (the input itself with no volume)."""

    def __init__(self, n):
        self.n, self.x, self.v, self.i = n, Buf(n), Buf(n), 0

    def step(self, x, commit=True, vol=0):
        self.x.push(x)
        self.v.push(vol)
        sv = sxv = 0.0
        for k in range(min(self.i, self.n - 1), -1, -1):
            sv += self.v.at(k)
            sxv += self.x.at(k) * self.v.at(k)
        if commit:
            self.i += 1
            self.x.trim()
            self.v.trim()
        else:
            self.x.pop()
            self.v.pop()
        return sxv / sv if sv > 0 else x


class Dema:
    def __init__(self, n):
        self.e1, self.e2 = Ema(n), Ema(n)

    def step(self, x, commit=True):
        a = self.e1.step(x, commit)
        return 2 * a - self.e2.step(a, commit)


class Tema:
    def __init__(self, n):
        self.e1, self.e2, self.e3 = Ema(n), Ema(n), Ema(n)

    def step(self, x, commit=True):
        a = self.e1.step(x, commit)
        b = self.e2.step(a, commit)
        return 3 * a - 3 * b + self.e3.step(b, commit)


class Smma:
    def __init__(self, n):
        self.n, self.sma, self.i, self.v = n, Sma(n), 0, 0.0

    def step(self, x, commit=True):
        s = self.sma.step(x, commit)
        v = s if self.i < self.n else (self.v * (self.n - 1) + x) / self.n
        if commit:
            self.i, self.v = self.i + 1, v
        return v


class _Volumed:
    """An average whose step takes no volume, as one that does: step(x, commit, vol)."""

    def __init__(self, run):
        self.run = run

    def step(self, x, commit=True, vol=0):
        return self.run.step(x, commit)


def ma_run(kind: str, n: int):
    """A moving average of any input by its type (the chart's maRun): step(x, commit, vol), vol the bar's volume (VWMA's
    weights); rma is SMMA, Wilder's."""
    if kind == "vwma":
        return Vwma(n)
    make = {"sma": Sma, "ema": Ema, "wma": Wma, "rma": Smma, "hma": Hma, "dema": Dema, "tema": Tema}.get(kind)
    if make is None:
        raise ValueError(f"no moving average {kind}")
    return _Volumed(make(n))


class Kama:
    """NinjaTrader's: the input over the first n bars, then a step of ((efficiency ratio * (fast - slow) + slow) ^ 2)
    toward it."""

    def __init__(self, n, fast, slow):
        self.n, self.f, self.s, self.x, self.i, self.v = n, 2 / (fast + 1), 2 / (slow + 1), Buf(n + 1), 0, 0.0

    def step(self, x, commit=True, vol=0):
        self.x.push(x)
        v = x
        if self.i >= self.n:   # the efficiency ratio: how far it went over n bars against how far it travelled
            noise = 0.0
            for k in range(self.n):
                noise += abs(self.x.at(k) - self.x.at(k + 1))
            v = self.v if noise == 0 else self.v + (abs(x - self.x.at(self.n)) / noise * (self.f - self.s) + self.s) ** 2 * (x - self.v)
        if commit:
            self.v = v
        _done(self, commit, self.x)
        return v


class MaCross:
    """Two moving averages of one type and source: [fast, slow]."""

    def __init__(self, fast, slow, src="close", kind="ema"):
        self.a, self.b, self.src = ma_run(kind, fast), ma_run(kind, slow), src

    def step(self, b, commit=True):
        x, v = SRC[self.src](b), b.v or 0
        return [self.a.step(x, commit, v), self.b.step(x, commit, v)]


class Tr:
    """The true range: the bar's range, from the close before where that is further (the first bar: its range)."""

    def __init__(self):
        self.i, self.pc = 0, 0.0

    def step(self, b, commit=True):
        tr = b.h - b.l if self.i == 0 else max(b.h - b.l, abs(b.h - self.pc), abs(b.l - self.pc))
        if commit:
            self.i, self.pc = self.i + 1, b.c
        return tr


class Smooth:
    """A smoothing line over an oscillator (TradingView's RSI and CCI Smoothing): none, a moving average of it over
    length bars, or SMA + Bollinger Bands (bb: the SMA, and dev standard deviations either side); from the oscillator's
    first value. [line, upper band, lower band]"""

    def __init__(self, kind, length, dev):
        self.kind, self.dev = kind, dev
        self.sd = StdDev(length) if kind == "bb" else None
        self.ma = None if kind in ("none", "bb") else ma_run(kind, length)

    def step(self, x, commit=True, vol=0):
        if x is None or self.kind == "none":
            return [None, None, None]
        if self.sd is not None:
            m, sd = self.sd.step(x, commit)
            return [m, m + self.dev * sd, m - self.dev * sd]
        return [self.ma.step(x, commit, vol), None, None]


# ---- bands and channels ------------------------------------------------------------------------------------------------
class StdDev:
    def __init__(self, n):
        self.n, self.x, self.sma, self.i = n, Buf(n), Sma(n), 0

    def step(self, x, commit=True):
        self.x.push(x)
        avg = self.sma.step(x, commit)
        sd = 0.0
        if self.i >= 1:
            s = 0.0
            for k in range(min(self.i, self.n - 1), -1, -1):
                d = self.x.at(k) - avg
                s += d * d
            sd = math.sqrt(s / min(self.i + 1, self.n))
        if commit:
            self.i += 1
            self.x.trim()
        else:
            self.x.pop()
        return avg, sd


class Bollinger:
    """basis: TradingView's Basis MA type for the middle; the standard deviation is about the SMA whatever it is."""

    def __init__(self, n, k, src="close", basis="sma"):
        self.sd, self.k, self.src = StdDev(n), k, src
        self.ma = None if basis == "sma" else ma_run(basis, n)

    def step(self, b, commit=True):
        x = SRC[self.src](b)
        avg, sd = self.sd.step(x, commit)
        m = avg if self.ma is None else self.ma.step(x, commit, b.v or 0)
        return [m + self.k * sd, m, m - self.k * sd]


class Keltner:
    """NinjaTrader's: SMA of the typical price +- k * SMA of the range. TradingView's inputs: the source, an EMA basis, and
    the bands' style: atr (an RMA of the true range over atr_len bars), tr (the bar's true range), range (an RMA of the
    range over n bars); nt: NinjaTrader's."""

    def __init__(self, n, k, src="hlc3", basis="sma", bands="nt", atr_len=10):
        self.typ, self.k, self.src, self.bands = ma_run(basis, n), k, src, bands
        self.rng = Sma(n) if bands == "nt" else Smma(n) if bands == "range" else Atr(atr_len) if bands == "atr" else Tr()

    def step(self, b, commit=True):
        mid = self.typ.step(SRC[self.src](b), commit, b.v or 0)
        off = (self.rng.step(b.h - b.l, commit) if self.bands in ("nt", "range") else self.rng.step(b, commit)) * self.k
        return [mid + off, mid, mid - off]


class Donchian:
    def __init__(self, n):
        self.n, self.h, self.l, self.i = n, Buf(n), Buf(n), 0

    def step(self, b, commit=True):
        self.h.push(b.h)
        self.l.push(b.l)
        m = min(self.i + 1, self.n)
        hi, lo = _max(self.h, m), _min(self.l, m)
        _done(self, commit, self.h, self.l)
        return [hi, (hi + lo) / 2, lo]


def _done(run, commit: bool, *bufs: Buf):
    """A step's end: kept (the bar count on, the buffers trimmed) or not (the forming bar's values taken back off)."""
    if commit:
        run.i += 1
        for b in bufs:
            b.trim()
    else:
        for b in bufs:
            b.pop()


# ---- oscillators -------------------------------------------------------------------------------------------------------
class Stoch:
    def __init__(self, period_k, smooth, period_d):
        self.n, self.h, self.l, self.i, self.fk = period_k, Buf(period_k), Buf(period_k), 0, 0.0
        self.k, self.d = Sma(smooth), Sma(period_d)

    def step(self, b, commit=True):
        self.h.push(b.h)
        self.l.push(b.l)
        m = min(self.i + 1, self.n)
        lo = _min(self.l, m)
        den = _max(self.h, m) - lo
        fk = (50.0 if self.i == 0 else self.fk) if _zero(den) else min(100.0, max(0.0, 100 * (b.c - lo) / den))
        k = self.k.step(fk, commit)
        d = self.d.step(k, commit)
        if commit:
            self.fk = fk
        _done(self, commit, self.h, self.l)
        return [k, d]


class StochRsi:
    def __init__(self, n, src="close"):
        self.n, self.src, self.rsi, self.r, self.i = n, src, Rsi(n, 1), Buf(n), 0

    def step(self, b, commit=True):
        r = self.rsi.step(SRC[self.src](b), commit)[0]
        self.r.push(r)
        lo, hi = math.inf, -math.inf
        for k in range(min(self.i, self.n - 1), -1, -1):
            v = self.r.at(k)
            if v is not None:
                lo, hi = min(lo, v), max(hi, v)
        v = None if r is None else (r - lo) / (hi - lo) if r != lo and hi != lo else 0.0
        _done(self, commit, self.r)
        return [v]


class WilliamsR:
    def __init__(self, n, src="close"):
        self.n, self.src, self.h, self.l, self.i = n, src, Buf(n), Buf(n), 0

    def step(self, b, commit=True):
        self.h.push(b.h)
        self.l.push(b.l)
        m = min(self.i + 1, self.n)
        hi = _max(self.h, m)
        den = hi - _min(self.l, m)
        _done(self, commit, self.h, self.l)
        return [-100 * (hi - SRC[self.src](b)) / (1 if den == 0 else den)]


class Cci:
    """With the source for the typical price, and TradingView's smoothing line: [CCI, line, upper band, lower band]."""

    def __init__(self, n, src="hlc3", kind="none", length=14, dev=2):
        self.n, self.src, self.t, self.sma, self.i, self.sm = n, src, Buf(n), Sma(n), 0, Smooth(kind, length, dev)

    def step(self, b, commit=True):
        typ = SRC[self.src](b)
        self.t.push(typ)
        avg = self.sma.step(typ, commit)
        v = 0.0
        if self.i > 0:
            mean = 0.0
            for k in range(min(self.i, self.n - 1), -1, -1):
                mean += abs(self.t.at(k) - avg)
            v = (typ - avg) / (1 if _zero(mean) else 0.015 * (mean / min(self.n, self.i + 1)))
        _done(self, commit, self.t)
        return [v, *self.sm.step(v, commit, b.v or 0)]


class RsiLine:
    """RSI of a source with its smoothing line: NinjaTrader's Avg (kind ema: an EMA(smooth) of RSI from 50), none, or
    TradingView's RSI-based MA over smooth bars (Smooth; bb: with Bollinger Bands dev wide). [RSI, line, upper, lower]"""

    def __init__(self, n, smooth, src="close", kind="ema", dev=2):
        self.r, self.src, self.nt = Rsi(n, smooth), src, kind == "ema"
        self.sm = None if self.nt else Smooth(kind, smooth, dev)

    def step(self, b, commit=True):
        rsi, avg = self.r.step(SRC[self.src](b), commit)
        return [rsi, avg, None, None] if self.nt else [rsi, *self.sm.step(rsi, commit, b.v or 0)]


class Momentum:
    def __init__(self, n, pct, src="close"):
        self.n, self.pct, self.src, self.x, self.i = n, pct, src, Buf(n + 1), 0

    def step(self, b, commit=True):
        c = SRC[self.src](b)
        self.x.push(c)
        old = self.x.at(min(self.i, self.n))
        v = (c - old) / old * 100 if self.pct else 0.0 if self.i == 0 else c - old
        _done(self, commit, self.x)
        return [v]


# ---- trend and volatility ----------------------------------------------------------------------------------------------
class Adx:
    def __init__(self, n):
        self.n, self.i = n, 0
        self.ph = self.pl = self.pc = self.str = self.sp = self.sm = self.adx = 0.0

    def step(self, b, commit=True):
        n = self.n
        dip = dim = 0.0
        if self.i == 0:
            s_tr, sp, sm, adx = b.h - b.l, 0.0, 0.0, 50.0
        else:
            dmm = max(self.pl - b.l, 0) if self.pl - b.l > b.h - self.ph else 0
            dmp = max(b.h - self.ph, 0) if b.h - self.ph > self.pl - b.l else 0
            tr = max(b.h - b.l, max(abs(b.h - self.pc), abs(b.l - self.pc)))
            if self.i < n:
                s_tr, sp, sm = self.str + tr, self.sp + dmp, self.sm + dmm
            else:
                s_tr = self.str - self.str / n + tr
                sp = self.sp - self.sp / n + dmp
                sm = self.sm - self.sm / n + dmm
            dip = 100 * (0 if _zero(s_tr) else sp / s_tr)
            dim = 100 * (0 if _zero(s_tr) else sm / s_tr)
            total = dip + dim
            adx = 50.0 if _zero(total) else ((n - 1) * self.adx + 100 * abs(dip - dim) / total) / n
        if commit:
            self.i += 1
            self.ph, self.pl, self.pc, self.str, self.sp, self.sm, self.adx = b.h, b.l, b.c, s_tr, sp, sm, adx
        return [adx, dip, dim]


class Psar:
    def __init__(self, acc, inc, mx):
        self.acc, self.inc, self.max, self.i = acc, inc, mx, 0
        self.h, self.l, self.s = Buf(4), Buf(4), None

    def step(self, b, commit=True):
        self.h.push(b.h)
        self.l.push(b.l)
        H, L = self.h.at, self.l.at
        s, value = dict(self.s) if self.s else None, None
        if self.i == 3:
            hi, lo = max(H(0), H(1), H(2)), min(L(0), L(1), L(2))
            long = H(0) > H(3)
            s = {"long": long, "xp": hi if long else lo, "af": self.acc, "prev": 0.0, "value": 0.0}
            value = s["value"] = s["xp"] + (-1 if long else 1) * ((hi - lo) * s["af"])
        elif self.i > 3:
            t = s["value"] + s["af"] * (s["xp"] - s["value"])
            if s["long"]:
                low = min(t, L(0), L(1))
                if L(0) > low:
                    t = low
            else:
                high = max(t, H(0), H(1))
                if H(0) < high:
                    t = high
            for x in (1, 2):
                if s["long"]:
                    if t > L(x):
                        t = L(x)
                elif t < H(x):
                    t = H(x)
            value = s["prev"] = t
            if (H(0) > s["xp"]) if s["long"] else (L(0) < s["xp"]):
                s["xp"] = H(0) if s["long"] else L(0)
                s["af"] = min(self.max, s["af"] + self.inc)
            if (L(0) < t or L(1) < t) if s["long"] else (H(0) > t or H(1) > t):
                r = s["xp"]
                if (s["prev"] > L(0)) if s["long"] else (s["prev"] < H(0)):
                    s["long"] = not s["long"]
                    s["af"] = self.acc
                    s["xp"] = H(0) if s["long"] else L(0)
                    s["prev"] = r
                else:
                    r = s["prev"]
                value = r
            s["value"] = value
        if commit:
            self.s = s
        _done(self, commit, self.h, self.l)
        return [value]


class SuperTrend:
    def __init__(self, n, factor):
        self.n, self.f, self.i, self.sum, self.atr, self.pc = n, factor, 0, 0.0, None, math.nan
        self.up = self.lo = self.st = None

    def step(self, b, commit=True):
        n = self.n
        tr = b.h - b.l if self.i == 0 else max(b.h - b.l, abs(b.h - self.pc), abs(b.l - self.pc))
        total, atr, up, lo, d, st = self.sum, None, None, None, None, None
        if self.i < n:
            total += tr
            if self.i == n - 1:
                atr = total / n
        else:
            atr = (self.atr * (n - 1) + tr) / n
        if atr is not None:
            src = (b.h + b.l) / 2
            pu = 0.0 if self.up is None else self.up
            pl = 0.0 if self.lo is None else self.lo
            up, lo = src + self.f * atr, src - self.f * atr
            lo = lo if lo > pl or self.pc < pl else pl
            up = up if up < pu or self.pc > pu else pu
            if self.atr is None:
                d = 1
            elif self.st == pu:
                d = -1 if b.c > up else 1
            else:
                d = 1 if b.c < lo else -1
            st = lo if d == -1 else up
        if commit:
            self.i += 1
            self.sum, self.atr, self.pc, self.up, self.lo, self.st = total, atr, b.c, up, lo, st
        return [st, d]


class Ichimoku:
    def __init__(self, conv, base, span, disp):
        self.p, self.shift, self.i = (conv, base, span), max(0, disp - 1), 0
        keep = max(conv, base, span)
        self.h, self.l, self.a, self.b = Buf(keep), Buf(keep), Buf(self.shift + 1), Buf(self.shift + 1)

    def _mid(self, n):
        return None if self.i + 1 < n else (_max(self.h, n) + _min(self.l, n)) / 2

    def step(self, b, commit=True):
        self.h.push(b.h)
        self.l.push(b.l)
        conv, base, span = self.p
        t, k, sb = self._mid(conv), self._mid(base), self._mid(span)
        sa = None if t is None or k is None else (t + k) / 2
        self.a.push(sa)
        self.b.push(sb)
        shown = lambda buf: buf.at(self.shift) if self.i >= self.shift else None   # noqa: E731
        out = [t, k, shown(self.a), shown(self.b), sa, sb]
        _done(self, commit, self.h, self.l, self.a, self.b)
        return out


class Aroon:
    """100 * (n - bars since the highest high, or lowest low, of the last n + 1 bars) / n, the newest of equals; none on
    the first bar. [up, down]"""

    def __init__(self, n):
        self.n, self.h, self.l, self.i = n, Buf(n + 1), Buf(n + 1), 0

    def step(self, b, commit=True):
        self.h.push(b.h)
        self.l.push(b.l)
        m, kh, kl = min(self.i, self.n), 0, 0
        for k in range(1, m + 1):
            if self.h.at(k) > self.h.at(kh):
                kh = k
            if self.l.at(k) < self.l.at(kl):
                kl = k
        _done(self, commit, self.h, self.l)
        return [100 * (m - kh) / m, 100 * (m - kl) / m] if m else [None, None]


class Chop:
    """Choppiness Index: 100 * log10(sum of the true ranges / (highest high - lowest low)) / log10(n) over n bars; none
    before n bars or with no range."""

    def __init__(self, n):
        self.n, self.tr, self.t, self.h, self.l, self.i = n, Tr(), Buf(n), Buf(n), Buf(n), 0

    def step(self, b, commit=True):
        self.t.push(self.tr.step(b, commit))
        self.h.push(b.h)
        self.l.push(b.l)
        v = None
        if self.i + 1 >= self.n:
            total = 0.0
            for k in range(self.n - 1, -1, -1):
                total += self.t.at(k)
            rng = _max(self.h, self.n) - _min(self.l, self.n)
            if not _zero(rng):
                v = 100 * math.log10(total / rng) / math.log10(self.n)
        _done(self, commit, self.t, self.h, self.l)
        return [v]


class BandWidth:
    """Bollinger BandWidth: (upper - lower) / middle in percent, and its highest and lowest of the last `look` bars (this
    one too); none where the middle is 0. The bands of fewer than n bars are narrower than any real ones (the first bar's:
    0), so the highest and lowest count from the nth bar on. [BandWidth, highest, lowest]"""

    def __init__(self, n, k, src="close", look=125):
        self.n, self.b, self.look, self.w, self.i = n, Bollinger(n, k, src), look, Buf(look), 0

    def step(self, b, commit=True):
        u, m, lo = self.b.step(b, commit)
        w = None if _zero(m) else (u - lo) / m * 100
        self.w.push(None if self.i + 1 < self.n else w)
        hi, low = -math.inf, math.inf
        for k in range(min(self.i, self.look - 1), -1, -1):
            x = self.w.at(k)
            if x is not None:
                hi, low = max(hi, x), min(low, x)
        _done(self, commit, self.w)
        return [w, None, None] if w is None or hi < low else [w, hi, low]


class Squeeze:
    """The squeeze (John Carter's TTM Squeeze, as StockCharts and the common TradingView script work it out): on while the
    Bollinger Bands are inside the Keltner Channels, both about the SMA(n) of the close; the momentum: the linear
    regression's last point, over n bars, of the close less the middle of the n-bar high-low midpoint and that SMA.
    [momentum, 1 on or 0 off (none before n bars)]"""

    def __init__(self, n, dev, mult):
        self.n, self.dev, self.mult, self.i = n, dev, mult, 0
        self.sd, self.tr, self.atr, self.h, self.l, self.w, self.s = StdDev(n), Tr(), Sma(n), Buf(n), Buf(n), Wma(n), Sma(n)

    def step(self, b, commit=True):
        self.h.push(b.h)
        self.l.push(b.l)
        avg, sd = self.sd.step(b.c, commit)
        atr, m = self.atr.step(self.tr.step(b, commit), commit), min(self.i + 1, self.n)
        d = b.c - ((_max(self.h, m) + _min(self.l, m)) / 2 + avg) / 2
        v = 3 * self.w.step(d, commit) - 2 * self.s.step(d, commit)   # the least-squares line's value at its newest point
        on = None if self.i + 1 < self.n else 1 if self.dev * sd < self.mult * atr else 0
        _done(self, commit, self.h, self.l)
        return [v, on]


# ---- volume ------------------------------------------------------------------------------------------------------------
class Obv:
    def __init__(self):
        self.i, self.v, self.pc = 0, 0.0, 0.0

    def step(self, b, commit=True):
        vol = b.v or 0
        v = 0.0 if self.i == 0 else self.v + vol if b.c > self.pc else self.v - vol if b.c < self.pc else self.v
        if commit:
            self.i, self.v, self.pc = self.i + 1, v, b.c
        return [v]


class Mfi:
    def __init__(self, n):
        self.n, self.pos, self.neg, self.i, self.pt = n, Buf(n), Buf(n), 0, 0.0

    def step(self, b, commit=True):
        typ = (b.h + b.l + b.c) / 3
        flow = typ * (b.v or 0)
        self.pos.push(flow if self.i > 0 and typ > self.pt else 0)
        self.neg.push(flow if self.i > 0 and typ < self.pt else 0)
        v = 50.0
        if self.i > 0:
            p = q = 0.0
            for k in range(min(self.i, self.n - 1), -1, -1):
                p += self.pos.at(k)
                q += self.neg.at(k)
            v = 50.0 if _zero(q) else 100 - 100 / (1 + p / q)
        if commit:
            self.pt = typ
        _done(self, commit, self.pos, self.neg)
        return [v]


def _flow(b) -> float:
    """The money flow volume of a bar: its volume times where the close is in its range (1 at the high, -1 at the low; 0
    with no range)."""
    return 0 if b.h == b.l else (b.c - b.l - (b.h - b.c)) / (b.h - b.l) * (b.v or 0)


class Adl:
    """Accumulation/Distribution: the running total of the money flow volume, from the first bar."""

    def __init__(self):
        self.v = 0.0

    def step(self, b, commit=True):
        v = self.v + _flow(b)
        if commit:
            self.v = v
        return [v]


class Cmf:
    """Chaikin Money Flow: the money flow volume of the last n bars over their volume; none with no volume."""

    def __init__(self, n):
        self.n, self.f, self.v, self.i = n, Buf(n), Buf(n), 0

    def step(self, b, commit=True):
        self.f.push(_flow(b))
        self.v.push(b.v or 0)
        f = v = 0.0
        for k in range(min(self.i, self.n - 1), -1, -1):
            f += self.f.at(k)
            v += self.v.at(k)
        _done(self, commit, self.f, self.v)
        return [f / v if v > 0 else None]


class VolMa:
    def __init__(self, n):
        self.e = Ema(n)

    def step(self, b, commit=True):
        return [self.e.step(b.v or 0, commit)]


def clock_minute(t: int) -> int:
    """The minute of the day a bar starts, Chicago time."""
    d = datetime.fromtimestamp(t / 1000, CT)
    return d.hour * 60 + d.minute


class RelVol:
    """The same bar is the one starting in the same minute of the day, on a seconds chart in the same second (its own
    slot), as web/ta.js TaRelVolRun."""

    def __init__(self, n, seconds=False):
        self.n, self.seconds, self.seen = n, seconds, {}

    def step(self, b, commit=True):
        key = clock_minute(b.t) * 60 + (b.t // 1000 % 60 if self.seconds else 0)
        past = self.seen.get(key, [])
        avg = sum(past) / len(past) if past else 0
        if commit:
            self.seen[key] = (past + [b.v or 0])[-self.n:]
        return [(b.v or 0) / avg if avg > 0 else None]


# ---- levels ------------------------------------------------------------------------------------------------------------
def trade_date(t: int) -> date:
    """The CME trade date of a bar: a 17:00 CT open trades on the next day."""
    return datetime.fromtimestamp(t / 1000 + 7 * 3600, CT).date()


def period_key(rng: str, t: int, group: str | None = None) -> str:
    d = fold_trade_date(trade_date(t), group)   # a holiday halt's short session: the next trade date's (CME's daily bars)
    if rng == "Monthly":
        return d.isoformat()[:7]
    if rng != "Weekly":
        return d.isoformat()
    return (d - timedelta(days=d.weekday())).isoformat()


def _floor(h, lo, c, o=None, now=None):   # o: the period before's open; now: this one's
    p, r = (h + lo + c) / 3, h - lo
    return [p, 2 * p - lo, p + r, p + 2 * r, 2 * p - h, p - r, p - 2 * r]


def _fib(h, lo, c, o=None, now=None):
    p, r = (h + lo + c) / 3, h - lo
    return [p, p + 0.382 * r, p + 0.618 * r, p + r, p - 0.382 * r, p - 0.618 * r, p - r]


def _woodie(h, lo, c, o, now):
    p, r = (h + lo + 2 * now) / 4, h - lo
    return [p, 2 * p - lo, p + r, h + 2 * (p - lo), 2 * p - h, p - r, lo - 2 * (h - p)]


def _demark(h, lo, c, o, now=None):   # one resistance and one support
    x = h + 2 * lo + c if c < o else 2 * h + lo + c if c > o else h + lo + 2 * c
    return [x / 4, x / 2 - lo, None, None, x / 2 - h, None, None]


def _camarilla(h, lo, c, o=None, now=None):
    r = (h - lo) * 1.1
    return [c + r / 12, c + r / 6, c + r / 4, c + r / 2, c - r / 12, c - r / 6, c - r / 4, c - r / 2]


class Pivots:
    def __init__(self, rng, kind, group=None):
        self.rng, self.f = rng, {"floor": _floor, "fib": _fib, "woodie": _woodie, "demark": _demark, "camarilla": _camarilla}[kind]
        self.n, self.cur, self.lv = 8 if kind == "camarilla" else 7, None, None
        self.group = group   # the instrument's holiday group (sessions); None: every session a day of its own

    def step(self, b, commit=True):
        k = period_key(self.rng, b.t, self.group)
        cur, lv = self.cur, self.lv
        if cur is None or cur[0] != k:
            if cur is not None:
                lv = self.f(cur[1], cur[2], cur[3], cur[4], b.o)
            cur = (k, b.h, b.l, b.c, b.o)
        else:
            cur = (k, max(cur[1], b.h), min(cur[2], b.l), b.c, cur[4])
        if commit:
            self.cur, self.lv = cur, lv
        return list(lv) if lv else [None] * self.n


class Adr:
    """The average range (ADR on daily bars): the mean high to low of the n bars before this one, and lines that share of
    it above and below this bar's open, the close before, or (range) above its low and below its high so far; how much of
    the average this bar has used. No lines where the average is 0 (bars of one price). [high, low, inner high, inner low,
    average, used %]"""

    def __init__(self, n, frm="open", mult=1, inner=0.5):
        self.n, self.frm, self.k, self.r, self.i, self.pc = n, frm, (mult, inner), Buf(n), 0, 0.0

    def step(self, b, commit=True):
        m, out = min(self.i, self.n), [None] * 6
        if m:
            total = 0.0
            for k in range(m):
                total += self.r.at(k)
            adr, base = total / m, self.pc if self.frm == "close" else b.o
            for j, x in enumerate(self.k if not _zero(adr) else ()):
                if self.frm == "range":
                    if not j:
                        out[0], out[1] = b.l + x * adr, b.h - x * adr
                else:
                    out[2 * j], out[2 * j + 1] = base + x * adr, base - x * adr
            out[4] = adr
            if not _zero(adr):
                out[5] = 100 * (b.h - b.l) / adr
        if commit:
            self.i, self.pc = self.i + 1, b.c
            self.r.push(b.h - b.l)
            self.r.trim()
        return out


class Swing:
    """Swing highs and lows (NinjaTrader's Swing, TradingView's Williams Fractals): a bar whose high is above the n before
    it and not below the n after it (the first of equals), its low the other way. Final once the nth bar after it has
    closed; the forming bar never makes one. [last swing high, last swing low]"""

    def __init__(self, n):
        self.n, self.h, self.l, self.i, self.hi, self.lo = n, Buf(2 * n + 1), Buf(2 * n + 1), 0, None, None

    def step(self, b, commit=True):
        if not commit:
            return [self.hi, self.lo]
        self.h.push(b.h)
        self.l.push(b.l)
        n = self.n
        if self.i >= 2 * n:
            c, d = self.h.at(n), self.l.at(n)
            if all(self.h.at(k) <= c and self.h.at(2 * n - k) < c for k in range(n)):
                self.hi = c
            if all(self.l.at(k) >= d and self.l.at(2 * n - k) > d for k in range(n)):
                self.lo = d
        _done(self, True, self.h, self.l)
        return [self.hi, self.lo]


def _back(move, size) -> bool:
    """Came back the size or more, whatever 0.01 ticks round to."""
    return size > 1e-9 and move >= size - 1e-9


class ZigZag:
    """From one turn to the next, a turn being an extreme that price has come back from by the reversal size: `size`
    average true ranges (atr: the ATR as it was at the extreme's bar), percent of the extreme, or points. Final once a
    later bar has closed that has come back that far; a bar that goes past the extreme moves it and is not looked at for
    the way back. The forming bar makes none. In average true ranges it starts at the ATR's nth bar; bars of one price turn
    nothing (a size of 0). [last final top, last final bottom]"""

    def __init__(self, size, by="atr", atr_len=14):
        self.size, self.by, self.atr, self.i = size, by, Atr(atr_len) if by == "atr" else None, 1 - atr_len if by == "atr" else 0
        self.dir, self.a, self.z, self.top, self.bot = 0, None, None, None, None   # a, z: the top and bottom so far (price, size)

    def step(self, b, commit=True):
        if not commit:
            return [self.top, self.bot]
        atr = self.atr.step(b) if self.atr else 0.0
        if self.i < 0:
            self.i += 1
            return [None, None]

        def at(p):
            return p, self.size * atr if self.by == "atr" else abs(p) * self.size / 100 if self.by == "percent" else self.size
        if self.dir == 0:
            a0, z0 = self.a, self.z
            if self.a is None or b.h > self.a[0]:
                self.a = at(b.h)
            if self.z is None or b.l < self.z[0]:
                self.z = at(b.l)
            if z0 is not None and self.z is z0 and _back(b.h - z0[0], z0[1]):
                self.bot, self.dir, self.a = z0[0], 1, at(b.h)
            elif a0 is not None and self.a is a0 and _back(a0[0] - b.l, a0[1]):
                self.top, self.dir, self.z = a0[0], -1, at(b.l)
        elif self.dir == 1:
            if b.h > self.a[0]:
                self.a = at(b.h)
            elif _back(self.a[0] - b.l, self.a[1]):
                self.top, self.dir, self.z = self.a[0], -1, at(b.l)
        elif b.l < self.z[0]:
            self.z = at(b.l)
        elif _back(b.h - self.z[0], self.z[1]):
            self.bot, self.dir, self.a = self.z[0], 1, at(b.h)
        return [self.top, self.bot]


class Regression:
    def __init__(self, n, width, src="close"):
        self.n, self.w, self.src, self.x, self.i = n, width, src, Buf(n), 0

    def step(self, b, commit=True):
        self.x.push(SRC[self.src](b))
        m = min(self.i + 1, self.n)
        sx = sy = sxy = sxx = 0.0
        for j in range(m):
            y = self.x.at(m - 1 - j)
            sx += j
            sy += y
            sxy += j * y
            sxx += j * j
        den = m * sxx - sx * sx
        slope = 0.0 if den == 0 else (m * sxy - sx * sy) / den
        icpt = (sy - slope * sx) / m
        ss = 0.0
        for j in range(m):
            r = self.x.at(m - 1 - j) - (icpt + slope * j)
            ss += r * r
        end = icpt + slope * (m - 1)
        band = self.w * math.sqrt(ss / m)
        _done(self, commit, self.x)
        return [end, end + band, end - band, slope, band, m]


# ---- the indicators: their settings (as the chart's, web/ta.js IND_DEFS) and lines ----------------------------------
# params: (key, default, low, high, kind): kind "int", a decimal step, or a tuple of choices. TradingView's other
# inputs, each kept only when set: src, the default source of one that reads a source (SRC); ma: its moving average
# types, {slot: (default, ((type, short), ...))} (short: what its name adds when picked); xp: more numbers, (key, default,
# low, high, kind, on). on ((slot, types), on xp and lines): used, drawn only with those types.
# How its lines move, for alerts (ind_alerts._State.fair): final, a level that jumps to a new turn as a bar closes; opens,
# levels that change as a day, week or month opens; period, lines that start anew with each of its own bars (ADR); of, its
# line that others are the extremes of, the bar itself among them (BandWidth's highest and lowest); no_alert: why it has none.
_ADR_IN = ("from", ("open", "close"))   # the inner lines: not from the low and high so far
_PIVOT_R3 = ("kind", ("floor", "fib", "woodie"))   # DeMark has one resistance and one support
PIVOT_RANGE = ("range", "Daily", None, None, ("Daily", "Weekly", "Monthly"))
_P = lambda d=14, lo=1, hi=500: [("len", d, lo, hi, "int")]   # noqa: E731
_BAND = ["upper", "middle", "lower"]
_MA5 = (("sma", "SMA"), ("ema", "EMA"), ("rma", "RMA"), ("wma", "WMA"), ("vwma", "VWMA"))
_SMOOTH = (("none", ""), ("sma", "SMA"), ("bb", "SMA+BB"), ("ema", "EMA"), ("rma", "RMA"), ("wma", "WMA"), ("vwma", "VWMA"))
_SMOOTHED, _BANDS = ("smooth", ("sma", "bb", "ema", "rma", "wma", "vwma")), ("smooth", ("bb",))
_BB_DEV = ("bbDev", 2, 0.1, 10, 0.1, _BANDS)
_SMOOTH_ON = {"avg": _SMOOTHED, "bbu": _BANDS, "bbl": _BANDS}   # the lines drawn only with a smoothing type
_SRC = {"src": "close"}
IND = {
    "ema": {"name": "EMA", "params": _P(21, 1, 2000), "lines": ["v"], **_SRC, "make": lambda p: _ma("ema", p)},
    "sma": {"name": "SMA", "params": _P(50, 1, 2000), "lines": ["v"], **_SRC, "make": lambda p: _ma("sma", p)},
    "wma": {"name": "WMA", "params": _P(14), "lines": ["v"], **_SRC, "make": lambda p: _ma("wma", p)},
    "hma": {"name": "HMA", "params": _P(21, 2), "lines": ["v"], **_SRC, "make": lambda p: _ma("hma", p)},
    "vwma": {"name": "VWMA", "params": _P(14), "lines": ["v"], **_SRC, "make": lambda p: _ma("vwma", p)},
    "dema": {"name": "DEMA", "params": _P(14), "lines": ["v"], **_SRC, "make": lambda p: _ma("dema", p)},
    "tema": {"name": "TEMA", "params": _P(14), "lines": ["v"], **_SRC, "make": lambda p: _ma("tema", p)},
    "smma": {"name": "SMMA", "params": _P(14), "lines": ["v"], **_SRC, "make": lambda p: _ma("rma", p)},
    "kama": {"name": "KAMA", "params": _P(10), "lines": ["v"], **_SRC, "xp": [("fast", 2, 1, 125, "int", None), ("slow", 30, 1, 500, "int", None)],
             "make": lambda p: _close(Kama(p["len"], p["fast"], p["slow"]), p["src"])},
    "macross": {"name": "MA cross", "params": [("fast", 9, 1, 500, "int"), ("slow", 21, 1, 500, "int")], "lines": ["fast", "slow"], **_SRC,
                "ma": {"type": ("ema", (("ema", ""), ("sma", "SMA"), ("rma", "RMA"), ("wma", "WMA"), ("vwma", "VWMA"), ("hma", "HMA")))},
                "make": lambda p: MaCross(p["fast"], p["slow"], p["src"], p["ma"]["type"])},
    "boll": {"name": "Bollinger", "params": _P(14) + [("dev", 2, 0.1, 10, 0.1)], "lines": _BAND, **_SRC,
             "ma": {"basis": ("sma", _MA5)}, "make": lambda p: Bollinger(p["len"], p["dev"], p["src"], p["ma"]["basis"])},
    "kelt": {"name": "Keltner", "params": _P(10) + [("mult", 1.5, 0.1, 10, 0.1)], "lines": _BAND, "src": "hlc3",
             "ma": {"basis": ("sma", (("sma", "SMA"), ("ema", "EMA"))), "bands": ("nt", (("nt", ""), ("atr", "ATR"), ("tr", "TR"), ("range", "Range")))},
             "xp": [("atrLen", 10, 1, 500, "int", ("bands", ("atr",)))],
             "make": lambda p: Keltner(p["len"], p["mult"], p["src"], p["ma"]["basis"], p["ma"]["bands"], p["atrLen"])},
    "donch": {"name": "Donchian", "params": _P(14), "lines": ["upper", "mean", "lower"], "make": lambda p: Donchian(p["len"])},
    "rsi": {"name": "RSI", "params": [("len", 14, 2, 500, "int"), ("smooth", 3, 1, 200, "int")], "lines": ["rsi", "avg", "bbu", "bbl"],
            **_SRC, "ma": {"smooth": ("ema", _SMOOTH)}, "xp": [_BB_DEV], "on": _SMOOTH_ON,
            "make": lambda p: RsiLine(p["len"], p["smooth"], p["src"], p["ma"]["smooth"], p["bbDev"])},
    "macd": {"name": "MACD", "params": [("fast", 12, 1, 500, "int"), ("slow", 26, 1, 500, "int"), ("smooth", 9, 1, 500, "int")],
             "lines": ["macd", "avg", "diff"], **_SRC,
             "ma": {"osc": ("ema", (("sma", "SMA"), ("ema", "EMA"))), "signal": ("ema", (("sma", "SMA signal"), ("ema", "EMA signal")))},
             "make": lambda p: _close(Macd(p["fast"], p["slow"], p["smooth"], p["ma"]["osc"], p["ma"]["signal"]), p["src"], many=True)},
    "stoch": {"name": "Stochastics", "params": [("k", 14, 1, 500, "int"), ("smooth", 3, 1, 200, "int"), ("d", 7, 1, 200, "int")],
              "lines": ["k", "d"], "make": lambda p: Stoch(p["k"], p["smooth"], p["d"])},
    "stochrsi": {"name": "StochRSI", "params": _P(14, 2), "lines": ["v"], **_SRC, "make": lambda p: StochRsi(p["len"], p["src"])},
    "willr": {"name": "Williams %R", "params": _P(), "lines": ["v"], **_SRC, "make": lambda p: WilliamsR(p["len"], p["src"])},
    "cci": {"name": "CCI", "params": _P(), "lines": ["v", "avg", "bbu", "bbl"], "src": "hlc3", "ma": {"smooth": ("none", _SMOOTH)},
            "xp": [("maLen", 14, 1, 500, "int", _SMOOTHED), _BB_DEV], "on": _SMOOTH_ON,
            "make": lambda p: Cci(p["len"], p["src"], p["ma"]["smooth"], p["maLen"], p["bbDev"])},
    "mom": {"name": "Momentum", "params": _P(), "lines": ["v"], **_SRC, "make": lambda p: Momentum(p["len"], False, p["src"])},
    "roc": {"name": "ROC", "params": _P(), "lines": ["v"], **_SRC, "make": lambda p: Momentum(p["len"], True, p["src"])},
    "adx": {"name": "ADX", "params": _P(), "lines": ["adx", "dip", "dim"], "make": lambda p: Adx(p["len"])},
    "atr": {"name": "ATR", "params": _P(), "lines": ["v"], "ma": {"smooth": ("rma", (("rma", "RMA"), ("sma", "SMA"), ("ema", "EMA"), ("wma", "WMA")))},
            "make": lambda p: _bar(Atr(p["len"])) if p["ma"]["smooth"] == "rma" else _AtrMa(p["len"], p["ma"]["smooth"])},
    "squeeze": {"name": "Squeeze", "params": _P(20, 2), "lines": ["v", "on"],
                "xp": [("dev", 2, 0.1, 10, 0.1, None), ("mult", 1.5, 0.1, 10, 0.1, None)], "make": lambda p: Squeeze(p["len"], p["dev"], p["mult"])},
    "chop": {"name": "Choppiness", "params": _P(14, 2), "lines": ["v"], "make": lambda p: Chop(p["len"])},
    "bbw": {"name": "BandWidth", "params": _P(20) + [("dev", 2, 0.1, 10, 0.1)], "lines": ["v", "hi", "lo"], **_SRC,
            "xp": [("look", 125, 1, 500, "int", None)], "of": ("v", ("hi", "lo")), "make": lambda p: BandWidth(p["len"], p["dev"], p["src"], p["look"])},
    "aroon": {"name": "Aroon", "params": _P(), "lines": ["up", "down"], "make": lambda p: Aroon(p["len"])},
    "psar": {"name": "Parabolic SAR", "params": [("acc", 0.02, 0.001, 1, 0.001), ("inc", 0.02, 0.001, 1, 0.001), ("max", 0.2, 0.001, 1, 0.001)],
             "lines": ["v"], "make": lambda p: Psar(p["acc"], p["inc"], p["max"])},
    "supertrend": {"name": "SuperTrend", "params": [("len", 10, 1, 500, "int"), ("mult", 3, 0.1, 20, 0.1)], "lines": ["v"],
                   "make": lambda p: SuperTrend(p["len"], p["mult"])},
    "ichimoku": {"name": "Ichimoku", "params": [("conv", 9, 1, 500, "int"), ("base", 26, 1, 500, "int"), ("span", 52, 1, 500, "int"),
                                                ("disp", 26, 1, 500, "int")],
                 "lines": ["conv", "base", "spanA", "spanB"], "make": lambda p: Ichimoku(p["conv"], p["base"], p["span"], p["disp"])},
    "obv": {"name": "OBV", "params": [], "lines": ["v"], "make": lambda p: Obv()},
    "mfi": {"name": "MFI", "params": _P(), "lines": ["v"], "make": lambda p: Mfi(p["len"])},
    "cmf": {"name": "CMF", "params": _P(20), "lines": ["v"], "make": lambda p: Cmf(p["len"])},
    "adl": {"name": "Accum/Dist", "params": [], "lines": ["v"], "no_alert": "its total starts at the first bar loaded, so no level of it is the chart's",
            "make": lambda p: Adl()},
    "volma": {"name": "Volume MA", "params": _P(), "lines": ["v"], "make": lambda p: VolMa(p["len"])},
    "rvol": {"name": "Rel. volume", "params": _P(10, 1, 100), "lines": ["v"], "make": lambda p: RelVol(p["len"])},
    "pivots": {"name": "Pivots", "params": [PIVOT_RANGE], "lines": ["pp", "r1", "r2", "r3", "s1", "s2", "s3"],
               "ma": {"kind": ("floor", (("floor", ""), ("fib", "Fibonacci"), ("woodie", "Woodie"), ("demark", "DeMark")))},
               "on": {k: _PIVOT_R3 for k in ("r2", "r3", "s2", "s3")}, "opens": True, "make": lambda p: Pivots(p["range"], p["ma"]["kind"])},
    "camarilla": {"name": "Camarilla", "params": [PIVOT_RANGE], "lines": ["r1", "r2", "r3", "r4", "s1", "s2", "s3", "s4"], "opens": True,
                  "make": lambda p: Pivots(p["range"], "camarilla")},
    "adr": {"name": "ADR", "params": _P(14, 1, 200), "lines": ["upper", "lower", "upper2", "lower2", "adr", "used"],
            "ma": {"from": ("open", (("open", ""), ("close", "from close"), ("range", "from low and high")))},
            "xp": [("mult", 1, 0.05, 5, 0.05, None), ("inner", 0.5, 0.05, 5, 0.05, _ADR_IN)], "on": {"upper2": _ADR_IN, "lower2": _ADR_IN}, "period": True,
            "make": lambda p: Adr(p["len"], p["ma"]["from"], p["mult"], p["inner"])},
    "swing": {"name": "Swings", "params": _P(5, 1, 100), "lines": ["hi", "lo"], "final": True, "make": lambda p: Swing(p["len"])},
    "zigzag": {"name": "ZigZag", "params": [("size", 3, 0.000001, 1000, 0.000001)], "lines": ["top", "bot"], "final": True,
               "ma": {"by": ("atr", (("atr", ""), ("percent", "%"), ("points", "points")))}, "xp": [("atrLen", 14, 1, 500, "int", ("by", ("atr",)))],
               "make": lambda p: ZigZag(p["size"], p["ma"]["by"], p["atrLen"])},
    "linreg": {"name": "Regression", "params": [("len", 35, 2, 1000, "int"), ("width", 2, 0.1, 10, 0.1)], "lines": ["middle", "upper", "lower"],
               **_SRC, "make": lambda p: Regression(p["len"], p["width"], p["src"])},
}


# Each line's name, as the chart's (IND_DEFS lines); a line named as its indicator is just the indicator's name.
LABELS = {
    **{k: [IND[k]["name"]] for k in ("ema", "sma", "wma", "hma", "vwma", "dema", "tema", "smma", "mom", "roc", "atr", "obv", "mfi",
                                     "volma", "rvol", "stochrsi", "kama", "chop", "cmf", "adl")},
    "boll": ["Upper", "Middle", "Lower"], "kelt": ["Upper", "Middle", "Lower"], "donch": ["Upper", "Mean", "Lower"],
    "rsi": ["RSI", "Avg", "Upper band", "Lower band"], "cci": ["CCI", "Avg", "Upper band", "Lower band"], "macd": ["MACD", "Signal", "Histogram"], "stoch": ["%K", "%D"], "willr": ["%R"], "adx": ["ADX", "+DI", "-DI"],
    "psar": ["SAR"], "supertrend": ["SuperTrend"], "ichimoku": ["Conversion", "Base", "Span A", "Span B"],
    "pivots": ["PP", "R1", "R2", "R3", "S1", "S2", "S3"], "camarilla": ["R1", "R2", "R3", "R4", "S1", "S2", "S3", "S4"],
    "linreg": ["Middle", "Upper", "Lower"], "macross": ["Fast", "Slow"], "squeeze": ["Momentum", "Squeeze"], "bbw": ["BandWidth", "Highest", "Lowest"],
    "aroon": ["Up", "Down"], "adr": ["ADR high", "ADR low", "ADR inner high", "ADR inner low", "ADR", "ADR used"],
    "swing": ["Swing high", "Swing low"], "zigzag": ["Last top", "Last bottom"],
}


class _close:
    """A runner of a source's prices (MACD) as one of bars; many: it returns several outputs already."""

    def __init__(self, run, src="close", many=False):
        self.run, self.src, self.many = run, src, many

    def step(self, b, commit=True):
        v = self.run.step(SRC[self.src](b), commit)
        return list(v) if self.many else [v]


class _ma:
    """A moving average of a source as an indicator (EMA, SMA, ..., SMMA: rma), the bar's volume for VWMA's weights."""

    def __init__(self, kind, p):
        self.run, self.src = ma_run(kind, p["len"]), p["src"]

    def step(self, b, commit=True):
        return [self.run.step(SRC[self.src](b), commit, b.v or 0)]


class _AtrMa:
    """TradingView's ATR smoothing other than RMA: that average of the true range."""

    def __init__(self, n, kind):
        self.tr, self.ma = Tr(), ma_run(kind, n)

    def step(self, b, commit=True):
        return [self.ma.step(self.tr.step(b, commit), commit)]


class _bar:
    def __init__(self, run):
        self.run = run

    def step(self, b, commit=True):
        return [self.run.step(b, commit)]


def clean_value(kind, v, lo, hi, what: str):
    """One setting, checked: a whole number, a decimal on its step, or one of its choices; ValueError otherwise."""
    if isinstance(kind, tuple):
        if v not in kind:
            raise ValueError(f"{what}: one of {', '.join(kind)}")
        return v
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise ValueError(f"{what}: {'a whole number' if kind == 'int' else 'a number'} {lo}-{hi}")
    if kind == "int":
        if v != int(v):
            raise ValueError(f"{what}: a whole number {lo}-{hi}")
        return int(v)
    dec = max(0, math.ceil(-math.log10(kind) - 1e-9))
    return round(math.floor(v / kind + 0.5) * kind, dec)


def on(cond, ma: dict) -> bool:
    """Whether an xp number or a line with on ((slot, types)) is used with these moving average types (all of them)."""
    return cond is None or ma[cond[0]] in cond[1]


def full(ind: str, params: dict) -> dict:
    """The settings with what is left out at the indicator's own: its source, every moving average slot's type, the xp
    numbers."""
    spec, p = IND[ind], dict(params)
    if "src" in spec:
        p["src"] = params.get("src") or spec["src"]
    p["ma"] = {slot: (params.get("ma") or {}).get(slot, d) for slot, (d, _) in spec.get("ma", {}).items()}
    for k, d, *_ in spec.get("xp", []):
        p.setdefault(k, d)
    return p


def clean_calc(ind: str, d: dict, what: str) -> dict:
    """A setting's source, moving average types and xp numbers, checked (ValueError otherwise): those that are not the
    indicator's own, as the chart keeps them (web/ta.js indClean)."""
    spec, out = IND[ind], {}
    if "src" in d:
        if "src" not in spec:
            raise ValueError(f"{what} has no source")
        if d["src"] not in SRC:
            raise ValueError(f"{what} source: one of {', '.join(SRC)}")
        if d["src"] != spec["src"]:
            out["src"] = d["src"]
    if "ma" in d:
        slots = spec.get("ma", {})
        if not isinstance(d["ma"], dict) or not set(d["ma"]) <= set(slots):
            raise ValueError(f"{what} moving averages: {', '.join(slots) or 'none'}")
        ma = {}
        for slot, v in d["ma"].items():
            types = [t for t, _ in slots[slot][1]]
            if v not in types:
                raise ValueError(f"{what} {slot}: one of {', '.join(types)}")
            if v != slots[slot][0]:
                ma[slot] = v
        if ma:
            out["ma"] = {slot: ma[slot] for slot in slots if slot in ma}
    for k, dv, lo, hi, kd, _ in spec.get("xp", []):
        if k in d:
            v = clean_value(kd, d[k], lo, hi, f"{what} {k}")
            if v != dv:
                out[k] = v
    return out


def calc_words(ind: str, d: dict) -> list[str]:
    """What a setting's name adds (the chart's indCalcWords): its source, moving average types and xp numbers other than
    the indicator's own, as words."""
    spec, out, p = IND[ind], [], full(ind, d)
    if d.get("src") and d["src"] != spec.get("src"):
        out.append(d["src"])
    for slot, (dv, choices) in spec.get("ma", {}).items():
        v = (d.get("ma") or {}).get(slot)
        short = dict(choices).get(v, "") if v is not None and v != dv else ""
        if short:
            out.append(short)
    for k, dv, _, _, _, cond in spec.get("xp", []):
        if d.get(k) is not None and d[k] != dv and on(cond, p["ma"]):
            out.append(f"{d[k]:g}")
    return out


def line_on(ind: str, line: str, d: dict) -> bool:
    """Whether a setting draws a line (RSI's and CCI's smoothing line and bands only with their types)."""
    return on(IND[ind].get("on", {}).get(line), full(ind, d)["ma"])


def runner(ind: str, params: dict, group: str | None = None, seconds: bool = False):
    """An indicator's runner with its settings (src, ma and xp left out: the indicator's own); group: the instrument's
    holiday group, whose halts the pivots' days fold into the next trade date, as the chart's (web/ta.js
    setSessionHolidays); seconds: the bars are seconds bars."""
    run = IND[ind]["make"](full(ind, params))
    if isinstance(run, Pivots):
        run.group = group
    if isinstance(run, RelVol):
        run.seconds = seconds
    return run
