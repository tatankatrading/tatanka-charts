/* Technical indicators as NinjaTrader 8 computes them (its @Indicators source), one bar at a time. A runner's
   step(bar, commit) returns its plots for a bar ({t, o, h, l, c, v, d}); commit false is the forming bar: a step that
   is not kept, so a live tick costs one step and the forming bar is computed from the closed bars as OnEachTick would.
   Where NinjaTrader has no such indicator (SuperTrend, Ichimoku, relative volume) or its exact code is not followed
   (SMMA's first bars, the regression channel's band), the usual definition is used, as TradingView's; each says so.
   The server's indicator alerts run the same formulas (server/chartsrv/ta.py) and a test runs both on the same bars.
   No page code here: Node runs this file in that test. */
'use strict';

// A look-back series: at(0) the newest value, at(k) k bars before. Kept to what the longest look-back needs.
class TaBuf {
  constructor(keep) { this.a = []; this.keep = Math.max(2, keep); }
  push(x) { this.a.push(x); }
  pop() { this.a.pop(); }
  at(k) { return this.a[this.a.length - 1 - k]; }
  trim() { if (this.a.length > 2 * this.keep + 256) this.a.splice(0, this.a.length - this.keep); }
}
const taMax = (buf, m) => { let x = -Infinity; for (let k = 0; k < m; k++) x = Math.max(x, buf.at(k)); return x; };   // NinjaTrader's MAX
const taMin = (buf, m) => { let x = Infinity; for (let k = 0; k < m; k++) x = Math.min(x, buf.at(k)); return x; };    // and MIN
const taZero = (x) => Math.abs(x) < 1e-10;   // NinjaTrader's ApproxCompare(0) == 0

// ---- NinjaTrader's EMA, SMA, RSI, ATR and MACD, and the cumulative delta -----------------------------------
class NtEmaRun {   // the first input, then x * 2/(1+n) + (1 - 2/(1+n)) * previous
  constructor(n) { this.k = 2 / (1 + n); this.v = null; }
  step(x, commit = true) {
    const v = this.v == null ? x : x * this.k + (1 - this.k) * this.v;
    if (commit) this.v = v;
    return v;
  }
}
class NtSmaRun {   // the average of the last n inputs, or of all of them while there are fewer
  constructor(n) { this.n = n; this.buf = []; this.sum = 0; }
  step(x, commit = true) {
    const len = this.buf.length, sum = this.sum + x - (len >= this.n ? this.buf[len - this.n] : 0);
    if (commit) {
      this.buf.push(x);
      this.sum = sum;
      if (this.buf.length > 4 * this.n + 64) this.buf.splice(0, this.buf.length - this.n);
    }
    return sum / Math.min(len + 1, this.n);
  }
}
class NtRsiRun {   // Wilder averages of up and down closes seeded with their SMA, and Avg, an EMA(Smooth) of RSI
  constructor(n, smooth) {
    this.n = n; this.c1 = 2 / (1 + smooth); this.i = 0; this.prev = 0;
    this.smaUp = new NtSmaRun(n); this.smaDown = new NtSmaRun(n); this.avgUp = 0; this.avgDown = 0; this.avg = 0;
  }
  step(x, commit = true) {
    const { n, i } = this;
    const up = i === 0 ? 0 : Math.max(x - this.prev, 0), down = i === 0 ? 0 : Math.max(this.prev - x, 0);
    const smaUp = this.smaUp.step(up, commit), smaDown = this.smaDown.step(down, commit);
    let { avgUp, avgDown, avg } = this, rsi = null;
    if (i === 0) { if (n < 3) avg = 50; }
    else if (i + 1 < n) { if (i + 1 === n - 1) avg = 50; }
    else {
      if (i + 1 === n) { avgDown = smaDown; avgUp = smaUp; }
      else { avgDown = (avgDown * (n - 1) + down) / n; avgUp = (avgUp * (n - 1) + up) / n; }
      rsi = avgDown === 0 ? 100 : 100 - 100 / (1 + avgUp / avgDown);
      avg = this.c1 * rsi + (1 - this.c1) * avg;
    }
    if (commit) Object.assign(this, { i: i + 1, prev: x, avgUp, avgDown, avg });
    return rsi == null ? [null, null] : [rsi, avg];
  }
}
class NtAtrRun {   // the first bar's range, then ((min(bars, n) - 1) * previous + true range) / min(bars, n)
  constructor(n) { this.n = n; this.i = 0; this.v = 0; this.close = 0; }
  step(b, commit = true) {
    const v = this.i === 0 ? b.h - b.l
      : ((Math.min(this.i + 1, this.n) - 1) * this.v + Math.max(Math.abs(b.l - this.close), b.h - b.l, Math.abs(b.h - this.close))) / Math.min(this.i + 1, this.n);
    if (commit) { this.i += 1; this.v = v; this.close = b.c; }
    return v;
  }
}
class NtMacdRun {  // EMA(fast) - EMA(slow), Avg an EMA(smooth) of it from 0 on the first bar, Diff the histogram; osc
  // and signal: TradingView's Oscillator and Signal line MA types (sma or ema)
  constructor(fast, slow, smooth, osc = 'ema', signal = 'ema') { this.fast = maRun(osc, fast); this.slow = maRun(osc, slow); this.avg = maRun(signal, smooth); }
  step(x, commit = true) {
    const macd = this.fast.step(x, commit) - this.slow.step(x, commit), avg = this.avg.step(macd, commit);
    return [macd, avg, macd - avg];
  }
}
// The trade date a bar belongs to, on its exchange's clock, cached per hour. CME (the default): sessions open 17:00 CT,
// so 17:00 CT + 7h is midnight; a stock's or crypto's day starts at its exchange's midnight (setSessionClock).
let sessionDayFmt = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Chicago', year: 'numeric', month: '2-digit', day: '2-digit' });
let sessionShift = 7 * 3600e3, sessionClockKey = 'America/Chicago 17:00';
const sessionDayCache = new Map();
function setSessionClock(tz = 'America/Chicago', day = '17:00') {
  if (`${tz} ${day}` === sessionClockKey) return;
  const [h, m] = day.split(':').map(Number), start = (h * 60 + m) * 60e3;
  sessionDayFmt = new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit' });
  sessionShift = start >= 12 * 3600e3 ? 24 * 3600e3 - start : -start;   // an evening open trades on the next date
  sessionClockKey = `${tz} ${day}`;
  sessionDayCache.clear();
}
function sessionDay(ms) {
  const h = Math.floor(ms / 3600e3);
  let d = sessionDayCache.get(h);
  if (d == null) {
    if (sessionDayCache.size > 50000) sessionDayCache.clear();
    d = sessionDayFmt.format(h * 3600e3 + sessionShift);
    sessionDayCache.set(h, d);
  }
  return d;
}
// CME's holiday hours by date (hello's holidays) and the chart's holiday group; none on a free-data chart.
let sessionHolidays = {}, sessionGroup = null;
function setSessionHolidays(days, group) { sessionHolidays = days || {}; sessionGroup = days ? group : null; }
// The trade date a bar counts toward: sessionDay, or after a holiday halt (no settlement that day: MLK Day,
// Thanksgiving, ...) the next day that trades, as CME's daily bars (the server's sessions.fold_trade_date).
function taTradeDay(ms) {
  const d = sessionDay(ms), at = (v) => (v && typeof v === 'object' ? v[sessionGroup] ?? v.default : v);
  if (!sessionGroup || !at(sessionHolidays[d]?.halt)) return d;
  const x = new Date(`${d}T12:00:00Z`), iso = () => x.toISOString().slice(0, 10);
  for (let k = 0; k < 10; k++) {
    x.setUTCDate(x.getUTCDate() + 1);
    const h = sessionHolidays[iso()];
    if (x.getUTCDay() % 6 && !(h && (h.closed || at(h.halt)))) break;
  }
  return iso();
}
class CvdRun {     // running sum of bar delta (aggressive buys - sells), restarting each session or never
  constructor(reset) { this.reset = reset; this.cum = 0; this.day = null; }
  step(b, commit = true) {
    const day = this.reset === 'session' ? sessionDay(b.t) : null;
    const open = day !== this.day ? 0 : this.cum, close = open + (b.d || 0);
    if (commit) { this.cum = close; this.day = day; }
    return [open, close];
  }
}

// ---- sources and moving averages ------------------------------------------------------------------------------------
// The price an indicator reads from a bar (TradingView's Source input): the close unless set.
const IND_SRC = { open: (b) => b.o, high: (b) => b.h, low: (b) => b.l, close: (b) => b.c, hl2: (b) => (b.h + b.l) / 2,
  hlc3: (b) => (b.h + b.l + b.c) / 3, ohlc4: (b) => (b.o + b.h + b.l + b.c) / 4, hlcc4: (b) => (b.h + b.l + b.c + b.c) / 4 };
class TaWmaRun {   // WMA: weights 1..n, the newest the heaviest; over the bars there are while fewer
  constructor(n) { this.n = n; this.x = new TaBuf(n); this.i = 0; }
  step(x, commit = true) {
    this.x.push(x);
    const back = Math.min(this.n - 1, this.i);
    let val = 0, w = 0;
    for (let k = back; k >= 0; k--) { val += (k + 1) * this.x.at(back - k); w += k + 1; }
    if (commit) { this.i += 1; this.x.trim(); } else this.x.pop();
    return val / w;
  }
}
class TaHmaRun {   // HMA: WMA(sqrt n) of 2 * WMA(n / 2) - WMA(n), the halves and the root whole numbers
  constructor(n) { this.a = new TaWmaRun(Math.max(1, Math.floor(n / 2))); this.b = new TaWmaRun(n); this.d = new TaWmaRun(Math.max(1, Math.floor(Math.sqrt(n)))); }
  step(x, commit = true) { return this.d.step(2 * this.a.step(x, commit) - this.b.step(x, commit), commit); }
}
class TaVwmaRun {   // VWMA: the inputs weighted by their bar's volume (vol) over the last n bars (the input itself with no volume)
  constructor(n) { this.n = n; this.x = new TaBuf(n); this.v = new TaBuf(n); this.i = 0; }
  step(x, commit = true, vol = 0) {
    this.x.push(x); this.v.push(vol);
    let sv = 0, sxv = 0;
    for (let k = Math.min(this.i, this.n - 1); k >= 0; k--) { sv += this.v.at(k); sxv += this.x.at(k) * this.v.at(k); }
    if (commit) { this.i += 1; this.x.trim(); this.v.trim(); } else { this.x.pop(); this.v.pop(); }
    return sv > 0 ? sxv / sv : x;
  }
}
class TaDemaRun {   // DEMA: 2 * EMA - EMA of the EMA
  constructor(n) { this.e1 = new NtEmaRun(n); this.e2 = new NtEmaRun(n); }
  step(x, commit = true) { const a = this.e1.step(x, commit); return 2 * a - this.e2.step(a, commit); }
}
class TaTemaRun {   // TEMA: 3 * EMA - 3 * EMA(EMA) + EMA(EMA(EMA))
  constructor(n) { this.e1 = new NtEmaRun(n); this.e2 = new NtEmaRun(n); this.e3 = new NtEmaRun(n); }
  step(x, commit = true) { const a = this.e1.step(x, commit), b = this.e2.step(a, commit); return 3 * a - 3 * b + this.e3.step(b, commit); }
}
class TaSmmaRun {   // SMMA (Wilder's): the SMA over the first n bars, then (previous * (n - 1) + x) / n
  constructor(n) { this.n = n; this.sma = new NtSmaRun(n); this.i = 0; this.v = 0; }
  step(x, commit = true) {
    const s = this.sma.step(x, commit), v = this.i < this.n ? s : (this.v * (this.n - 1) + x) / this.n;
    if (commit) { this.i += 1; this.v = v; }
    return v;
  }
}
// A moving average of any input by its type (TradingView's MA type inputs, and the averages themselves): step(x, commit,
// vol), vol the bar's volume (VWMA's weights). rma is SMMA, Wilder's. Their first bars are NinjaTrader's (the average of
// the inputs there are), as the indicators'.
function maRun(type, n) {
  switch (type) {
    case 'sma': return new NtSmaRun(n);
    case 'ema': return new NtEmaRun(n);
    case 'wma': return new TaWmaRun(n);
    case 'rma': return new TaSmmaRun(n);
    case 'vwma': return new TaVwmaRun(n);
    case 'hma': return new TaHmaRun(n);
    case 'dema': return new TaDemaRun(n);
    case 'tema': return new TaTemaRun(n);
    default: throw new Error(`no moving average ${type}`);
  }
}
class TaKamaRun {   // KAMA (NinjaTrader's): the input over the first n bars, then a step of ((efficiency ratio * (fast - slow) + slow) ^ 2) toward it
  constructor(n, fast, slow) { this.n = n; this.f = 2 / (fast + 1); this.s = 2 / (slow + 1); this.x = new TaBuf(n + 1); this.i = 0; this.v = 0; }
  step(x, commit = true) {
    this.x.push(x);
    let v = x;
    if (this.i >= this.n) {   // the efficiency ratio: how far it went over n bars against how far it travelled
      let noise = 0;
      for (let k = 0; k < this.n; k++) noise += Math.abs(this.x.at(k) - this.x.at(k + 1));
      v = noise === 0 ? this.v : this.v + (Math.abs(x - this.x.at(this.n)) / noise * (this.f - this.s) + this.s) ** 2 * (x - this.v);
    }
    if (commit) { this.i += 1; this.v = v; this.x.trim(); } else this.x.pop();
    return v;
  }
}
class TaMaCrossRun {   // two moving averages of one type and source: [fast, slow]
  constructor(fast, slow, src, type) { this.a = maRun(type, fast); this.b = maRun(type, slow); this.src = src; }
  step(b, commit = true) { const x = this.src(b), v = b.v || 0; return [this.a.step(x, commit, v), this.b.step(x, commit, v)]; }
}
class TaTrRun {   // the true range: the bar's range, from the close before where that is further (the first bar: its range)
  constructor() { this.i = 0; this.pc = 0; }
  step(b, commit = true) {
    const tr = this.i === 0 ? b.h - b.l : Math.max(b.h - b.l, Math.abs(b.h - this.pc), Math.abs(b.l - this.pc));
    if (commit) { this.i += 1; this.pc = b.c; }
    return tr;
  }
}
// A smoothing line over an oscillator (TradingView's RSI and CCI Smoothing): none, a moving average of it over len bars,
// or SMA + Bollinger Bands (the SMA, and dev standard deviations either side). From the oscillator's first value.
// [line, upper band, lower band]
class TaSmoothRun {
  constructor(type, len, dev) {
    this.type = type; this.dev = dev;
    this.sd = type === 'bb' ? new TaStdDevRun(len) : null;
    this.ma = type === 'none' || type === 'bb' ? null : maRun(type, len);
  }
  step(x, commit = true, vol = 0) {
    if (x == null || this.type === 'none') return [null, null, null];
    if (this.sd) { const [m, sd] = this.sd.step(x, commit); return [m, m + this.dev * sd, m - this.dev * sd]; }
    return [this.ma.step(x, commit, vol), null, null];
  }
}

// ---- bands and channels -----------------------------------------------------------------------------------------------
class TaStdDevRun {   // StdDev: the population standard deviation of the last n inputs (0 on the first bar); [SMA, it]
  constructor(n) { this.n = n; this.x = new TaBuf(n); this.sma = new NtSmaRun(n); this.i = 0; }
  step(x, commit = true) {
    this.x.push(x);
    const avg = this.sma.step(x, commit);
    let sd = 0;
    if (this.i >= 1) {
      let s = 0;
      for (let k = Math.min(this.i, this.n - 1); k >= 0; k--) { const d = this.x.at(k) - avg; s += d * d; }
      sd = Math.sqrt(s / Math.min(this.i + 1, this.n));
    }
    if (commit) { this.i += 1; this.x.trim(); } else this.x.pop();
    return [avg, sd];
  }
}
// Bollinger: SMA(n) of the source +- k standard deviations; [upper, middle, lower]. basis: TradingView's Basis MA type
// (sma, ema, rma, wma, vwma) for the middle; the standard deviation is about the SMA whatever it is, as TradingView's.
class TaBollingerRun {
  constructor(n, k, src = IND_SRC.close, basis = 'sma') { this.sd = new TaStdDevRun(n); this.k = k; this.src = src; this.ma = basis === 'sma' ? null : maRun(basis, n); }
  step(b, commit = true) {
    const x = this.src(b), [avg, sd] = this.sd.step(x, commit), m = this.ma ? this.ma.step(x, commit, b.v || 0) : avg;
    return [m + this.k * sd, m, m - this.k * sd];
  }
}
// KeltnerChannel: SMA(n) of the typical price +- k * SMA(n) of the bar's range; [upper, middle, lower]. TradingView's
// inputs: the source (close there), the basis an EMA (basis ema), and the bands' style: Average True Range (an RMA of
// the true range over atrLen bars), True Range (the bar's own) or Range (an RMA of the range over n bars). nt: NinjaTrader's.
class TaKeltnerRun {
  constructor(n, k, src = IND_SRC.hlc3, basis = 'sma', bands = 'nt', atrLen = 10) {
    this.typ = maRun(basis, n); this.k = k; this.src = src; this.bands = bands;
    this.rng = bands === 'nt' ? new NtSmaRun(n) : bands === 'range' ? new TaSmmaRun(n) : bands === 'atr' ? new NtAtrRun(atrLen) : new TaTrRun();
  }
  step(b, commit = true) {
    const mid = this.typ.step(this.src(b), commit, b.v || 0);
    const off = (this.bands === 'nt' || this.bands === 'range' ? this.rng.step(b.h - b.l, commit) : this.rng.step(b, commit)) * this.k;
    return [mid + off, mid, mid - off];
  }
}
class TaDonchianRun {   // DonchianChannel: the highest high and lowest low of the last n bars and their mean; [upper, mean, lower]
  constructor(n) { this.n = n; this.h = new TaBuf(n); this.l = new TaBuf(n); this.i = 0; }
  step(b, commit = true) {
    this.h.push(b.h); this.l.push(b.l);
    const m = Math.min(this.i + 1, this.n), hi = taMax(this.h, m), lo = taMin(this.l, m);
    if (commit) { this.i += 1; this.h.trim(); this.l.trim(); } else { this.h.pop(); this.l.pop(); }
    return [hi, (hi + lo) / 2, lo];
  }
}

// ---- oscillators ---------------------------------------------------------------------------------------------------------
class TaStochRun {   // Stochastics: fast %K over PeriodK, %K its SMA(Smooth), %D the SMA(PeriodD) of %K; [K, D]
  constructor(periodK, smooth, periodD) {
    this.n = periodK; this.h = new TaBuf(periodK); this.l = new TaBuf(periodK); this.i = 0; this.fk = 0;
    this.k = new NtSmaRun(smooth); this.d = new NtSmaRun(periodD);
  }
  step(b, commit = true) {
    this.h.push(b.h); this.l.push(b.l);
    const m = Math.min(this.i + 1, this.n), lo = taMin(this.l, m), den = taMax(this.h, m) - lo;
    const fk = taZero(den) ? (this.i === 0 ? 50 : this.fk) : Math.min(100, Math.max(0, 100 * (b.c - lo) / den));
    const k = this.k.step(fk, commit), d = this.d.step(k, commit);
    if (commit) { this.i += 1; this.fk = fk; this.h.trim(); this.l.trim(); } else { this.h.pop(); this.l.pop(); }
    return [k, d];
  }
}
class TaStochRsiRun {   // StochRSI: where RSI(n) sits in its range over the last n bars, 0 to 1 (RSI's warm-up bars left out)
  constructor(n, src = IND_SRC.close) { this.n = n; this.src = src; this.rsi = new NtRsiRun(n, 1); this.r = new TaBuf(n); this.i = 0; }
  step(b, commit = true) {
    const r = this.rsi.step(this.src(b), commit)[0];
    this.r.push(r);
    let lo = Infinity, hi = -Infinity;
    for (let k = Math.min(this.i, this.n - 1); k >= 0; k--) { const v = this.r.at(k); if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }
    const v = r == null ? null : r !== lo && hi !== lo ? (r - lo) / (hi - lo) : 0;
    if (commit) { this.i += 1; this.r.trim(); } else this.r.pop();
    return [v];
  }
}
class TaWilliamsRRun {   // WilliamsR: -100 * (highest high - close) / range over the last n bars (TradingView's: the source for the close)
  constructor(n, src = IND_SRC.close) { this.n = n; this.src = src; this.h = new TaBuf(n); this.l = new TaBuf(n); this.i = 0; }
  step(b, commit = true) {
    this.h.push(b.h); this.l.push(b.l);
    const m = Math.min(this.i + 1, this.n), hi = taMax(this.h, m), den = hi - taMin(this.l, m);
    if (commit) { this.i += 1; this.h.trim(); this.l.trim(); } else { this.h.pop(); this.l.pop(); }
    return [-100 * (hi - this.src(b)) / (den === 0 ? 1 : den)];
  }
}
// CCI: (typical - its SMA) / (0.015 * mean deviation), 0 on the first bar; src: the price for the typical (hlc3), and
// TradingView's smoothing line (TaSmoothRun: type, len, dev). [CCI, line, upper band, lower band]
class TaCciRun {
  constructor(n, src = IND_SRC.hlc3, type = 'none', len = 14, dev = 2) { this.n = n; this.src = src; this.t = new TaBuf(n); this.sma = new NtSmaRun(n); this.i = 0; this.sm = new TaSmoothRun(type, len, dev); }
  step(b, commit = true) {
    const typ = this.src(b);
    this.t.push(typ);
    const avg = this.sma.step(typ, commit);
    let v = 0;
    if (this.i > 0) {
      let mean = 0;
      for (let k = Math.min(this.i, this.n - 1); k >= 0; k--) mean += Math.abs(this.t.at(k) - avg);
      v = (typ - avg) / (taZero(mean) ? 1 : 0.015 * (mean / Math.min(this.n, this.i + 1)));
    }
    if (commit) { this.i += 1; this.t.trim(); } else this.t.pop();
    return [v, ...this.sm.step(v, commit, b.v || 0)];
  }
}
// RSI of a source with its smoothing line: NinjaTrader's Avg (type ema: an EMA(smooth) of RSI from 50), none, or
// TradingView's RSI-based MA over smooth bars (TaSmoothRun; bb: with Bollinger Bands dev wide). [RSI, line, upper, lower]
class TaRsiRun {
  constructor(n, smooth, src = IND_SRC.close, type = 'ema', dev = 2) {
    this.r = new NtRsiRun(n, smooth); this.src = src; this.nt = type === 'ema'; this.sm = this.nt ? null : new TaSmoothRun(type, smooth, dev);
  }
  step(b, commit = true) {
    const [rsi, avg] = this.r.step(this.src(b), commit);
    return this.nt ? [rsi, avg, null, null] : [rsi, ...this.sm.step(rsi, commit, b.v || 0)];
  }
}
class TaMomentumRun {   // Momentum: close - the close n bars ago (or the first); ROC: that in percent of the old close (src: the source's)
  constructor(n, pct, src = IND_SRC.close) { this.n = n; this.pct = pct; this.src = src; this.x = new TaBuf(n + 1); this.i = 0; }
  step(b, commit = true) {
    const c = this.src(b);
    this.x.push(c);
    const old = this.x.at(Math.min(this.i, this.n));
    const v = this.pct ? (c - old) / old * 100 : this.i === 0 ? 0 : c - old;
    if (commit) { this.i += 1; this.x.trim(); } else this.x.pop();
    return [v];
  }
}

// ---- trend and volatility --------------------------------------------------------------------------------------------
class TaAdxRun {   // ADX, with DM's +DI and -DI: Wilder's sums of true range and directional movement; [ADX, +DI, -DI]
  constructor(n) { this.n = n; this.i = 0; this.ph = 0; this.pl = 0; this.pc = 0; this.str = 0; this.sp = 0; this.sm = 0; this.adx = 0; }
  step(b, commit = true) {
    const n = this.n;
    let str, sp, sm, adx, dip = 0, dim = 0;
    if (this.i === 0) { str = b.h - b.l; sp = 0; sm = 0; adx = 50; }
    else {
      const dmm = this.pl - b.l > b.h - this.ph ? Math.max(this.pl - b.l, 0) : 0;
      const dmp = b.h - this.ph > this.pl - b.l ? Math.max(b.h - this.ph, 0) : 0;
      const tr = Math.max(b.h - b.l, Math.max(Math.abs(b.h - this.pc), Math.abs(b.l - this.pc)));
      if (this.i < n) { str = this.str + tr; sp = this.sp + dmp; sm = this.sm + dmm; }
      else { str = this.str - this.str / n + tr; sp = this.sp - this.sp / n + dmp; sm = this.sm - this.sm / n + dmm; }
      dip = 100 * (taZero(str) ? 0 : sp / str);
      dim = 100 * (taZero(str) ? 0 : sm / str);
      const sum = dip + dim;
      adx = taZero(sum) ? 50 : ((n - 1) * this.adx + 100 * Math.abs(dip - dim) / sum) / n;
    }
    if (commit) Object.assign(this, { i: this.i + 1, ph: b.h, pl: b.l, pc: b.c, str, sp, sm, adx });
    return [adx, dip, dim];
  }
}
class TaPsarRun {   // ParabolicSAR: from the fourth bar; the SAR, reversing to the extreme point when price crosses it
  constructor(acc, step, max) { this.acc = acc; this.inc = step; this.max = max; this.i = 0; this.h = new TaBuf(4); this.l = new TaBuf(4); this.s = null; }
  step(b, commit = true) {
    this.h.push(b.h); this.l.push(b.l);
    const H = (k) => this.h.at(k), Lo = (k) => this.l.at(k);
    let s = this.s && { ...this.s }, value = null;
    if (this.i === 3) {   // MAX/MIN over CurrentBar (3) bars; long when this high is above the first bar's
      const hi = Math.max(H(0), H(1), H(2)), lo = Math.min(Lo(0), Lo(1), Lo(2)), long = H(0) > H(3);
      s = { long, xp: long ? hi : lo, af: this.acc, prev: 0, value: 0 };
      value = s.value = s.xp + (long ? -1 : 1) * ((hi - lo) * s.af);
    } else if (this.i > 3) {
      let t = s.value + s.af * (s.xp - s.value);
      if (s.long) { const low = Math.min(t, Lo(0), Lo(1)); if (Lo(0) > low) t = low; }   // TodaySAR
      else { const high = Math.max(t, H(0), H(1)); if (H(0) < high) t = high; }
      for (let x = 1; x <= 2; x++) { if (s.long) { if (t > Lo(x)) t = Lo(x); } else if (t < H(x)) t = H(x); }
      value = s.prev = t;
      if (s.long ? H(0) > s.xp : Lo(0) < s.xp) { s.xp = s.long ? H(0) : Lo(0); s.af = Math.min(this.max, s.af + this.inc); }
      if (s.long ? Lo(0) < t || Lo(1) < t : H(0) > t || H(1) > t) {   // Reverse()
        let r = s.xp;
        if (s.long ? s.prev > Lo(0) : s.prev < H(0)) { s.long = !s.long; s.af = this.acc; s.xp = s.long ? H(0) : Lo(0); s.prev = r; }
        else r = s.prev;
        value = r;
      }
      s.value = value;
    }
    if (commit) { this.i += 1; this.s = s; this.h.trim(); this.l.trim(); } else { this.h.pop(); this.l.pop(); }
    return [value];
  }
}
class TaSuperTrendRun {   // SuperTrend (TradingView's; NinjaTrader has none): hl2 +- factor * ATR (Wilder's, its SMA first); [line, direction -1 up 1 down]
  constructor(n, factor) { this.n = n; this.f = factor; this.i = 0; this.sum = 0; this.atr = null; this.pc = NaN; this.up = null; this.lo = null; this.st = null; }
  step(b, commit = true) {
    const n = this.n, tr = this.i === 0 ? b.h - b.l : Math.max(b.h - b.l, Math.abs(b.h - this.pc), Math.abs(b.l - this.pc));
    let sum = this.sum, atr = null, up = null, lo = null, dir = null, st = null;
    if (this.i < n) { sum += tr; if (this.i === n - 1) atr = sum / n; }
    else atr = (this.atr * (n - 1) + tr) / n;
    if (atr != null) {
      const src = (b.h + b.l) / 2, pu = this.up ?? 0, pl = this.lo ?? 0;
      up = src + this.f * atr;
      lo = src - this.f * atr;
      lo = lo > pl || this.pc < pl ? lo : pl;
      up = up < pu || this.pc > pu ? up : pu;
      if (this.atr == null) dir = 1;
      else if (this.st === pu) dir = b.c > up ? -1 : 1;
      else dir = b.c < lo ? 1 : -1;
      st = dir === -1 ? lo : up;
    }
    if (commit) Object.assign(this, { i: this.i + 1, sum, atr, pc: b.c, up, lo, st });
    return [st, dir];
  }
}
// Ichimoku (TradingView's; NinjaTrader has none): conversion and base lines (the midpoints of the last 9 and 26 bars),
// Span A (their mean) and Span B (the 52-bar midpoint) drawn displacement - 1 bars ahead, the close drawn as many bars
// back. [conversion, base, span A and B as drawn at this bar, span A and B made at this bar]
class TaIchimokuRun {
  constructor(conv, base, span, disp) {
    this.p = [conv, base, span]; this.shift = Math.max(0, disp - 1); this.i = 0;
    const keep = Math.max(conv, base, span);
    this.h = new TaBuf(keep); this.l = new TaBuf(keep); this.a = new TaBuf(this.shift + 1); this.b = new TaBuf(this.shift + 1);
  }
  mid(n) { return this.i + 1 < n ? null : (taMax(this.h, n) + taMin(this.l, n)) / 2; }
  step(b, commit = true) {
    this.h.push(b.h); this.l.push(b.l);
    const [conv, base, span] = this.p, t = this.mid(conv), k = this.mid(base), sb = this.mid(span), sa = t == null || k == null ? null : (t + k) / 2;
    this.a.push(sa); this.b.push(sb);
    const shown = (buf) => (this.i >= this.shift ? buf.at(this.shift) : null);
    const out = [t, k, shown(this.a), shown(this.b), sa, sb];
    if (commit) { this.i += 1; for (const x of [this.h, this.l, this.a, this.b]) x.trim(); }
    else for (const x of [this.h, this.l, this.a, this.b]) x.pop();
    return out;
  }
}

class TaAroonRun {   // Aroon: 100 * (n - bars since the highest high, or lowest low, of the last n + 1 bars) / n, the newest of equals; none on the first bar. [up, down]
  constructor(n) { this.n = n; this.h = new TaBuf(n + 1); this.l = new TaBuf(n + 1); this.i = 0; }
  step(b, commit = true) {
    this.h.push(b.h); this.l.push(b.l);
    const m = Math.min(this.i, this.n);
    let kh = 0, kl = 0;
    for (let k = 1; k <= m; k++) { if (this.h.at(k) > this.h.at(kh)) kh = k; if (this.l.at(k) < this.l.at(kl)) kl = k; }
    if (commit) { this.i += 1; this.h.trim(); this.l.trim(); } else { this.h.pop(); this.l.pop(); }
    return m ? [100 * (m - kh) / m, 100 * (m - kl) / m] : [null, null];
  }
}
class TaChopRun {   // Choppiness Index: 100 * log10(sum of the true ranges / (highest high - lowest low)) / log10(n) over n bars; none before n bars or with no range
  constructor(n) { this.n = n; this.tr = new TaTrRun(); this.t = new TaBuf(n); this.h = new TaBuf(n); this.l = new TaBuf(n); this.i = 0; }
  step(b, commit = true) {
    this.t.push(this.tr.step(b, commit)); this.h.push(b.h); this.l.push(b.l);
    let v = null;
    if (this.i + 1 >= this.n) {
      let sum = 0;
      for (let k = this.n - 1; k >= 0; k--) sum += this.t.at(k);
      const range = taMax(this.h, this.n) - taMin(this.l, this.n);
      if (!taZero(range)) v = 100 * Math.log10(sum / range) / Math.log10(this.n);
    }
    if (commit) { this.i += 1; for (const x of [this.t, this.h, this.l]) x.trim(); } else for (const x of [this.t, this.h, this.l]) x.pop();
    return [v];
  }
}
// Bollinger BandWidth: (upper - lower) / middle in percent, and its highest and lowest of the last `look` bars (this one
// too); none where the middle is 0. The bands of fewer than n bars are narrower than any real ones (the first bar's: 0), so
// the highest and lowest count from the nth bar on. [BandWidth, highest, lowest]
class TaBandWidthRun {
  constructor(n, k, src = IND_SRC.close, look = 125) { this.n = n; this.b = new TaBollingerRun(n, k, src); this.look = look; this.w = new TaBuf(look); this.i = 0; }
  step(b, commit = true) {
    const [u, m, l] = this.b.step(b, commit), w = taZero(m) ? null : (u - l) / m * 100;
    this.w.push(this.i + 1 < this.n ? null : w);
    let hi = -Infinity, lo = Infinity;
    for (let k = Math.min(this.i, this.look - 1); k >= 0; k--) { const x = this.w.at(k); if (x != null) { hi = Math.max(hi, x); lo = Math.min(lo, x); } }
    if (commit) { this.i += 1; this.w.trim(); } else this.w.pop();
    return w == null || hi < lo ? [w, null, null] : [w, hi, lo];
  }
}
// The squeeze (John Carter's TTM Squeeze, as StockCharts and the common TradingView script work it out): on while the
// Bollinger Bands (dev standard deviations) are inside the Keltner Channels (mult average true ranges), both about the
// SMA(n) of the close; the momentum: the linear regression's last point, over n bars, of the close less the middle of
// the n-bar high-low midpoint and that SMA. [momentum, 1 on or 0 off (none before n bars), 0]
class TaSqueezeRun {
  constructor(n, dev, mult) {
    Object.assign(this, { n, dev, mult, i: 0 });
    this.sd = new TaStdDevRun(n); this.tr = new TaTrRun(); this.atr = new NtSmaRun(n); this.h = new TaBuf(n); this.l = new TaBuf(n);
    this.w = new TaWmaRun(n); this.s = new NtSmaRun(n);
  }
  step(b, commit = true) {
    this.h.push(b.h); this.l.push(b.l);
    const [avg, sd] = this.sd.step(b.c, commit), atr = this.atr.step(this.tr.step(b, commit), commit), m = Math.min(this.i + 1, this.n);
    const d = b.c - ((taMax(this.h, m) + taMin(this.l, m)) / 2 + avg) / 2;
    const v = 3 * this.w.step(d, commit) - 2 * this.s.step(d, commit);   // the least-squares line's value at its newest point
    const on = this.i + 1 < this.n ? null : this.dev * sd < this.mult * atr ? 1 : 0;
    if (commit) { this.i += 1; this.h.trim(); this.l.trim(); } else { this.h.pop(); this.l.pop(); }
    return [v, on, 0];
  }
}

// ---- volume ---------------------------------------------------------------------------------------------------------------
class TaObvRun {   // OBV: the running total of volume, added on an up close, taken off on a down close
  constructor() { this.i = 0; this.v = 0; this.pc = 0; }
  step(b, commit = true) {
    const v = this.i === 0 ? 0 : b.c > this.pc ? this.v + (b.v || 0) : b.c < this.pc ? this.v - (b.v || 0) : this.v;
    if (commit) Object.assign(this, { i: this.i + 1, v, pc: b.c });
    return [v];
  }
}
class TaMfiRun {   // MFI: 100 - 100 / (1 + money flowing in / out) over n bars, typical price times volume; 50 on the first bar
  constructor(n) { this.n = n; this.pos = new TaBuf(n); this.neg = new TaBuf(n); this.i = 0; this.pt = 0; }
  step(b, commit = true) {
    const typ = (b.h + b.l + b.c) / 3, flow = typ * (b.v || 0);
    this.pos.push(this.i > 0 && typ > this.pt ? flow : 0);
    this.neg.push(this.i > 0 && typ < this.pt ? flow : 0);
    let v = 50;
    if (this.i > 0) {
      let p = 0, q = 0;
      for (let k = Math.min(this.i, this.n - 1); k >= 0; k--) { p += this.pos.at(k); q += this.neg.at(k); }
      v = taZero(q) ? 50 : 100 - 100 / (1 + p / q);
    }
    if (commit) { this.i += 1; this.pt = typ; this.pos.trim(); this.neg.trim(); } else { this.pos.pop(); this.neg.pop(); }
    return [v];
  }
}
class TaVolMaRun {   // VOLMA: an EMA of the volume
  constructor(n) { this.e = new NtEmaRun(n); }
  step(b, commit = true) { return [this.e.step(b.v || 0, commit)]; }
}
// The money flow volume of a bar: its volume times where the close is in its range (1 at the high, -1 at the low; 0 with
// no range).
const taFlow = (b) => (b.h === b.l ? 0 : (b.c - b.l - (b.h - b.c)) / (b.h - b.l) * (b.v || 0));
class TaAdlRun {   // Accumulation/Distribution: the running total of the money flow volume, from the first bar
  constructor() { this.v = 0; }
  step(b, commit = true) { const v = this.v + taFlow(b); if (commit) this.v = v; return [v]; }
}
class TaCmfRun {   // Chaikin Money Flow: the money flow volume of the last n bars over their volume; none with no volume
  constructor(n) { this.n = n; this.f = new TaBuf(n); this.v = new TaBuf(n); this.i = 0; }
  step(b, commit = true) {
    this.f.push(taFlow(b)); this.v.push(b.v || 0);
    let f = 0, v = 0;
    for (let k = Math.min(this.i, this.n - 1); k >= 0; k--) { f += this.f.at(k); v += this.v.at(k); }
    if (commit) { this.i += 1; this.f.trim(); this.v.trim(); } else { this.f.pop(); this.v.pop(); }
    return [v > 0 ? f / v : null];
  }
}
// The minute of the day a bar starts on its exchange's clock (the trade-date clock, setSessionClock), cached per hour.
let taClockFmt = null, taClockKey = '';
const taClockCache = new Map();
function taClockMinute(ms) {
  if (taClockKey !== sessionClockKey) { taClockFmt = new Intl.DateTimeFormat('en-US', { timeZone: sessionClockKey.split(' ')[0], hour: 'numeric', minute: 'numeric', hourCycle: 'h23' }); taClockKey = sessionClockKey; taClockCache.clear(); }
  const h = Math.floor(ms / 3600e3);
  let m = taClockCache.get(h);
  if (m == null) {
    if (taClockCache.size > 50000) taClockCache.clear();
    const p = Object.fromEntries(taClockFmt.formatToParts(h * 3600e3).map((x) => [x.type, Number(x.value)]));
    taClockCache.set(h, m = p.hour * 60 + p.minute);
  }
  return m + Math.floor((ms - h * 3600e3) / 60e3);
}
// The same bar is the one starting in the same minute of the day, on a seconds chart in the same second (its own slot).
// Tick, volume, range and Renko bars open at a trade's ms, which another day's bars rarely share to the second.
class TaRelVolRun {   // relative volume at time: the bar's volume over the mean of the same bar of the last n days
  constructor(n, seconds = false) { this.n = n; this.seconds = seconds; this.seen = new Map(); }
  step(b, commit = true) {
    const key = taClockMinute(b.t) * 60 + (this.seconds ? Math.floor(b.t / 1000) % 60 : 0), past = this.seen.get(key) || [];
    const avg = past.length ? past.reduce((s, x) => s + x, 0) / past.length : 0;
    if (commit) { const next = [...past, b.v || 0]; if (next.length > this.n) next.shift(); this.seen.set(key, next); }
    return [avg > 0 ? (b.v || 0) / avg : null];
  }
}

// ---- levels -----------------------------------------------------------------------------------------------------------------
// The period a bar's trade date falls in: the day, its Monday-to-Friday week (by its Monday), or its month.
function taPeriodKey(range, t) {
  const d = taTradeDay(t);
  if (range === 'Monthly') return d.slice(0, 7);
  if (range !== 'Weekly') return d;
  const x = new Date(`${d}T12:00:00Z`);
  return new Date(x.getTime() - ((x.getUTCDay() + 6) % 7) * 864e5).toISOString().slice(0, 10);
}
const TA_PIVOTS = {   // from the period before's high, low and close
  floor: (h, l, c) => { const p = (h + l + c) / 3, r = h - l; return [p, 2 * p - l, p + r, p + 2 * r, 2 * p - h, p - r, p - 2 * r]; },   // PP R1 R2 R3 S1 S2 S3
  // o: the period before's open; now: this one's, known from its first trade
  fib: (h, l, c) => { const p = (h + l + c) / 3, r = h - l; return [p, p + 0.382 * r, p + 0.618 * r, p + r, p - 0.382 * r, p - 0.618 * r, p - r]; },
  woodie: (h, l, c, o, now) => { const p = (h + l + 2 * now) / 4, r = h - l; return [p, 2 * p - l, p + r, h + 2 * (p - l), 2 * p - h, p - r, l - 2 * (h - p)]; },
  demark: (h, l, c, o) => { const x = c < o ? h + 2 * l + c : c > o ? 2 * h + l + c : h + l + 2 * c; return [x / 4, x / 2 - l, null, null, x / 2 - h, null, null]; },   // PP R1 S1
  camarilla: (h, l, c) => { const r = (h - l) * 1.1; return [c + r / 12, c + r / 6, c + r / 4, c + r / 2, c - r / 12, c - r / 6, c - r / 4, c - r / 2]; },   // R1-R4 S1-S4
};
class TaPivotsRun {   // Pivots / CamarillaPivots: each period's levels from the one before (none in the first)
  constructor(range, kind) { this.range = range; this.f = TA_PIVOTS[kind]; this.n = kind === 'camarilla' ? 8 : 7; this.cur = null; this.lv = null; }
  step(b, commit = true) {
    const k = taPeriodKey(this.range, b.t);
    let cur = this.cur, lv = this.lv;
    if (!cur || cur.k !== k) { if (cur) lv = this.f(cur.h, cur.l, cur.c, cur.o, b.o); cur = { k, o: b.o, h: b.h, l: b.l, c: b.c }; }
    else cur = { k, o: cur.o, h: Math.max(cur.h, b.h), l: Math.min(cur.l, b.l), c: b.c };
    if (commit) { this.cur = cur; this.lv = lv; }
    return lv || new Array(this.n).fill(null);
  }
}
// The average range (ADR on days, the bars of its own timeframe): the mean high to low of the n bars before this one, and
// lines that share of it (mult, inner) above and below this bar's open, the close before, or (from 'range') above its low
// and below its high so far; how much of the average this bar has used, in percent. b.cut: a bar whose start is not known
// (IndHtf): no high and low so far, so nothing worked out from them; b.o null: no open yet, so no lines from it. No lines
// where the average is 0 (bars of one price).
// [high, low, inner high, inner low, average, used %, the bars averaged]
class TaAdrRun {
  constructor(n, from = 'open', mult = 1, inner = 0.5) { this.n = n; this.from = from; this.k = [mult, inner]; this.r = new TaBuf(n); this.i = 0; this.pc = 0; }
  step(b, commit = true) {
    const m = Math.min(this.i, this.n), out = [null, null, null, null, null, null, m];
    if (m) {
      let sum = 0;
      for (let k = 0; k < m; k++) sum += this.r.at(k);
      const adr = sum / m, base = this.from === 'close' ? this.pc : b.o;
      if (!taZero(adr)) this.k.forEach((x, j) => {
        if (this.from === 'range') { if (!b.cut && !j) { out[0] = b.l + x * adr; out[1] = b.h - x * adr; } }
        else if (base != null) { out[2 * j] = base + x * adr; out[2 * j + 1] = base - x * adr; }
      });
      out[4] = adr;
      if (!b.cut && !taZero(adr)) out[5] = 100 * (b.h - b.l) / adr;
    }
    if (commit) { this.i += 1; this.pc = b.c; this.r.push(b.h - b.l); this.r.trim(); }
    return out;
  }
}
// Swing highs and lows (NinjaTrader's Swing, TradingView's Williams Fractals): a bar whose high is above the n before it
// and not below the n after it (the first of equals), its low the other way. Final once the nth bar after it has closed;
// the forming bar never makes one. [last swing high, last swing low]; turns: each one made final, in order, for its mark:
// {side: 1 a high, -1 a low; p: its price; t: its bar's time; n: that bar's place among the bars stepped (range and Renko
// bars can open in the same ms); was: the one of its side before}
class TaSwingRun {
  constructor(n) { this.n = n; this.h = new TaBuf(2 * n + 1); this.l = new TaBuf(2 * n + 1); this.t = new TaBuf(2 * n + 1); this.i = 0; this.hi = null; this.lo = null; this.turns = []; }
  step(b, commit = true) {
    if (!commit) return [this.hi, this.lo];
    this.h.push(b.h); this.l.push(b.l); this.t.push(b.t);
    const n = this.n;
    if (this.i >= 2 * n) {
      const c = this.h.at(n), d = this.l.at(n);
      let top = true, low = true;
      for (let k = 0; k < n; k++) { if (this.h.at(k) > c || this.h.at(2 * n - k) >= c) top = false; if (this.l.at(k) < d || this.l.at(2 * n - k) <= d) low = false; }
      if (top) { this.turns.push({ side: 1, p: c, t: this.t.at(n), n: this.i - n, was: this.hi }); this.hi = c; }
      if (low) { this.turns.push({ side: -1, p: d, t: this.t.at(n), n: this.i - n, was: this.lo }); this.lo = d; }
    }
    this.i += 1; this.h.trim(); this.l.trim(); this.t.trim();
    return [this.hi, this.lo];
  }
}
const taBack = (move, size) => size > 1e-9 && move >= size - 1e-9;   // came back the size or more, whatever 0.01 ticks round to
// ZigZag: from one turn to the next, a turn being an extreme that price has come back from by the reversal size: `size`
// average true ranges (by atr: the ATR as it was at the extreme's bar), percent of the extreme, or points. An extreme is
// final once a later bar has closed that has come back that far (its low from a top, its high from a bottom); a bar that
// goes past the extreme moves it and is not looked at for the way back. In average true ranges it starts at the ATR's nth
// bar; bars of one price turn nothing (a size of 0). [last final top, last final bottom, then the leg
// now, not final yet: its way (1 up, -1 down, 0 none yet), its extreme, that bar's time and place]; turns: as TaSwingRun's
class TaZigZagRun {
  constructor(size, by = 'atr', atrLen = 14) { this.size = size; this.by = by; this.atr = by === 'atr' ? new NtAtrRun(atrLen) : null; this.i = by === 'atr' ? 1 - atrLen : 0; this.n = 0; this.s = { dir: 0, a: null, b: null, top: null, bot: null }; this.turns = []; }
  step(b, commit = true) {
    const atr = this.atr ? this.atr.step(b, commit) : 0, n = this.n, at = (p) => ({ p, t: b.t, n, d: this.by === 'atr' ? this.size * atr : this.by === 'percent' ? Math.abs(p) * this.size / 100 : this.size });
    if (commit) this.n += 1;
    if (this.i < 0) { if (commit) this.i += 1; return [null, null, 0, null, null, null]; }
    let { dir, a, b: z, top, bot } = this.s;   // a: the top so far (dir 1, or 0), z: the bottom so far (dir -1, or 0)
    if (dir === 0) {
      const a0 = a, z0 = z;
      if (!a || b.h > a.p) a = at(b.h);
      if (!z || b.l < z.p) z = at(b.l);
      if (commit && z0 && z === z0 && taBack(b.h - z.p, z.d)) { this.turns.push({ side: -1, p: z.p, t: z.t, n: z.n, was: bot }); bot = z.p; dir = 1; a = at(b.h); }
      else if (commit && a0 && a === a0 && taBack(a.p - b.l, a.d)) { this.turns.push({ side: 1, p: a.p, t: a.t, n: a.n, was: top }); top = a.p; dir = -1; z = at(b.l); }
    } else if (dir === 1) {
      if (b.h > a.p) a = at(b.h);
      else if (commit && taBack(a.p - b.l, a.d)) { this.turns.push({ side: 1, p: a.p, t: a.t, n: a.n, was: top }); top = a.p; dir = -1; z = at(b.l); }
    } else if (b.l < z.p) z = at(b.l);
    else if (commit && taBack(b.h - z.p, z.d)) { this.turns.push({ side: -1, p: z.p, t: z.t, n: z.n, was: bot }); bot = z.p; dir = 1; a = at(b.h); }
    if (commit) this.s = { dir, a, b: z, top, bot };
    const now = dir === 1 ? a : dir === -1 ? z : null;
    return [top, bot, dir, now?.p ?? null, now?.t ?? null, now?.n ?? null];
  }
}
// The regression channel over the last n closes (fewer at first; src: the source's): the least-squares line, and the band
// at width times the standard deviation of the closes from it. [line, upper, lower] at this bar, then its slope per bar
// and the band.
class TaRegressionRun {
  constructor(n, width, src = IND_SRC.close) { this.n = n; this.w = width; this.src = src; this.x = new TaBuf(n); this.i = 0; }
  step(b, commit = true) {
    this.x.push(this.src(b));
    const m = Math.min(this.i + 1, this.n);
    let sx = 0, sy = 0, sxy = 0, sxx = 0;
    for (let j = 0; j < m; j++) { const y = this.x.at(m - 1 - j); sx += j; sy += y; sxy += j * y; sxx += j * j; }
    const den = m * sxx - sx * sx, slope = den === 0 ? 0 : (m * sxy - sx * sy) / den, icpt = (sy - slope * sx) / m;
    let ss = 0;
    for (let j = 0; j < m; j++) { const r = this.x.at(m - 1 - j) - (icpt + slope * j); ss += r * r; }
    const end = icpt + slope * (m - 1), band = this.w * Math.sqrt(ss / m);
    if (commit) { this.i += 1; this.x.trim(); } else this.x.pop();
    return [end, end + band, end - band, slope, band, m];
  }
}

// ---- the indicators: Studies ▾ rows, their settings, their lines (what an indicator alert can use) and how they draw ----
// params: [key, label, default, low, high, {step} for a decimal (arrows: what its box's arrows add, where not the step) or
// {choices}]; lines: [key, label], the runner's first outputs in that order; pane: its own pane (true), on the price
// (false) or on the volume's scale ('vol'); fmt: price | fine (the price's decimals and two more) | volume | decimals;
// range: a fixed scale; more: [param, values] a second copy's picks (indAdd).
// plots, what is drawn, each a row of the Indicators dialog's Style group: {i: output (-1: Ichimoku's lagging close),
// kind: line | step | hist | dots | level (a segment a period, IndLevelsPrimitive) | candle, label, color: main (the
// copy's own color) | signal | up | down (the chart's candle colors) | #hex, color2 (a histogram's below zero, a
// candle's falling), width 1-4, dash: solid | dashed | dotted, opacity 0-100, price: false for no last-value tag on the
// price scale, dir: drawn only where output 1 is this, z: -1 drawn under the others}.
// levels: the horizontal lines TradingView draws by default (each {value, color, dash, width, opacity, show}); levelsWas:
// the ones drawn before they could be edited (a copy saved then keeps them: indUpgrade). fills: {label, kind: levels
// (between the highest and the lowest level shown) | plots (between outputs a and b) | cloudUp | cloudDown (Ichimoku),
// color, opacity, show, was: shown before fills could be set}. swatches: the Studies row's color boxes when one color
// can't stand for the indicator: [label, plot indexes].
// TradingView's other inputs, each stored only when set (absent: what the indicator drew before they could be set): src,
// the default source of one that reads a source (IND_SRC); ma: its moving average types, {slot: [default, [[value,
// label, short], ...], label]} (short: what its name adds when picked, indTitle); xp: more numbers, as params ([key, label,
// default, low, high, {step, on}]). on ([slot, values], on xp, plots and fills): used, drawn only with those types.
const IND_MA5 = [['sma', 'SMA', 'SMA'], ['ema', 'EMA', 'EMA'], ['rma', 'SMMA (RMA)', 'RMA'], ['wma', 'WMA', 'WMA'], ['vwma', 'VWMA', 'VWMA']];
const IND_SMOOTH = [['none', 'None', ''], ['sma', 'SMA', 'SMA'], ['bb', 'SMA + Bollinger Bands', 'SMA+BB'], ['ema', 'EMA', 'EMA'],
  ['rma', 'SMMA (RMA)', 'RMA'], ['wma', 'WMA', 'WMA'], ['vwma', 'VWMA', 'VWMA']];
const SMOOTHED = ['smooth', ['sma', 'bb', 'ema', 'rma', 'wma', 'vwma']], BANDS = ['smooth', ['bb']];
const IND_LEVEL = { color: '#787b86', dash: 'dashed', width: 1, opacity: 100, show: true };   // TradingView's hline
const LV = (value, o = {}) => ({ ...IND_LEVEL, value, ...o });
const LINE = (i, color, width = 2, o = {}) => ({ i, kind: 'line', color, width, ...o });
const BG = (o = {}) => ({ label: 'Background', kind: 'levels', color: 'main', opacity: 10, show: true, was: false, ...o });
const MA = (name, long, len, kw = '') => ({ name, long, group: 'Moving averages', pane: false, params: [['len', 'Period', len, 1, 2000]],
  lines: [['v', name]], plots: [LINE(0, 'main', 2)], fmt: 'price', kw: `moving average ${kw}`, more: ['len', [9, 21, 50, 100, 200]], src: 'close' });
// an oscillator's smoothing line (RSI's Avg, CCI's) and TradingView's Bollinger Bands on it, with their fill
const SMOOTH_PLOTS = (color) => [LINE(1, color, 1, { price: false, on: SMOOTHED }), LINE(2, '#4caf50', 1, { price: false, on: BANDS, label: 'Upper Bollinger band' }),
  LINE(3, '#4caf50', 1, { price: false, on: BANDS, label: 'Lower Bollinger band' })];
const SMOOTH_FILL = { label: 'Bollinger bands background', kind: 'plots', a: 2, b: 3, color: '#4caf50', opacity: 10, show: true, was: true, on: BANDS };
const BB_DEV = ['bbDev', 'BB std dev', 2, 0.1, 10, { step: 0.1, on: BANDS }];
const BAND = { pane: false, group: 'Bands and channels', fmt: 'price', lines: [['upper', 'Upper'], ['middle', 'Middle'], ['lower', 'Lower']],
  plots: [LINE(0, 'main', 1), LINE(1, 'main', 1, { dash: 'dashed' }), LINE(2, 'main', 1)],
  fills: [{ label: 'Background', kind: 'plots', a: 0, b: 2, color: 'main', opacity: 8, show: true, was: false }] };
const PIVOT_R3 = ['kind', ['floor', 'fib', 'woodie']];   // DeMark has one resistance and one support
const ADR_IN = ['from', ['open', 'close']];   // the inner lines: not from the low and high so far
const PIVOT_RANGE = ['range', 'Range', 'Daily', null, null, { choices: ['Daily', 'Weekly', 'Monthly'] }];
const IND_HIST4 = ['#26a69a', '#b2dfdb', '#ffcdd2', '#ff5252'];   // TradingView's histogram: above zero rising and falling, below zero rising and falling
const OSC = (o) => ({ group: 'Oscillators', pane: true, plots: [LINE(0, 'main', 2)], ...o });
const IND_DEFS = {
  ema: { ...MA('EMA', 'EMA (exponential moving average)', 21, 'exponential'), more: ['len', [9, 21, 50, 200, 100]] },
  sma: { ...MA('SMA', 'SMA (simple moving average)', 50, 'simple'), params: [['len', 'Period', 50, 1, 2000]], more: ['len', [20, 50, 100, 200, 9]] },
  wma: { ...MA('WMA', 'WMA (weighted moving average)', 14, 'weighted linear'), params: [['len', 'Period', 14, 1, 500]] },
  hma: { ...MA('HMA', 'HMA (Hull moving average)', 21, 'hull'), params: [['len', 'Period', 21, 2, 500]] },
  vwma: { ...MA('VWMA', 'VWMA (volume-weighted moving average)', 14, 'volume weighted'), params: [['len', 'Period', 14, 1, 500]] },
  dema: { ...MA('DEMA', 'DEMA (double exponential)', 14, 'double exponential'), params: [['len', 'Period', 14, 1, 500]] },
  tema: { ...MA('TEMA', 'TEMA (triple exponential)', 14, 'triple exponential'), params: [['len', 'Period', 14, 1, 500]] },
  smma: { ...MA('SMMA', "SMMA (smoothed, Wilder's)", 14, 'smoothed wilder rma'), params: [['len', 'Period', 14, 1, 500]] },
  kama: { ...MA('KAMA', 'KAMA (Kaufman adaptive moving average)', 10, 'kaufman adaptive efficiency'), params: [['len', 'Period', 10, 1, 500]],
    xp: [['fast', 'Fast', 2, 1, 125, {}], ['slow', 'Slow', 30, 1, 500, {}]], more: ['len', [10, 20, 50]] },
  macross: { name: 'MA cross', long: 'MA cross (two averages and the cloud between)', group: 'Moving averages', pane: false, fmt: 'price',
    kw: 'moving average crossover ribbon ema cloud fast slow golden death 9 21', params: [['fast', 'Fast', 9, 1, 500], ['slow', 'Slow', 21, 1, 500]],
    lines: [['fast', 'Fast'], ['slow', 'Slow']], plots: [LINE(0, 'main', 1), LINE(1, 'signal', 1)], src: 'close',
    ma: { type: ['ema', [['ema', 'EMA', ''], ['sma', 'SMA', 'SMA'], ['rma', 'SMMA (RMA)', 'RMA'], ['wma', 'WMA', 'WMA'], ['vwma', 'VWMA', 'VWMA'], ['hma', 'HMA', 'HMA']], 'MA type'] },
    fills: [{ label: 'Cloud, fast above', kind: 'above', a: 0, b: 1, color: 'up', opacity: 18, show: true, was: true },
      { label: 'Cloud, fast below', kind: 'below', a: 0, b: 1, color: 'down', opacity: 18, show: true, was: true }],
    sets: [{ fast: 9, slow: 21 }, { fast: 34, slow: 50 }, { fast: 50, slow: 200 }, { fast: 5, slow: 12 }] },
  boll: { ...BAND, name: 'Bollinger', long: 'Bollinger Bands', kw: 'standard deviation volatility',
    params: [['len', 'Period', 14, 1, 500], ['dev', 'Std dev', 2, 0.1, 10, { step: 0.1 }]], more: ['dev', [2, 3, 1]],
    src: 'close', ma: { basis: ['sma', IND_MA5, 'Basis MA type'] } },
  kelt: { ...BAND, name: 'Keltner', long: 'Keltner Channels', kw: 'atr range volatility',
    params: [['len', 'Period', 10, 1, 500], ['mult', 'Offset', 1.5, 0.1, 10, { step: 0.1 }]], more: ['mult', [1.5, 2.5, 1]],
    src: 'hlc3', ma: { basis: ['sma', [['sma', 'SMA', 'SMA'], ['ema', 'EMA', 'EMA']], 'Basis MA type'],
      bands: ['nt', [['nt', 'Average range (NinjaTrader)', ''], ['atr', 'Average True Range', 'ATR'], ['tr', 'True Range', 'TR'], ['range', 'Range', 'Range']], 'Bands style'] },
    xp: [['atrLen', 'ATR length', 10, 1, 500, { on: ['bands', ['atr']] }]] },
  donch: { ...BAND, name: 'Donchian', long: 'Donchian Channels', kw: 'highest high lowest low breakout', params: [['len', 'Period', 14, 1, 500]],
    lines: [['upper', 'Upper'], ['mean', 'Mean'], ['lower', 'Lower']], more: ['len', [14, 20, 55]] },
  rsi: OSC({ name: 'RSI', long: 'RSI (relative strength index)', kw: 'relative strength oscillator',
    params: [['len', 'Period', 14, 2, 500], ['smooth', 'Smooth', 3, 1, 200]], lines: [['rsi', 'RSI'], ['avg', 'Avg'], ['bbu', 'Upper band'], ['bbl', 'Lower band']],
    plots: [LINE(0, 'main', 2), ...SMOOTH_PLOTS('signal')], range: [0, 100], fmt: 2,
    levels: [LV(70), LV(50, { opacity: 50 }), LV(30)], levelsWas: [70, 30], fills: [BG(), SMOOTH_FILL], more: ['len', [14, 7, 21, 2]],
    src: 'close', ma: { smooth: ['ema', IND_SMOOTH, 'Smoothing type'] }, xp: [BB_DEV], order: ['len', 'src', 'ma_smooth', 'smooth', 'bbDev'] }),
  macd: OSC({ name: 'MACD', long: 'MACD', kw: 'moving average convergence divergence',
    params: [['fast', 'Fast', 12, 1, 500], ['slow', 'Slow', 26, 1, 500], ['smooth', 'Smooth', 9, 1, 500]],
    lines: [['macd', 'MACD'], ['avg', 'Signal'], ['diff', 'Histogram']], fmt: 'fine', src: 'close',
    ma: { osc: ['ema', [['sma', 'SMA', 'SMA'], ['ema', 'EMA', 'EMA']], 'Oscillator MA type'],
      signal: ['ema', [['sma', 'SMA', 'SMA signal'], ['ema', 'EMA', 'EMA signal']], 'Signal line MA type'] },
    plots: [LINE(0, 'main', 2), LINE(1, 'signal', 1), { i: 2, kind: 'hist', color: 'up', color2: 'down', opacity: 60, price: false, z: -1 }],
    // TradingView's histogram colors, picked with "Four colors": above zero rising and falling, below zero rising and falling
    hist4: IND_HIST4, levels: [LV(0, { opacity: 50 })], levelsWas: [] }),
  stoch: OSC({ name: 'Stochastics', long: 'Stochastics', kw: 'stochastic oscillator %k %d slow fast',
    params: [['k', 'Period K', 14, 1, 500], ['smooth', 'Smooth', 3, 1, 200], ['d', 'Period D', 7, 1, 200]], lines: [['k', '%K'], ['d', '%D']],
    plots: [LINE(0, 'main', 2), LINE(1, 'signal', 1)], range: [0, 100], fmt: 2,
    levels: [LV(80), LV(50, { opacity: 50 }), LV(20)], levelsWas: [20, 80], fills: [BG()], more: ['k', [14, 5, 9, 21]] }),
  stochrsi: OSC({ name: 'StochRSI', long: 'Stochastic RSI', kw: 'stochastic rsi',
    params: [['len', 'Period', 14, 2, 500]], lines: [['v', 'StochRSI']], range: [0, 1], fmt: 2, src: 'close',
    levels: [LV(0.8), LV(0.5, { opacity: 50 }), LV(0.2)], levelsWas: [0.2, 0.5, 0.8], fills: [BG()], more: ['len', [14, 7, 21]] }),
  willr: OSC({ name: 'Williams %R', long: 'Williams %R', kw: 'williams r percent range',
    params: [['len', 'Period', 14, 1, 500]], lines: [['v', '%R']], range: [-100, 0], fmt: 2, src: 'close',
    levels: [LV(-20), LV(-50, { dash: 'dotted' }), LV(-80)], levelsWas: [-25, -75], fills: [BG()], more: ['len', [14, 7, 21]] }),
  cci: OSC({ name: 'CCI', long: 'CCI (commodity channel index)', kw: 'commodity channel index',
    params: [['len', 'Period', 14, 1, 500]], lines: [['v', 'CCI'], ['avg', 'Avg'], ['bbu', 'Upper band'], ['bbl', 'Lower band']], fmt: 2,
    plots: [LINE(0, 'main', 2), ...SMOOTH_PLOTS('signal')],
    levels: [LV(100), LV(0, { opacity: 50 }), LV(-100)], levelsWas: [200, 100, 0, -100, -200], fills: [BG(), SMOOTH_FILL], more: ['len', [14, 20, 50]],
    src: 'hlc3', ma: { smooth: ['none', IND_SMOOTH, 'Smoothing type'] }, xp: [['maLen', 'Smoothing length', 14, 1, 500, { on: SMOOTHED }], BB_DEV] }),
  mom: OSC({ name: 'Momentum', long: 'Momentum', kw: 'momentum change', src: 'close',
    params: [['len', 'Period', 14, 1, 500]], lines: [['v', 'Momentum']], levels: [LV(0, { opacity: 50 })], levelsWas: [0], fmt: 'price', more: ['len', [14, 10, 20]] }),
  roc: OSC({ name: 'ROC', long: 'ROC (rate of change)', kw: 'rate of change momentum percent', src: 'close',
    params: [['len', 'Period', 14, 1, 500]], lines: [['v', 'ROC']], levels: [LV(0)], levelsWas: [0], fmt: 2, more: ['len', [14, 9, 20]] }),
  adx: { name: 'ADX', long: 'ADX / DMI (+DI, -DI)', group: 'Trend and volatility', pane: true, kw: 'average directional index dmi di directional movement trend strength',
    params: [['len', 'Period', 14, 1, 500]], lines: [['adx', 'ADX'], ['dip', '+DI'], ['dim', '-DI']],
    plots: [LINE(0, 'main', 2), LINE(1, 'up', 1), LINE(2, 'down', 1)], swatches: [['ADX', [0]], ['+DI', [1]], ['-DI', [2]]],
    levels: [LV(25)], levelsWas: [25, 75], fmt: 2, more: ['len', [14, 7, 21]] },
  atr: { name: 'ATR', long: 'ATR (average true range)', group: 'Trend and volatility', pane: true, kw: 'average true range volatility',
    params: [['len', 'Period', 14, 1, 500]], lines: [['v', 'ATR']], plots: [LINE(0, 'main', 2)], fmt: 'price', more: ['len', [14, 5, 20]],
    ma: { smooth: ['rma', [['rma', 'RMA', 'RMA'], ['sma', 'SMA', 'SMA'], ['ema', 'EMA', 'EMA'], ['wma', 'WMA', 'WMA']], 'Smoothing'] } },
  squeeze: { name: 'Squeeze', long: 'Squeeze (Bollinger inside Keltner) and momentum', group: 'Trend and volatility', pane: true, fmt: 'fine',
    kw: 'ttm squeeze momentum bollinger keltner volatility breakout carter lazybear', params: [['len', 'Period', 20, 2, 500]],
    xp: [['dev', 'Bollinger std dev', 2, 0.1, 10, { step: 0.1 }], ['mult', 'Keltner average ranges', 1.5, 0.1, 10, { step: 0.1 }]],
    lines: [['v', 'Momentum'], ['on', 'Squeeze']], hist4: IND_HIST4,
    plots: [{ i: 0, kind: 'hist', color: 'up', color2: 'down', opacity: 80, price: false, four: true, z: -1 },
      { i: 2, kind: 'dots', color: '#ff5252', width: 3, price: false, dir: 1, label: 'Squeeze on', text: 'squeeze on' },
      { i: 2, kind: 'dots', color: '#26a69a', width: 2, opacity: 60, price: false, dir: 0, label: 'Squeeze off', text: 'squeeze off' }],
    swatches: [['Squeeze on', [1]], ['Squeeze off', [2]]] },
  chop: { name: 'Choppiness', long: 'Choppiness Index', group: 'Trend and volatility', pane: true, grow: true, kw: 'choppiness index chop range trend sideways balance',
    params: [['len', 'Period', 14, 2, 500]], lines: [['v', 'Choppiness']], plots: [LINE(0, 'main', 2)], range: [0, 100], fmt: 2,
    levels: [LV(61.8), LV(50, { opacity: 50 }), LV(38.2)], levelsWas: [61.8, 38.2], fills: [BG({ was: true })], more: ['len', [14, 7, 28]] },
  bbw: { name: 'BandWidth', long: 'Bollinger BandWidth', group: 'Trend and volatility', pane: true, kw: 'bollinger band width bbw squeeze volatility contraction expansion',
    params: [['len', 'Period', 20, 1, 500], ['dev', 'Std dev', 2, 0.1, 10, { step: 0.1 }]], xp: [['look', 'Highest and lowest of', 125, 1, 500, {}]], src: 'close',
    lines: [['v', 'BandWidth'], ['hi', 'Highest'], ['lo', 'Lowest']], fmt: 3,
    plots: [LINE(0, 'main', 2), LINE(1, '#ef5350', 1, { price: false, dash: 'dotted' }), LINE(2, '#26a69a', 1, { price: false, dash: 'dotted' })], more: ['len', [20, 10, 50]] },
  aroon: { name: 'Aroon', long: 'Aroon (up and down)', group: 'Trend and volatility', pane: true, kw: 'aroon up down oscillator trend',
    params: [['len', 'Period', 14, 1, 500]], lines: [['up', 'Up'], ['down', 'Down']], plots: [LINE(0, 'up', 2), LINE(1, 'down', 2)], range: [0, 120], fmt: 2,   // (often at 100: under its pane's header, not through it)
    swatches: [['Up', [0]], ['Down', [1]]], levels: [LV(70), LV(30)], levelsWas: [70, 30], more: ['len', [14, 25, 50]] },
  psar: { name: 'Parabolic SAR', long: 'Parabolic SAR', group: 'Trend and volatility', pane: false, kw: 'psar stop and reverse trailing',
    params: [['acc', 'Acceleration', 0.02, 0.001, 1, { step: 0.001 }], ['inc', 'Step', 0.02, 0.001, 1, { step: 0.001 }], ['max', 'Max', 0.2, 0.001, 1, { step: 0.001 }]],
    lines: [['v', 'SAR']], plots: [{ i: 0, kind: 'dots', color: 'main', width: 2, price: false }], fmt: 'price' },
  supertrend: { name: 'SuperTrend', long: 'SuperTrend', group: 'Trend and volatility', pane: false, kw: 'super trend atr trailing',
    params: [['len', 'ATR period', 10, 1, 500], ['mult', 'Factor', 3, 0.1, 20, { step: 0.1 }]], lines: [['v', 'SuperTrend']],
    plots: [LINE(0, 'up', 2, { dir: -1, label: 'Up trend' }), LINE(0, 'down', 2, { dir: 1, label: 'Down trend' })],
    swatches: [['Up trend', [0]], ['Down trend', [1]]], fmt: 'price', more: ['mult', [3, 2, 4]] },
  ichimoku: { name: 'Ichimoku', long: 'Ichimoku Cloud', group: 'Trend and volatility', pane: false, kw: 'ichimoku kinko hyo cloud tenkan kijun senkou chikou',
    params: [['conv', 'Conversion', 9, 1, 500], ['base', 'Base', 26, 1, 500], ['span', 'Span B', 52, 1, 500], ['disp', 'Displacement', 26, 1, 500]],
    lines: [['conv', 'Conversion'], ['base', 'Base'], ['spanA', 'Span A'], ['spanB', 'Span B']],
    plots: [LINE(0, '#2962ff', 1), LINE(1, '#b71c1c', 1), LINE(2, '#43a047', 1), LINE(3, '#ef5350', 1),
      LINE(-1, '#43a047', 1, { label: 'Lagging span', price: false })],
    fills: [{ label: 'Cloud, Span A above', kind: 'cloudUp', color: '#43a047', opacity: 18, show: true, was: true },
      { label: 'Cloud, Span B above', kind: 'cloudDown', color: '#ef5350', opacity: 18, show: true, was: true }],
    swatches: [['Conversion', [0]], ['Base', [1]], ['Span A', [2, 4]], ['Span B', [3]]], fmt: 'price' },
  obv: { name: 'OBV', long: 'OBV (on-balance volume)', group: 'Volume', pane: true, kw: 'on balance volume',
    params: [], lines: [['v', 'OBV']], plots: [LINE(0, 'main', 2)], fmt: 'volume' },
  mfi: { name: 'MFI', long: 'MFI (money flow index)', group: 'Volume', pane: true, kw: 'money flow index',
    params: [['len', 'Period', 14, 1, 500]], lines: [['v', 'MFI']], plots: [LINE(0, 'main', 2)], range: [0, 100], fmt: 2,
    levels: [LV(80), LV(50, { opacity: 50 }), LV(20)], levelsWas: [20, 80], fills: [BG()], more: ['len', [14, 7, 21]] },
  cmf: { name: 'CMF', long: 'Chaikin Money Flow (CMF)', group: 'Volume', pane: true, kw: 'chaikin money flow cmf accumulation distribution',
    params: [['len', 'Period', 20, 1, 500]], lines: [['v', 'CMF']], plots: [LINE(0, 'main', 2)], fmt: 3, levels: [LV(0)], levelsWas: [0], more: ['len', [20, 21, 50]] },
  adl: { name: 'Accum/Dist', long: 'Accumulation/Distribution', group: 'Volume', pane: true, kw: 'accumulation distribution line adl chaikin',
    params: [], lines: [['v', 'Accum/Dist']], plots: [LINE(0, 'main', 2)], fmt: 'volume', alert: false },
  volma: { name: 'Volume MA', long: 'Volume moving average', group: 'Volume', pane: 'vol', kw: 'volma average volume',
    params: [['len', 'Period', 14, 1, 500]], lines: [['v', 'Volume MA']], plots: [LINE(0, 'main', 2)], fmt: 'volume', more: ['len', [14, 20, 50]] },
  rvol: { name: 'Rel. volume', long: 'Relative volume (at time)', group: 'Volume', pane: true, kw: 'rvol relative volume at time',
    params: [['len', 'Days', 10, 1, 100]], lines: [['v', 'Rel. volume']], plots: [{ i: 0, kind: 'hist', color: 'main', opacity: 67, price: false }],
    levels: [LV(1)], levelsWas: [1], fmt: 2, more: ['len', [10, 5, 20, 50, 100]] },
  cvd: { name: 'Cum. delta', long: 'Cumulative delta', group: 'Volume', pane: true, kw: 'order flow buy sell', params: [], lines: [],
    plots: [{ i: 1, kind: 'candle', color: 'up', color2: 'down', label: 'Cum. delta' }], swatches: [], fmt: 'volume' },
  delta: { name: 'Delta', long: 'Delta (buys less sells, each bar)', group: 'Volume', pane: true, kw: 'volume delta order flow buy sell aggressor bar', params: [], lines: [],
    plots: [{ i: 0, kind: 'hist', color: 'up', color2: 'down', label: 'Delta', price: false }], hist4: IND_HIST4, swatches: [], fmt: 'volume' },
  pivots: { name: 'Pivots', long: 'Pivot points (floor, Fibonacci, Woodie, DeMark)', group: 'Price and levels', pane: false, kw: 'pivot points floor fibonacci woodie demark support resistance daily weekly monthly',
    params: [PIVOT_RANGE], lines: [['pp', 'PP'], ['r1', 'R1'], ['r2', 'R2'], ['r3', 'R3'], ['s1', 'S1'], ['s2', 'S2'], ['s3', 'S3']],
    plots: [0, 1, 2, 3, 4, 5, 6].map((i) => ({ i, kind: 'level', color: i === 0 ? 'main' : i < 4 ? 'down' : 'up', width: 1, ...([2, 3, 5, 6].includes(i) ? { on: PIVOT_R3 } : {}) })),
    ma: { kind: ['floor', [['floor', 'Floor', ''], ['fib', 'Fibonacci', 'Fibonacci'], ['woodie', 'Woodie', 'Woodie'], ['demark', 'DeMark', 'DeMark']], 'Formula'] }, quick: ['kind'],
    swatches: [['PP', [0]], ['R levels', [1, 2, 3]], ['S levels', [4, 5, 6]]], fmt: 'price', more: ['range', ['Daily', 'Weekly', 'Monthly']] },
  camarilla: { name: 'Camarilla', long: 'Camarilla pivots', group: 'Price and levels', pane: false, kw: 'camarilla pivot points support resistance',
    params: [PIVOT_RANGE], lines: [['r1', 'R1'], ['r2', 'R2'], ['r3', 'R3'], ['r4', 'R4'], ['s1', 'S1'], ['s2', 'S2'], ['s3', 'S3'], ['s4', 'S4']],
    plots: [0, 1, 2, 3, 4, 5, 6, 7].map((i) => ({ i, kind: 'level', color: i < 4 ? 'down' : 'up', width: i % 4 === 2 || i % 4 === 3 ? 2 : 1 })),
    swatches: [['R levels', [0, 1, 2, 3]], ['S levels', [4, 5, 6, 7]]], fmt: 'price', more: ['range', ['Daily', 'Weekly', 'Monthly']] },
  adr: { name: 'ADR', long: 'ADR levels (average day, week or month range)', group: 'Price and levels', pane: false, fmt: 'price', kw: 'average daily range adr awr amr atr projected high low used exhaustion',
    params: [['len', 'Length', 14, 1, 200]], tfs: ['1D', '1W', '1M'],
    ma: { from: ['open', [['open', 'Open', ''], ['close', 'Previous close', 'from close'], ['range', 'Low and high so far', 'from low and high']], 'Measured from'] },
    xp: [['mult', 'Outer lines', 1, 0.05, 5, { step: 0.05 }], ['inner', 'Inner lines', 0.5, 0.05, 5, { step: 0.05, on: ADR_IN }]],
    lines: [['upper', 'ADR high'], ['lower', 'ADR low'], ['upper2', 'ADR inner high'], ['lower2', 'ADR inner low'], ['adr', 'ADR'], ['used', 'ADR used']],
    stretch: false,   // its lines can be a whole day's range away: they never squeeze the bars
    plots: [{ i: 0, kind: 'level', color: 'main', width: 2 }, { i: 1, kind: 'level', color: 'main', width: 2 },
      { i: 2, kind: 'level', color: 'main', width: 1, dash: 'dashed', legend: false, on: ADR_IN }, { i: 3, kind: 'level', color: 'main', width: 1, dash: 'dashed', legend: false, on: ADR_IN },
      { i: 4, kind: 'value', color: 'main', label: 'Average', tail: (v, c) => `${v[6] < c.len ? ` (${v[6]} of ${c.len} ${{ '1D': 'days', '1W': 'weeks', '1M': 'months' }[c.tf]})` : ''}${v[4] && v[0] == null && indMa(c, 'from') === 'open' ? ', lines from the regular open on' : ''}` }, { i: 5, kind: 'value', color: 'signal', label: 'Used', fmt: 'percent' }],
    why: (v) => (v[4] === 0 ? 'Its bars have one price each: no range to average' : ''),
    note: (v, i) => (i < 2 && v?.[5] != null ? ` · ${Math.round(v[5])}% used` : ''),
    more: ['tf', ['1D', '1W', '1M']] },
  swing: { name: 'Swings', long: 'Swing highs and lows (Williams fractals)', group: 'Price and levels', pane: false, fmt: 'price', final: true,
    kw: 'swing high low williams fractal fractals pivot points high low market structure hh hl lh ll', params: [['len', 'Strength', 5, 1, 100]],
    lines: [['hi', 'Swing high'], ['lo', 'Swing low']],
    plots: [{ i: 0, kind: 'level', color: 'down', width: 1, dash: 'dotted' }, { i: 1, kind: 'level', color: 'up', width: 1, dash: 'dotted' },
      { i: null, kind: 'mark', side: 1, color: 'down', label: 'Marks at the highs' }, { i: null, kind: 'mark', side: -1, color: 'up', label: 'Marks at the lows' }],
    swatches: [['Highs', [0, 2]], ['Lows', [1, 3]]], more: ['len', [5, 2, 10, 20]] },
  zigzag: { name: 'ZigZag', long: 'ZigZag', group: 'Price and levels', pane: false, fmt: 'price', final: true, kw: 'zig zag swing legs waves reversal',
    params: [['size', 'Reversal', 3, 0.000001, 1000, { step: 0.000001, arrows: 0.01 }]],   // (points of a yen future: 0.00003)
    ma: { by: ['atr', [['atr', 'Average true ranges', ''], ['percent', 'Percent', '%'], ['points', 'Points', 'points']], 'Reversal in'] }, unit: { by: 'by', of: 'size', at: { atr: 3, percent: 0.5 } },   // (indmore.js indUnitSize)
    xp: [['atrLen', 'ATR length', 14, 1, 500, { on: ['by', ['atr']] }]], lines: [['top', 'Last top'], ['bot', 'Last bottom']],
    plots: [{ i: 0, kind: 'level', color: 'down', width: 1, dash: 'dotted', show: false }, { i: 1, kind: 'level', color: 'up', width: 1, dash: 'dotted', show: false },
      { i: null, kind: 'leg', color: 'main', width: 2, label: 'Legs' }, { i: null, kind: 'leg', now: true, color: 'main', width: 2, dash: 'dashed', label: 'The leg not final yet' },
      { i: null, kind: 'mark', side: 0, legs: true, color: 'main', label: 'Labels at the turns' }], more: ['size', [3, 1.5, 6]] },
  linreg: { name: 'Regression', long: 'Linear regression channel', group: 'Price and levels', pane: false, kw: 'linear regression channel trend',
    params: [['len', 'Period', 35, 2, 1000], ['width', 'Width', 2, 0.1, 10, { step: 0.1 }]], lines: [['middle', 'Middle'], ['upper', 'Upper'], ['lower', 'Lower']],
    plots: [LINE(0, 'main', 2), LINE(1, 'main', 1, { dash: 'dashed' }), LINE(2, 'main', 1, { dash: 'dashed' })],
    fmt: 'price', window: true, more: ['len', [35, 100, 200]], src: 'close' },
  cot: { name: 'COT', long: 'COT (Commitments of Traders)', group: 'Other', pane: true, kw: 'cftc positions commercials speculators', params: [], lines: [],
    plots: [['Commercials', '#ef5350'], ['Large specs', '#66bb6a'], ['Small traders', '#42a5f5']].map(([label, color], i) => ({ i, kind: 'step', color, width: 2, label })),
    swatches: [['Commercials', [0]], ['Large specs', [1]], ['Small traders', [2]]],
    levels: [LV(0, { dash: 'dotted' })], levelsWas: [{ value: 0, dash: 'dotted' }], fmt: 'volume' },
};
const IND_MAX = 12;
const IND_LEVELS_MAX = 12;
const IND_DASH_NAMES = ['solid', 'dashed', 'dotted'];
const IND_TOKENS = ['main', 'signal', 'up', 'down'];
const indDecimals = (step) => Math.max(0, Math.ceil(-Math.log10(step) - 1e-9));
// A number box's lowest value and step, what its arrows go by: the setting's own, or its arrows where its step is far
// finer (ZigZag's size: 3 to 3.01, not 3.000001; min 0, as a browser steps from min).
const indArrows = (lo, o) => (o?.arrows ? { min: 0, step: o.arrows } : { min: lo, step: o?.step || 1 });
// Its width: px, wider where its value needs it (0.00003, a ZigZag's points on a yen future).
const indBoxCss = (v, px) => `width:${String(v).length > 5 ? px + 48 : px}px`;
const indHex = (v) => typeof v === 'string' && /^#[0-9a-f]{6}$/i.test(v);
const indColorOk = (v) => indHex(v) || IND_TOKENS.includes(v);
const indInt = (v, lo, hi) => Number.isInteger(v) && v >= lo && v <= hi;
const indPct = (v) => typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= 100;
const indPlotLabel = (def, pl) => pl.label || def.lines[pl.i]?.[1] || def.name;
// One plot's own style as stored (only what was set): show, color, color2, opacity, width, dash; and a MACD histogram's
// four colors (four, c4).
function indPlotClean(o, pl) {
  if (!o || typeof o !== 'object') return {};
  const out = {};
  if (typeof o.show === 'boolean') out.show = o.show;
  if (indColorOk(o.color)) out.color = o.color;
  if (pl.color2 && indColorOk(o.color2)) out.color2 = o.color2;
  if (indPct(o.opacity)) out.opacity = Math.round(o.opacity);
  if (indInt(o.width, 1, 4)) out.width = o.width;
  if (IND_DASH_NAMES.includes(o.dash)) out.dash = o.dash;
  if (pl.kind === 'hist' && pl.color2) {
    if (typeof o.four === 'boolean') out.four = o.four;
    if (Array.isArray(o.c4) && o.c4.length === 4 && o.c4.every(indHex)) out.c4 = o.c4.map((c) => c.toLowerCase());
  }
  return out;
}
// A level as stored: every field (a list the dialog edits whole, so a copy keeps its levels as set).
function indLevelClean(o) {
  if (!o || typeof o !== 'object' || typeof o.value !== 'number' || !Number.isFinite(o.value)) return null;
  return { value: o.value, color: indHex(o.color) ? o.color.toLowerCase() : IND_LEVEL.color, dash: IND_DASH_NAMES.includes(o.dash) ? o.dash : IND_LEVEL.dash,
    width: indInt(o.width, 1, 4) ? o.width : 1, opacity: indPct(o.opacity) ? Math.round(o.opacity) : 100, show: o.show !== false };
}
// A number setting on its step and within its limits, or null.
function indNum(x, lo, hi, step = 1) {
  const v = Number((Math.round(Number(x) / step) * step).toFixed(indDecimals(step)));
  return x == null || x === '' || typeof x === 'boolean' || !Number.isFinite(v) ? null : Math.min(hi, Math.max(lo, v));
}
// What a copy reads and averages with (its own or the indicator's): its source, a moving average slot's type, an xp
// number; whether a plot, fill or xp number with on ([slot, types]) is used with its types.
const indSrc = (c) => c.src || IND_DEFS[c.type].src || 'close';
const indMa = (c, slot) => c.ma?.[slot] ?? IND_DEFS[c.type].ma[slot][0];
const indXp = (c, k) => c[k] ?? IND_DEFS[c.type].xp.find(([x]) => x === k)[2];
const indOn = (c, on) => !on || on[1].includes(indMa(c, on[0]));
// The lines a copy has with its settings ([index, key, label]): RSI's and CCI's smoothing line only with a type, their
// Bollinger Bands only with SMA + Bollinger Bands (a line no plot of it draws now is left out).
function indLinesOn(c) {
  const def = IND_DEFS[c.type];
  return def.lines.map(([k, label], i) => [i, k, label]).filter(([i]) => !def.plots.some((pl) => pl.i === i) || def.plots.some((pl) => pl.i === i && indOn(c, pl.on)));
}
// What a copy's name adds to the indicator's and its periods (TradingView's "EMA 21 hl2"): a source, moving average types
// and xp numbers other than the indicator's own, as words.
function indCalcWords(c) {
  const def = IND_DEFS[c.type], out = [];
  if (def.src && c.src && c.src !== def.src) out.push(c.src);
  for (const [slot, [d, choices]] of Object.entries(def.ma || {})) {
    const v = c.ma?.[slot], short = v != null && v !== d ? choices.find(([x]) => x === v)?.[2] : '';
    if (short) out.push(short);
  }
  for (const [k, , d, , , o] of def.xp || []) if (c[k] != null && c[k] !== d && indOn(c, o?.on)) out.push(String(c[k]));
  return out;
}
// A stored indicator setting with every parameter present and in range, or null. With what a copy keeps of its own (all
// optional, absent: the indicator's defaults): id; v (2: saved since its color and levels are kept; indUpgrade); color
// (the copy's own, its "main" plots'); src (the price it reads, IND_SRC), ma (its moving average types by slot) and its
// xp numbers, each only when not the indicator's own; plots (each plot's own style, by index); levels (all of them);
// fills (each one's show, color and opacity, by index); scale ({label: the last values on the price scale, precision:
// 0-8 decimals}); pane (where it draws: indPaneClean); tf (a higher timeframe it is worked out on, IND_TFS; absent: the
// chart's; or one typed in, indTfOk) and wait (false: the forming bar of that timeframe shown too; only with tf);
// hidden (the legend's eye).
function indClean(c) {
  const def = c && IND_DEFS[c.type];
  if (!def) return null;
  const out = { type: c.type, color: /^#[0-9a-f]{6}$/i.test(c.color || '') ? c.color : null };
  for (const [k, , d, lo, hi, o] of def.params) {
    if (o?.choices) { out[k] = o.choices.includes(c[k]) ? c[k] : d; continue; }
    const step = o?.step || 1, v = Number((Math.round(Number(c[k]) / step) * step).toFixed(indDecimals(step)));
    out[k] = Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : d;
  }
  if (def.src && Object.hasOwn(IND_SRC, c.src ?? '') && c.src !== def.src) out.src = c.src;
  if (def.ma && c.ma && typeof c.ma === 'object') {
    const ma = {};
    for (const [slot, [d, choices]] of Object.entries(def.ma)) if (c.ma[slot] !== d && choices.some(([x]) => x === c.ma[slot])) ma[slot] = c.ma[slot];
    if (Object.keys(ma).length) out.ma = ma;
  }
  for (const [k, , d, lo, hi, o] of def.xp || []) {
    const v = indNum(c[k], lo, hi, o?.step);
    if (v != null && v !== d) out[k] = v;
  }
  if (c.type === 'cvd') out.reset = c.reset === 'none' ? 'none' : 'session';
  if (typeof c.id === 'string' && /^[a-z0-9]{1,16}$/i.test(c.id)) out.id = c.id;
  if (c.v === 2) out.v = 2;
  if (Array.isArray(c.plots)) {
    const plots = def.plots.map((pl, j) => indPlotClean(c.plots[j], pl));
    while (plots.length && !Object.keys(plots[plots.length - 1]).length) plots.pop();
    if (plots.length) out.plots = plots;
  }
  if (def.levels && Array.isArray(c.levels)) out.levels = c.levels.map(indLevelClean).filter(Boolean).slice(0, IND_LEVELS_MAX);
  if (def.fills && Array.isArray(c.fills)) {
    const fills = def.fills.map((f, k) => {
      const o = c.fills[k], x = {};
      if (o && typeof o === 'object') {
        if (typeof o.show === 'boolean') x.show = o.show;
        if (indColorOk(o.color)) x.color = o.color;
        if (indPct(o.opacity)) x.opacity = Math.round(o.opacity);
      }
      return x;
    });
    while (fills.length && !Object.keys(fills[fills.length - 1]).length) fills.pop();
    if (fills.length) out.fills = fills;
  }
  if (c.scale && typeof c.scale === 'object') {
    const s = {};
    if (typeof c.scale.label === 'boolean') s.label = c.scale.label;
    if (indInt(c.scale.precision, 0, 8)) s.precision = c.scale.precision;
    if (Object.keys(s).length) out.scale = s;
  }
  const pane = indPaneClean(c.pane);
  if (pane) out.pane = pane;
  if (def.tfs) { out.tf = def.tfs.includes(c.tf) ? c.tf : def.tfs[0]; out.wait = false; }   // worked out on days, weeks or months only, as of now
  else if (indTfOk(c.tf)) {   // TradingView's Timeframe, and Wait for timeframe closes (on unless set off)
    out.tf = c.tf;
    if (c.wait === false) out.wait = false;
  }
  if (c.hidden === true) out.hidden = true;   // the legend's eye: kept, not drawn
  return out;
}
// Where a copy draws, as stored (app.js indPanes), only what is not its default; absent, it draws where it always did
// (an oscillator in a pane of its own below the others, an average on the price). g: its pane, 'price' or a key the
// copies in one pane share (a copy's own pane's key is its id); scale: on the price pane, its own scale or the price's
// ('own', 'price'); n: its pane's place from the top; h: its pane's height against the price pane's; max: its pane
// fills the chart; up: its pane is above the price pane (those first, from the top); fold: its pane is collapsed to its
// header; pmax: the price pane fills the chart (on every copy, as there is no copy of the price pane to keep it).
function indPaneClean(p) {
  if (!p || typeof p !== 'object') return null;
  const out = {};
  if (typeof p.g === 'string' && /^(price|[a-z0-9]{1,16})$/i.test(p.g)) out.g = p.g;
  if (p.scale === 'own' || p.scale === 'price') out.scale = p.scale;
  if (indInt(p.n, 0, 99)) out.n = p.n;
  if (typeof p.h === 'number' && Number.isFinite(p.h)) out.h = Math.round(Math.min(50, Math.max(0.02, p.h)) * 1000) / 1000;
  for (const k of ['max', 'up', 'fold', 'pmax']) if (p[k] === true) out[k] = true;
  return Object.keys(out).length ? out : null;
}
// A copy saved before its levels and fills could be set: it keeps what it drew (the levels it had, dim and dashed;
// no fill but Ichimoku's cloud), as one saved now has them, and the defaults (TradingView's) are for new copies.
function indUpgrade(c) {
  if (c.v === 2) return c;
  const def = IND_DEFS[c.type], out = { ...c, v: 2 };
  if (def.levels && !Array.isArray(c.levels)) {
    out.levels = (def.levelsWas || []).map((x) => ({ ...IND_LEVEL, color: '#8f978f', ...(typeof x === 'number' ? { value: x } : x) }));
  }
  if (def.fills && !Array.isArray(c.fills) && def.fills.some((f) => !!f.was !== f.show)) {
    out.fills = def.fills.map((f) => (!!f.was === f.show ? {} : { show: !!f.was }));
    while (!Object.keys(out.fills[out.fills.length - 1]).length) out.fills.pop();   // as indClean keeps them
  }
  return out;
}
// A plot's style: its own over the indicator's (colors as tokens: main, signal, up, down, or #hex).
function indPlotStyle(c, j) {
  const pl = IND_DEFS[c.type].plots[j], o = c.plots?.[j] || {};
  const st = { show: o.show ?? pl.show ?? true, color: o.color ?? pl.color, opacity: o.opacity ?? pl.opacity ?? 100, width: o.width ?? pl.width ?? 1,
    dash: o.dash ?? pl.dash ?? 'solid' };
  if (pl.color2) st.color2 = o.color2 ?? pl.color2;
  if (pl.kind === 'hist' && pl.color2) { st.four = o.four ?? pl.four ?? false; st.c4 = o.c4 ?? IND_DEFS[c.type].hist4; }
  return st;
}
const indLevels = (c) => (IND_DEFS[c.type].levels ? (c.levels ?? IND_DEFS[c.type].levels) : []);
function indFillStyle(c, k) {
  const f = IND_DEFS[c.type].fills[k], o = c.fills?.[k] || {};
  return { show: o.show ?? f.show, color: o.color ?? f.color, opacity: o.opacity ?? f.opacity };
}
// A runner for a cleaned setting: step(bar, commit) returns the indicator's outputs for that bar. seconds: the chart's
// bars are seconds bars (15s, 30s, ...); span: how long its bars are, in ms (COT's: what a bar has been published by;
// absent, the chart's).
function indRunner(c, seconds = false, span = undefined) {
  const src = IND_SRC[indSrc(c)], ma = (slot) => indMa(c, slot), xp = (k) => indXp(c, k);
  const one = (r) => ({ step: (b, k) => [r.step(src(b), k, b.v || 0)] });
  switch (c.type) {
    case 'ema': case 'sma': case 'wma': case 'hma': case 'vwma': case 'dema': case 'tema': return one(maRun(c.type, c.len));
    case 'smma': return one(maRun('rma', c.len));
    case 'kama': return one(new TaKamaRun(c.len, xp('fast'), xp('slow')));
    case 'macross': return new TaMaCrossRun(c.fast, c.slow, src, ma('type'));
    case 'boll': return new TaBollingerRun(c.len, c.dev, src, ma('basis'));
    case 'kelt': return new TaKeltnerRun(c.len, c.mult, src, ma('basis'), ma('bands'), xp('atrLen'));
    case 'donch': return new TaDonchianRun(c.len);
    case 'rsi': return new TaRsiRun(c.len, c.smooth, src, ma('smooth'), xp('bbDev'));
    case 'macd': { const r = new NtMacdRun(c.fast, c.slow, c.smooth, ma('osc'), ma('signal')); return { step: (b, k) => r.step(src(b), k) }; }
    case 'stoch': return new TaStochRun(c.k, c.smooth, c.d);
    case 'stochrsi': return new TaStochRsiRun(c.len, src);
    case 'willr': return new TaWilliamsRRun(c.len, src);
    case 'cci': return new TaCciRun(c.len, src, ma('smooth'), xp('maLen'), xp('bbDev'));
    case 'mom': return new TaMomentumRun(c.len, false, src);
    case 'roc': return new TaMomentumRun(c.len, true, src);
    case 'adx': return new TaAdxRun(c.len);
    case 'atr': {   // Wilder's (NinjaTrader's), or TradingView's Smoothing of the true range
      if (ma('smooth') === 'rma') { const r = new NtAtrRun(c.len); return { step: (b, k) => [r.step(b, k)] }; }
      const tr = new TaTrRun(), m = maRun(ma('smooth'), c.len);
      return { step: (b, k) => [m.step(tr.step(b, k), k)] };
    }
    case 'squeeze': return new TaSqueezeRun(c.len, xp('dev'), xp('mult'));
    case 'chop': return new TaChopRun(c.len);
    case 'bbw': return new TaBandWidthRun(c.len, c.dev, src, xp('look'));
    case 'aroon': return new TaAroonRun(c.len);
    case 'psar': return new TaPsarRun(c.acc, c.inc, c.max);
    case 'supertrend': return new TaSuperTrendRun(c.len, c.mult);
    case 'ichimoku': return new TaIchimokuRun(c.conv, c.base, c.span, c.disp);
    case 'obv': return new TaObvRun();
    case 'mfi': return new TaMfiRun(c.len);
    case 'cmf': return new TaCmfRun(c.len);
    case 'adl': return new TaAdlRun();
    case 'delta': return { step: (b) => [b.nd && !b.d ? null : b.d ?? null] };   // none where no trade has a side: a free-data chart, a backfilled minute (nd)
    case 'volma': return new TaVolMaRun(c.len);
    case 'rvol': return new TaRelVolRun(c.len, seconds);
    case 'cvd': { const r = new CvdRun(c.reset); return { step: (b, k) => r.step(b, k) }; }
    case 'pivots': return new TaPivotsRun(c.range, ma('kind'));
    case 'camarilla': return new TaPivotsRun(c.range, 'camarilla');
    case 'adr': return new TaAdrRun(c.len, ma('from'), xp('mult'), xp('inner'));
    case 'swing': return new TaSwingRun(c.len);
    case 'zigzag': return new TaZigZagRun(c.size, ma('by'), xp('atrLen'));
    case 'linreg': return new TaRegressionRun(c.len, c.width, src);
    case 'cot': return cotRunner(span);
    default: return null;
  }
}
const indTitle = (c) => [IND_DEFS[c.type].name, ...IND_DEFS[c.type].params.map(([k]) => c[k]), ...indCalcWords(c)].join(' ') + (c.type === 'cvd' && c.reset === 'none' ? ' (no reset)' : '')
  + (c.tf ? ` · ${c.tf}` : '');   // on a higher timeframe: "RSI 14 3 · 1h"

// ---- higher timeframes, as TradingView's Timeframe and "Wait for timeframe closes" ------------------------------------
// The timeframes a copy can be worked out on besides the chart's own: minutes, hours, the day, the week and the month,
// each built by the server as that timeframe's chart is (its sessions, RTH or not, holidays and early closes).
const IND_TFS = ['1m', '2m', '3m', '5m', '10m', '15m', '30m', '1h', '2h', '4h', '1D', '1W', '1M'];
// Or one typed in (TradingView's custom intervals): whole minutes up to a day, hours up to 24, days, weeks and months
// as a chart of them can be had (bars.py CAL_MAX: 365D, 52W, 12M), so its bars are that chart's (45m, 3h, 2D).
const IND_TF_MAX = { m: 1440, h: 24, D: 365, W: 52, M: 12 };
function indTfOk(tf) {
  const m = /^([1-9]\d{0,3})([mhDWM])$/.exec(typeof tf === 'string' ? tf : '');
  return !!m && Number(m[1]) <= IND_TF_MAX[m[2]];
}
// What is typed for one, as the app keeps it ('45 m' and '45M' differ: M is months, as on the chart's timeframes;
// minutes in whole hours are those hours: 120m is 2h), or null.
function indTfParse(text) {
  const m = /^\s*(\d+)\s*(m|min|mins|minutes?|h|hr|hrs|hours?|D|d|days?|W|w|weeks?|M|mo|months?)\s*$/.exec(String(text ?? ''));
  if (!m) return null;
  const n = Number(m[1]), u = m[2];
  const unit = u === 'M' || /^mo/.test(u) ? 'M' : /^m/.test(u) ? 'm' : /^h/.test(u) ? 'h' : /^[dD]/.test(u) ? 'D' : 'W';
  const tf = unit === 'm' && n % 60 === 0 && n <= 1440 ? `${n / 60}h` : `${n}${unit}`;
  return indTfOk(tf) ? tf : null;
}
// A timeframe's or a time chart's length in seconds, to compare them (a day 86400, a week 7 days, a month 31; 0: not time).
function taTfSec(spec) {
  const m = /^(\d+)([smhDWM])$/.exec(spec || '');
  return m ? Number(m[1]) * { s: 1, m: 60, h: 3600, D: 86400, W: 604800, M: 2678400 }[m[2]] : 0;
}
// The timeframe a copy is worked out on, on a chart of `spec` (kind: time, tick, volume, range or renko): {tf: null} for
// the chart's own bars (none set, or the chart's own timeframe), {tf} for a higher one (every timeframe on tick, volume,
// range and Renko charts: mapped by time), or {tf: null, why} for one below the chart's, which draws nothing.
function indTfOf(c, spec, kind) {
  if (!c?.tf) return { tf: null };
  if (kind !== 'time') return { tf: c.tf };
  const a = taTfSec(c.tf), b = taTfSec(spec);
  if (a > b) return { tf: c.tf };
  if (a === b) return { tf: null };
  return { tf: null, why: `${c.tf} is below this chart's ${spec}: pick ${spec} or higher${IND_DEFS[c.type]?.tfs ? '' : ', or Chart'}` };
}
// The timeframes a copy on a chart of `spec` and `kind` can be set to: above the chart's (any on tick, volume, range and
// Renko charts).
const indTfChoices = (spec, kind) => IND_TFS.filter((tf) => kind !== 'time' || taTfSec(tf) > taTfSec(spec));

// Whether a chart bar opened partway into the higher timeframe's bar y (null: that one isn't there yet). The day after a
// holiday halt (its week, its month) is stamped at its own evening's open and holds the halted session before it too
// (taTradeDay): a chart bar in that session is partway into it, but for the one that opens it. trades: the chart's bars
// open with a trade (tick, volume, range and Renko charts), so the one that opens y is stamped a moment after it: within
// its first minute, at its open.
function taPartway(b, y, trades = false) {
  const near = trades && y && b.o === y.o ? 60e3 : 0;
  return y && b.t >= y.t ? b.t - y.t > near : taTradeDay(b.t) !== sessionDay(b.t) && sessionDay(b.t - 1 - near) === sessionDay(b.t);
}
const IND_NONE = Object.freeze([]);   // a bar with no value: before the higher timeframe's first bar, or none closed yet
/* A copy worked out on a higher timeframe's bars and shown on the chart's, as TradingView's request.security with no
   lookahead. Each chart bar sees the higher-timeframe bars that closed by its own close (end), the one closing at the
   same moment included: its values step at the chart bar that ends with it (a 2-minute chart's 10:58 bar shows the
   10:00 hour). Wait for timeframe closes (wait): each chart bar shows the last closed bar's values. Off: the forming
   one's as of the chart bar's close, its bar built from the chart's own bars that close in it so far (the first one's
   open, the highest high, the lowest low, this one's close, their volume and delta; stamped with its open, h[k].t), so
   a chart bar never sees a trade after its own close, and history shows what the live chart showed. A chart bar that
   spans a higher-timeframe close (a 3-minute bar across a 5-minute close) counts in the bar it closes in.
   make(): a fresh runner (ta.js indRunner over the higher timeframe's bars). at() takes the chart's bars in order: the
   closed ones (keep) go into the forming higher-timeframe bar, the forming one (live, the last) is kept out, and it can
   be given again as it changes, then as closed. h, hEnd: the higher timeframe's bars and when each closes; the last ones
   may still form. A closed chart bar sees those closing by its end; the forming one (its end the bar's close on a time
   chart, its session's close on tick, volume, range and Renko charts) those closing by then that a later bar follows or whose
   close `now` (the clock, or bar replay's) has passed. The chart's first bar can be partway into a bar of that timeframe
   (its bars start there; taPartway): the forming bar it would build lacks the start, so (Wait off) nothing shows until
   the next one starts.
   m: a finer timeframe's bars that both the chart's and this timeframe's divide (the stored 1-minute bars, or 3-minute
   ones for 45m on a 6m chart; daily bars for weeks on a 2D chart), or none. Where the chart's bars don't divide this
   timeframe (5m on a 2m chart), a chart bar spans a close, and its own bars can't say what of it came after the close;
   these can: the forming bar is built from them instead, those opened in it before the chart bar's close (a closed
   chart bar's are complete, the forming one's last may still form), exact where they reach back to its open, the
   chart's bars elsewhere.
   Set on it by the chart (app.js htfFull): trades (its bars open with a trade: taPartway), and for ADR part, own (a free-
   data chart, whose day's bar is another set of prices than its bars: its own open is used where it has it) and hours (a
   stock's chart with the pre- and post-market, whose day's bar holds regular hours only: app.js extHours, 1 for a chart
   bar inside them, 0 outside, 2 with minutes of both). With hours the forming bar is built from the chart's bars inside
   them, until the open there is none, and after a bar with both its high and low so far are not known (cut).
   ------------------------------------------------------------------------------------------------------------------- */
class IndHtf {
  constructor(make, wait = true) { this.make = make; this.wait = wait; this.reset(); }
  reset() {
    this.run = this.make(); this.k = 0; this.hv = IND_NONE; this.agg = null; this.first = true; this.cut = false; this.partial = false;
    this.mo = null; this.mi = 0; this.ma = null;   // the finer bars: the forming bar's open, the next one to take, those taken
  }
  at(b, end, h, hEnd, keep, now = Infinity, m = null) {
    let k = this.k;
    if (k < h.length && hEnd[k] <= end && (keep || k + 1 < h.length || hEnd[k] <= now)) {
      do this.hv = this.run.step(h[k++], true);
      while (k < h.length && hEnd[k] <= end && (keep || k + 1 < h.length || hEnd[k] <= now));
      this.k = k;
      this.agg = null;   // the chart bars of the bar that closed: in it
      this.cut = false;
    }
    if (!k && (!h.length || b.t < h[0].t)) return IND_NONE;   // before the higher timeframe's bars
    this.partial = false;   // (the last value is the forming bar's: the regression channel's last point)
    const first = this.first;
    if (keep) this.first = false;
    if (k && hEnd[k - 1] === end) return this.hv;           // the chart bar that ends with it
    if (first) this.cut = taPartway(b, h[k], this.trades);   // the chart's bars start partway into it
    const a = this.agg, hrs = this.hours ? this.hours(b, keep ? end : Math.min(end, now)) : 1;
    if (hrs === 2) this.cut = true;
    const x = hrs === 0 ? a : hrs === 2 ? a || { o: null, h: -Infinity, l: Infinity, c: b.c }
      : a ? { t: a.t, o: a.o, h: Math.max(a.h, b.h), l: Math.min(a.l, b.l), c: b.c, v: a.v + (b.v || 0), d: a.d + (b.d || 0), nd: a.nd && b.nd }
        : { t: k < h.length ? h[k].t : b.t, o: b.o, h: b.h, l: b.l, c: b.c, v: b.v || 0, d: b.d || 0, nd: b.nd };
    if (keep) this.agg = x;
    if (this.wait) return this.hv;
    const none = { o: null, c: b.c, cut: true };   // (ADR's average, and its lines from the close before)
    if (!x) return this.run.step(none, false);   // before the regular open
    const fine = m?.length ? this.fine(m, k < h.length ? h[k].t : hEnd[k - 1], end, keep) : undefined;
    if (fine === null) return this.hv;   // no trade in it yet: the closed one's
    if (this.part && k < h.length) {
      // ADR (part): that bar's open is in it already, so its lines are right also where the chart's bars start partway into
      // it (a free-data chart's own open wherever it has it: a currency's day there can open later than the chart's); its
      // high and low so far as of now too (part 'live': the forming chart bar, whose Renko bricks miss the wicks; not in
      // bar replay, whose last bar there holds the whole day)
      const y = h[k], live = !keep && this.part === 'live', cut = !fine && this.cut, z = { ...(fine || x), cut };
      if (!this.own || cut || z.o == null) z.o = y.o;
      return this.run.step(live ? { ...z, h: Math.max(z.h, y.h), l: Math.min(z.l, y.l), cut: false } : z, false);
    }
    if (!fine && this.cut) return this.hours ? this.run.step(none, false) : IND_NONE;
    this.partial = true;
    return this.run.step(fine || x, false);
  }
  // The forming bar of this timeframe (opened at `open`) from the finer bars opened in it before `end`: undefined where
  // they don't reach back to its open, null when none is in it yet (no trade of it by then; live, also a moment before
  // its first one comes). keep: a closed chart bar's (they are kept).
  fine(m, open, end, keep) {
    if (m[0].t > open) return undefined;
    if (this.mo !== open) {   // the next bar of this timeframe: its first finer bar
      let i = this.mo != null && this.mo < open ? this.mi : 0;
      while (i < m.length && m[i].t < open) i++;
      Object.assign(this, { mo: open, mi: i, ma: null });
    }
    let i = this.mi, a = this.ma;
    const add = (y) => (a ? { t: a.t, o: a.o, h: Math.max(a.h, y.h), l: Math.min(a.l, y.l), c: y.c, v: a.v + (y.v || 0), d: a.d + (y.d || 0), nd: a.nd && y.nd }
      : { t: open, o: y.o, h: y.h, l: y.l, c: y.c, v: y.v || 0, d: y.d || 0, nd: y.nd });
    for (; i < m.length && m[i].t < end; i++) a = add(m[i]);
    if (keep) Object.assign(this, { mi: i, ma: a });
    return a;
  }
}
// Every chart bar's values in a full pass (the last one as forming); the engine is left after the closed ones.
function indHtfAll(eng, bars, ends, h, hEnd, now = Infinity, m = null) {
  eng.reset();
  const n = bars.length, vals = new Array(n);
  for (let i = 0; i < n; i++) vals[i] = eng.at(bars[i], ends[i], h, hEnd, i < n - 1, now, m);
  return vals;
}
