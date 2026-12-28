# Tatanka indicators

The NinjaTrader indicators, ported: their settings, the Plan tab and levels. Then the standard indicators' settings
(EMA, RSI, MACD and the other 42) in the same dialog, their [source and moving average types](#source-and-moving-average-types),
a [higher timeframe](#higher-timeframe-timeframe-and-wait-for-timeframe-closes) for each, and how a copy of one is kept. Then the [VWAP](#vwap-session-rth-week-month-quarter-year) (session, RTH, weekly to
yearly, several on a chart) and the [anchored VWAP](#anchored-vwap), as TradingView's. Last, the
[opening range and session levels](#opening-range-and-session-levels) and [ES levels on SPX](#es-levels-on-spx).

## Tatanka indicators: settings, Plan tab, levels

The Tatanka NinjaTrader indicators: AMT Toolkit, If/Then Bias Table, Level Lines, Gap Analysis and HTF EMA are on by
default; TPO Profile is there to turn on. Each is a row in Studies ▾.

- **Settings…** (Studies ▾, or the ⚙ on the Plan tab) opens the Indicators dialog, laid out like NinjaTrader's: the
  indicators on the left (the box shows or hides one), every property of the selected one on the right in its
  NinjaTrader groups, labels, choices, limits and descriptions, starting at NinjaTrader's defaults. Each group
  collapses (Expand all / Collapse all; the app remembers which are open), **Find a setting** searches, changed
  settings are marked, ↺ puts one back to NinjaTrader's default. Nothing changes until **Apply** or **OK**. Every value
  is checked as NinjaTrader checks it.
- **Each chart's own:** Apply and OK change the chart's open tab only (its chart's shared set for a linked tab; on a
  layout, the chart last clicked), on every device that opens the workspace. **Apply to all charts** puts the
  selected indicator's settings, as shown, on every tab of every chart, layout and workspace: they become the
  starting settings (what a new chart gets) and each chart's own for that indicator goes. The other indicators keep
  theirs, and so does a second one of it on any chart (HTF EMA 2). The AMT Toolkit's alert settings and Gap
  Analysis' alert switches are the exception: they go to the charts of the chart's symbol only (below).
- A few settings belong to one chart in NinjaTrader, so here they are per symbol (marked with the symbol in the
  dialog): the AMT Toolkit's Paste Levels Here, the If/Then block and instrument label, Level Lines' range and
  custom levels (a micro's: its full-size contract's).
- First start: the recommended values that differ from NinjaTrader's defaults are seeded once from
  `config/nt_settings.json` (AMT level colors and offset, Gap table bottom right, If/Then wrap 25). Change them
  there before the first start, or in the dialog any time.
- **Plan tab** (side panel), for the symbol on the chart:
  - **Daily levels**, as TradingView takes them: `2026-01-15, 5000.00, 5020.00, 5040.00, 4980.00` (date, pivot,
    then any prices: above the pivot is resistance, below is support), or the Pivot Level / Resistance Levels /
    Support Levels block. The AMT Toolkit draws them with its zones and labels, the **Daily levels** study (Studies ▾)
    as plain lines, and level alerts watch them. Where the levels come from, in NinjaTrader's order: the **Levels
    File or Link** AMT setting (a file under Documents, OneDrive's included, or anywhere with the server run on
    Windows without Docker; or an http(s) link; `{root}` = the symbol, MES reads ES), else
    `Documents\Tatanka\levels\ES.txt` if it exists, else the pasted line. The card says which one is in use and any
    error. A file is re-read within 5 seconds of a change. A link is asked at once when the setting is set or changed
    (and when the server starts), then on the NinjaTrader Toolkit's schedule while the market is open (not while it is
    shut): until the levels of the latest 8:15 or 16:45 CT publish are in hand (their Published line, or a change
    since), every 15 seconds for 10 minutes, then every minute to the end of the hour; every 2 minutes for 30 minutes
    after a change; otherwise every 30 minutes. Failures wait 1, 2, 4, 8, then 15 minutes (1 at most while a publish
    is due); a link the levels service says is not active, or has nothing for the symbol yet, is asked every 30
    minutes. A link that has not answered since it was set or the server started is asked again after a failure even
    while the market is shut. A bad file or link keeps the last good levels, across a restart too (the ones it gave
    last, as NinjaTrader's last-good cache). A file or link newly set shows only its own levels, none until it gives
    some. A link that answers 401, 403, 404 or 410 says "The levels link was refused (HTTP n): check the link".
  - **If/Then**: the block (below), saved per symbol.
  - **Level Lines**: range top/bottom and custom lines `price|label|color|style|width`, e.g.
    `7845.75|VAH|Magenta|Dash|2, 7810|VAL`.
- API: `GET /api/indicators` (schema with defaults, changes, per-symbol values), `PUT /api/indicators/{key}` (the
  changes), `PUT /api/indicators/{key}/{symbol}` (per-symbol values); `GET/PUT /api/amt/levels/{symbol}` (levels
  source and the pasted line). `server/tools/gen_nt_schema.py <tatanka-indicators checkout>/ninjatrader` regenerates
  the schema from the C# sources, then `tools/gen_vp_schema.py` (the volume profiles, from the copies in
  `server/tests/vp_csharp`) and `tools/gen_dsma_schema.py`. Where NinjaTrader's wording doesn't fit this app (its
  exchange template is CME's, in CT), the generators' `LOCAL` holds this app's.
- Drawn as NinjaTrader draws them: NinjaTrader's colors, fonts and dash styles. An AMT Toolkit line set to
  **Dotted** does not show in NinjaTrader (the Toolkit's Direct2D dots have zero length and flat caps), so it does
  not show here either: pick Dashed.

## Standard indicators in the Indicators dialog

The 45 standard indicators (EMA to COT, [CHARTS.md](CHARTS.md#studies)) open in the same Indicators dialog, one entry
per copy on the chart, after the Tatanka ones. How to open one, style each line, set levels and fills, save a preset
and apply to all charts: [CHARTS.md, Studies](CHARTS.md#studies). In short:

- **Open it**: ⚙ in its legend row or its pane's header (or a double-click on the row, or ⚙ in its Studies row).
- **Style a line**: Style group, the line's row: Show, color, opacity, width, solid, dashed or dotted. Apply.
- **Levels** (RSI, Stochastics, CCI, MFI, MACD's zero line...): Levels group: change a value, untick one to hide it,
  **+ Add level**, ✕ to remove. The fill between the highest and the lowest level shown is in Fills.
- **Save a preset**: Presets ▾ → Save as preset…, a name. Load it into any copy of that indicator, on any device.
- **Apply to all charts**: the copy in the same place on every chart (the first RSI on each) takes these settings.
- **Move it**: ⋯ on its pane's header or legend row: its pane up or down (above the price pane too), maximized,
  collapsed to its header, merged into another pane, onto the price pane (its own scale or the price's), out to a new
  pane above or below: [CHARTS.md, Indicator panes](CHARTS.md#chart-controls).

Their defaults are this app's: NinjaTrader 8's periods and formulas (as before), TradingView's levels, fills and
line styles. Reset to defaults puts those back, keeping the copy's color.

### Source and moving average types

TradingView's inputs, in the Inputs group after the periods. Left as they are, every indicator draws exactly what it
drew before (NinjaTrader's formulas); a chart saved before reads the same.

- **Source**: the price the indicator is worked out from on each bar: close, open, high, low, hl2 (high + low) / 2,
  hlc3 (high + low + close) / 3, ohlc4 (open + high + low + close) / 4 or hlcc4 (high + low + close + close) / 4. An
  EMA 21 of hl2 is named "EMA 21 hl2" in the legend, as TradingView names it.
- **Moving average type**: which average a part of the indicator uses: SMA, EMA, SMMA (RMA, Wilder's), WMA or VWMA
  (weighted by each bar's volume), as TradingView offers them for that indicator.

| Indicator | Source (default) | Moving average types | Why |
|---|---|---|---|
| EMA, SMA, WMA, HMA, VWMA, DEMA, TEMA, SMMA, KAMA | close | none (the indicator is the average) | TradingView's have a source |
| Bollinger Bands | close | Basis MA type: SMA (default), EMA, SMMA (RMA), WMA, VWMA | TradingView's Basis MA type; the bands stay the standard deviation about the SMA, as TradingView's |
| Keltner Channels | hlc3 (NinjaTrader's typical price) | Basis MA type: SMA (default) or EMA; Bands style: Average range (NinjaTrader's, default), Average True Range, True Range, Range; ATR length 10 | TradingView's source, Use exponential MA, Bands style and ATR length |
| RSI | close | Smoothing type: EMA (NinjaTrader's Avg, default), None, SMA, SMA + Bollinger Bands, SMMA (RMA), WMA, VWMA; Smoothing length (NinjaTrader's Smooth); BB std dev 2 | TradingView's RSI source and Smoothing |
| CCI | hlc3 (NinjaTrader's and TradingView's) | Smoothing type: None (default), SMA, SMA + Bollinger Bands, EMA, SMMA (RMA), WMA, VWMA; Smoothing length 14; BB std dev 2 | TradingView's CCI source and Smoothing |
| MACD | close | Oscillator MA type and Signal line MA type: EMA (default) or SMA | TradingView's |
| ATR | none | Smoothing: RMA (Wilder's, NinjaTrader's, default), SMA, EMA, WMA | TradingView's ATR Smoothing; the true range has no source |
| MA cross | close | MA type, for both averages: EMA (default), SMA, SMMA (RMA), WMA, VWMA, HMA | one row in place of two copies |
| Pivots | none (the period before's high, low and close) | Formula: Floor (default), Fibonacci, Woodie, DeMark | the four TradingView's Pivot Points Standard has besides Classic and Camarilla (here an indicator of its own) |
| ADR, ZigZag | none | Measured from (ADR), Reversal in (ZigZag): [below](#adr-levels) | |
| Bollinger BandWidth, Stochastic RSI, Williams %R, Momentum, ROC, Linear regression | close | none | TradingView's have a source and no type |
| Donchian, Stochastics, ADX, Parabolic SAR, SuperTrend, Ichimoku, OBV, MFI, Volume MA, the rest | none | none | TradingView's built-ins have no source input (they read the high, low and close, or the volume, as set); Stochastics' %K and %D smoothing are SMAs with no type to pick, in TradingView and NinjaTrader alike |

RSI's and CCI's smoothing line is **Avg** (RSI's is NinjaTrader's Avg, an EMA of Smoothing length, until another type
is picked). With **SMA + Bollinger Bands** it has an upper and a lower band and a green fill between them, each in the
Style and Fills groups; with **None** no line. NinjaTrader's EMA starts from 50 where TradingView's starts from the
first RSI, so their first values differ, then match.

**TradingView's settings exactly**: Presets ▾ starts with TradingView's own for the indicators whose defaults here are
NinjaTrader's. It fills the dialog's inputs (the style is kept); Apply or OK uses it:

- **TradingView's Keltner Channels**: Period 20, Offset 2 (TradingView's Multiplier), Source close, Basis MA type EMA,
  Bands style Average True Range, ATR length 10. The usual squeeze setup's Keltner.
- **TradingView's Bollinger Bands**: Period 20, Std dev 2, Source close, Basis MA type SMA. For an EMA basis, pick EMA
  after loading it.
- **TradingView's RSI**: Period 14, Source close, Smoothing type SMA, Smoothing length 14.
- **TradingView's CCI**: Period 20, Source hlc3, Smoothing type None.
- **TradingView's Stochastics**: Period K 14, Smooth 1, Period D 3.
- **Awesome Oscillator** (on MACD; or search Studies for "awesome" and tick it): Fast 5, Slow 34, Source hl2, both averages SMA. The MACD line is then the Awesome
  Oscillator to the last digit, so it is a preset and not an indicator of its own. Turn the signal line off in Style for
  its plain look.
- **Williams fractals** (on Swings): Strength 2.

As everywhere here, the first bars of an indicator (its warm-up) are NinjaTrader's: where TradingView shows nothing
until it has a full period, this averages the bars there are. From then on the values match TradingView's (an EMA's
different start fades within a few dozen bars).

**Alerts** take the copy's source and types with its periods (Add alert… in its menu): the Alerts dialog shows them,
each with its name over it, and the server computes what the chart draws. The alert's name says them:
"Keltner(20,2,close,EMA,ATR) Upper crossing price". A channel alert (Entering, Exiting, Inside or Outside channel,
[ALERTS.md](ALERTS.md)) starts with the price between the copy's upper and lower lines, or an oscillator's line
between its highest and lowest levels.

### Marks on past bars: swings and ZigZag

**Swings** (Studies ▾ > Price and levels) and **ZigZag** are the only two standard indicators that mark a bar in the past.
Both follow one rule: **a turn is drawn once the bars it needs have closed, on the bar it is about, and from then on it
stays.** The forming bar never makes one. So a mark at a high five bars back was not there while that high was forming:
don't read the chart as if it had been.

- **Swing highs and lows**: with Strength 5, a high above each of the 5 highs before it and not below any of the 5 after it.
  Of two equal highs the first counts, so a double top is one mark. A small triangle over the bar says **HH** (higher
  than the swing high before it), **LH** (lower), **EQ** (the same price), and at the lows **HL**, **LL** or **EQ**. A
  dotted line shows the last swing high and low, from the bar on which each became final. Strength 2 is Williams
  fractals (a preset); NinjaTrader's Swing is the same idea with the same setting.
- **ZigZag**: a high is a top once a later closed bar's low is the **Reversal** or more under it; a low is a bottom the
  other way. The legs join the turns, each labelled with HH, LH, HL or LL and its size in points. The last leg, to the high
  or low so far, is **dashed: it is not final** (Style: *The leg not final yet*).
  - **Reversal in**: average true ranges (the default, 3 of them: it fits a 1-minute ES chart and a daily stock alike),
    percent, or points. Picking another one takes the size along while it is still the old one's own: 0.5 percent, or about half a
    percent of the price in points (ES 30, CL 0.3, yen futures 0.00003). A size you typed stays.
  - Where no turn is in view, the legend says so and gives the last one: "no turn in view, the last Dec 18, 7093.75".
  - A turn is final **for the bars loaded**. A ZigZag starts at the chart's first bar, so scrolling back, which loads older
    bars, can change the first few turns at the old left edge. The turns after those stay.
  - It is a plain reversal-size ZigZag on highs and lows. TradingView's also wants each pivot to hold for a number of bars
    (Pivot legs), and NinjaTrader's can work from the closes (Use high low off), so at the same number either can mark
    other turns.
- On a higher timeframe the mark sits on the chart bar that made the price, not where the hour opened. A stock's day is its
  regular hours, so with the pre- and post-market shown a day's turn is marked inside regular hours.
- With both on, a turn they share has one triangle, and the later one's letters stand past the first one's.
- Letters that would cover a newer turn's are left out (its triangle stays): zoom in to read them.
- **Alerts** on Swing high, Swing low, Last top and Last bottom see final turns only. A level that jumps to a new
  turn is not a cross: [ALERTS.md](ALERTS.md#alerts).

### ADR levels

How far a day usually runs, from where, and how much of it is used up (Studies ▾ > Price and levels > **ADR levels**):

- **The average**: the mean of the high less the low of the last 14 whole days (Length). The day in progress is never in
  it, so the lines stand still all day. TradingView's own Average Daily Range is a plain line of an average like it, in a
  pane; if it counts the day in progress, its number differs a little from this one.
- **Fewer days than that**: the legend says so, "Average 174.41 (5 of 14 days)". Until one whole day is there, nothing.
- **Measured from**: the day's **open** (default), the **previous close**, or the **low and high so far** (where the day ends up
  if it runs its average range from here: the low so far plus the average, the high so far less it).
- **Lines**: the outer ones 1 average away, the inner ones half (not with the low and high so far); both can be set. Their
  labels say how much is used: "ADR high 7101.50 · 54% used" is today's high less its low against the average. Over 100% the
  day has run farther than usual.
- **Range of**: 1D, 1W or 1M: the average day's, week's or month's range.
- **An RTH chart** counts regular hours only: the average regular hours range. A holiday's short session or a half day
  counts like any other day.
- **A stock's day is its regular hours**, with the pre- and post-market shown too. The lines from the open start with the
  bar that opens at 09:30 New York (the legend says so before that); from the previous close they are there all day. How
  much is used and the low and high so far count regular hours only, and stay as they were at the close through the
  post-market. On an hourly chart the 09:00 bar holds the pre-market too, so those two show on the last bar only.
- The lines never squeeze the bars: they can be a whole day's range away, so the price scale does not make room for them.
  A line out of view is still in the legend.
- The names of level lines (ADR, pivots, swings) stand right of the last bar on a dark background, and the chart keeps room
  for them there, up to about a third of the bars in view. Where there is less (a phone), "54% used" goes first, then the price,
  so a name stays off the newest bars; the legend has both. Two lines at nearly the same price have their names one above
  the other, and they go around the names of an opening range or a session set.
- On a scale of its own (its legend row's ⋯ menu) the lines set the scale, as there is nothing else on it.
- A chart of bars with one price each (a FRED series) has no range to average: the legend says so and nothing is drawn.
- **On a chart whose bars start partway into the day** (15-second bars reach back about 12 hours) the lines draw from the
  day's open all the same; how much is used shows on the last bar only, and in bar replay not at all on such a day. A tick,
  volume, range or Renko chart whose first bar opens the session knows that day whole.

### Reading the other new ones

- **MA cross**: a fast and a slow average with the space between them filled in the chart's up color while the fast one is above
  and its down color while it is below, changed exactly where the lines cross. + Add another starts at 34 and 50, then 50
  and 200, then 5 and 12.
- **KAMA**: an average that follows a trend closely and hardly moves in chop.
- **Squeeze**: the dots on the zero line are red while the Bollinger Bands are inside the Keltner Channels (the market has
  gone quiet) and green while they are not; the histogram is the momentum, in TradingView's four colors.
- **Choppiness**: near 61.8 and over, sideways; near 38.2 and under, a trend. A big gap can take it over 100; the pane makes
  room for it then.
- **Bollinger BandWidth**: how wide the bands are, in percent of the middle, and its highest and lowest of the last 125 bars
  (dotted). Its period is 20, as Bollinger's own; the app's Bollinger Bands start at NinjaTrader's 14, so set one to the
  other to compare them.
- **Aroon**: how lately the highest high (Up) and the lowest low (Down) of the last 14 bars came: 100 is this bar.
- **Delta**: aggressive buys less sells in each bar, from the real trades. Bars whose buys and sells are not known are left
  empty and read "–", not 0: the minutes filled in from history before the app was running, and everything on a stock or an
  index chart. So on a new install it starts on the day you connected your feed.
- **Chaikin Money Flow** and **Accumulation/Distribution**: volume weighed by where in its range each bar closed, over 20
  bars (NinjaTrader 7 used 21) or as a running total. The total starts at the first bar loaded, so its height means
  nothing, only its direction.

### Higher timeframe: Timeframe and Wait for timeframe closes

TradingView's two inputs, at the end of every standard indicator's Inputs: an RSI 14 of 1-hour bars or an EMA 20 of
15-minute bars on a 2-minute chart.

- **Timeframe**: **Chart** (the chart's own bars, as before) or one above the chart's: 1m, 2m, 3m, 5m, 10m, 15m, 30m,
  1h, 2h, 4h, 1D, 1W or 1M, the chart's own custom timeframes above it (the timeframe menu's Custom group), or
  **Custom…** to type one, as TradingView's custom intervals: whole minutes up to a day (45m, 90m; 120m is 2h), hours
  up to 24 (3h), days (2D), weeks (2W) or months (3M). The indicator is worked out on that timeframe's bars, the ones
  its own chart shows (a 45m or 3h chart's: from the 17:00 CT open, or from the RTH open on an RTH chart, the day's last
  one cut at the close): the chart's session (ETH, or RTH with hours from the RTH open, 08:30 CT for ES and NQ), CME's
  holidays, halts and early closes (Thanksgiving's 12:00 CT halt, the 12:15 close the day after), a halt's short
  session in the next day's 1D bar. Then it is shown on the chart's bars. The legend and the pane header name it: "RSI
  14 3 · 1h", "RSI 14 3 · 45m".
- On tick, volume, range and Renko charts every timeframe is offered, matched by time.
- A timeframe below the chart's (a copy on 1h when the chart is switched to 4h) draws nothing, and its legend row or
  pane header says why. The chart's own timeframe is the chart's bars.
- **Wait for timeframe closes** (on unless you untick it):
  - **On**: each chart bar shows the indicator as of the last closed bar of that timeframe. It steps at the chart bar
    that ends with that bar (on a 2-minute chart the 10:58 bar, which ends at 11:00, shows the 10:00 hour) and holds
    until the next close, as a step line. A value never changes once drawn.
  - **Off**: each chart bar also takes in the forming bar of that timeframe, as of that chart bar's close. That forming
    bar is built from the chart's own bars in it so far: the first one's open, the highest high, the lowest low, this
    bar's close, their volume. Live, the last bar's value moves with every trade. At the chart bar that ends with a
    close it is the closed bar's value, the same as with Wait on.

What each chart bar sees, exactly:

- **When a chart bar closes**: a time bar at its open plus its length, cut at the day's close (16:00 CT, the RTH close
  on an RTH chart, a halt or an early close); a tick, volume, range or Renko bar when the next one opens,
  or at its session's close when that comes first (Friday's last one is over at 16:00 CT, not as Sunday opens).
- **When a bar of the higher timeframe closes**: the same way. An hour at the hour after the 17:00 CT open (on an RTH
  chart, after the RTH open; the last one at the close), a day at 16:00 CT or its early close, a week or month with its
  last trading day's close.
- **Each chart bar sees the bars of that timeframe closed by its own close**, the one closing at the same moment
  included. Nothing later: no chart bar ever sees a trade after its own close, on past bars, live or in bar replay. So a
  reload shows what the live chart showed, Wait on or off.
- **The forming chart bar** (live) shows a closed bar of that timeframe once a trade of the next one is in, or once
  its close time has passed (a quiet market, the session's close).
- **A chart bar that spans a close** of that timeframe (a 2-minute bar from 10:04 to 10:06 across a 5-minute bar's 10:05
  close: the chart's bars don't divide the timeframe) sees that close. With Wait off, the forming bar it shows is built
  from the stored 1-minute bars instead of the chart's own (from the longest bars that divide both: 3-minute bars for
  45m on a 6-minute chart, hours for 3h on a 2h chart, days for a week on a 2D chart), so it holds exactly the trades
  of that bar up to the chart bar's close (10:05 to 10:06), the value an intrabar alert sees then. Where there are no
  1-minute bars (a free-data chart) or the chart's bars don't end on a minute (seconds bars that don't divide a minute;
  tick, volume, range and Renko bars, which close at any time), it is estimated from the chart's bars as before (the
  spanning bar counts in the next bar), and the copy's legend row or pane header says so in its tooltip. The closed
  bars' values are exact either way.
- **The chart's first bars**: where they start partway into a bar of that timeframe, Wait off shows nothing until the
  next one starts (the start of that bar is not on the chart). That timeframe's own history before the chart's first
  bar (300 of its bars where there are that many) is loaded too, so the values there are settled.

**TradingView and NinjaTrader 8.** What follows is from published descriptions and search results, not checked in the programs
on their official sites (TradingView's "Multi-timeframe analysis: what do the Timeframe and Wait for timeframe closes
options do?", NinjaTrader's "Multi-Time Frame & Instruments"). Where the two differ, this follows TradingView:

- **The bar a close first shows on.** TradingView shows a closed bar of the higher timeframe on the chart bar that
  ends with it (Pine's request.security with no lookahead). NinjaTrader runs the chart's own series first when two bars
  close at the same time, so an indicator on an added 60-minute series shows the hour from the next chart bar, one bar
  later. The Tatanka HTF EMA keeps NinjaTrader's way; these copies TradingView's.
- **Wait off on past bars.** TradingView fills past bars with the last closed value and shows the forming value on live
  bars only, so its line changes when the page is reloaded. NinjaTrader shows forming values on past bars only with Tick
  Replay. Here past bars get the forming value from the chart's own bars, so a reload shows what the live chart showed.
- **Wait on, drawn.** TradingView puts a value only at each close and joins those points with a straight line (the bars
  between have no value in its Data Window). Here every bar has the last closed value, drawn as steps, and the data
  window shows it.
- **Sessions**: both follow the chart's session (RTH or all hours) for the higher timeframe's bars, as here.

**Free-data charts** (stocks, indices, crypto, currencies, FRED and EIA series: no stored 1-minute bars here): the
Timeframe works there too, on that timeframe's bars as its own chart gets them from the same source (AAPL's 1h chart's
for an RSI on 1h on AAPL's 5-minute chart; a FRED series' 1D chart takes 1W and 1M, its source's), fetched and polled as
that chart is (every 30 s, a day's every 2 minutes). They close on the exchange's clock: a US stock's hours from 08:30
CT (03:00 CT with ETH), its day at the 15:00 CT close (12:00 CT on NYSE's half days; 19:00 CT with the pre- and
post-market, 16:00 CT on a half day), a week with its Friday (Thanksgiving's Thursday and other NYSE holidays skipped),
crypto's days at 00:00 UTC (18:00 or 19:00 CT) and its weeks on Sunday, a currency's day at 16:00 CT (New York's 17:00
roll), a FRED or EIA value's at the next midnight in New York (23:00 CT).
A timeframe its source can't build (2W on a FRED series) draws nothing and says why. These charts have only price
alerts (ALERTS.md), so such a copy has no Add alert….

**Alerts**: Add alert… on such a copy watches its timeframe, on Bar close with Wait on (the moment the chart's line
steps) and Intrabar with it off (the forming bar's value with each trade, as the line moves); the dialog says so. A
typed one too (45m, 3h, 2D: the alerts run on any whole-minute or hour timeframe up to a day and on N days), checked as
each of its bars closes or with each trade; 2W and 3M take 1W and 1M and say so. On 1W
or 1M too: it watches the weekly or monthly bars, the copy's own values, checked as each week's or month's last trading
day closes (Wait on) or with each trade (Wait off). Channel
conditions (Entering, Exiting, Inside, Outside) from such a copy are on its timeframe too. With Wait on, a crossing
between two closes (the price crossing the stepped line mid-hour) is checked at the next close.

Not built: seconds as the higher timeframe (their bars reach only as far back as stored trades, and alerts don't run on
them); on a higher timeframe, Ichimoku's cloud ahead of the last bar and its lagging line (its lines and cloud show as
of each bar).

### For developers: how a copy is kept

A chart tab keeps its indicators in its list (`chartTabs[].own.inds`; a linked tab's in the chart's `inds`; a layout
cell's in `cN.inds`), saved in the workspace, as before. Each copy is one record (web/ta.js `indClean`); everything but
`type` and the parameters is optional, absent meaning the indicator's default:

```
{ id: 'k3f9a2x1', type: 'rsi', len: 14, smooth: 3,      // IND_DEFS[type].params, each within its limits
  v: 2,                                                 // saved since copies keep their color and levels
  color: '#b39ddb',                                     // the copy's own: its "main" plots are drawn in it
  src: 'hl2', ma: { smooth: 'bb' }, bbDev: 2.5,         // source, moving average types, xp numbers: only when not its own
  plots: [{ show, color, color2, opacity, width, dash, four, c4 }, ...],   // by IND_DEFS plot index, only what was set
  levels: [{ value, color, dash, width, opacity, show }, ...],             // all of them, once set
  fills: [{ show, color, opacity }, ...],              // by IND_DEFS fill index, only what was set
  scale: { label: false, precision: 2 },               // the last values on the price scale; decimals
  pane: { g: 'k3f9a2x1', n: 1, h: 0.8 },               // where it draws (indicator panes, below): only what is not its own
  tf: '1h', wait: false,                               // a higher timeframe (IND_TFS); wait only when off (below)
  hidden: true }                                       // the legend's eye
```

- Colors are `#rrggbb`, or (in IND_DEFS only) the tokens `main` (the copy's color), `signal` (orange), `up` and `down`
  (the chart's candle colors, followed as they change). A plot color equal to its default is not stored, so it keeps
  following the token. `dash` is `solid`, `dashed` or `dotted`; widths are 1 to 4; opacity 0 to 100.
- **IND_DEFS** (web/ta.js) says what each indicator has: `plots` (each one's output, kind `line`, `step`, `hist`,
  `dots`, `level`, `candle`, `value`, `mark` or `leg`, label, default color, width, dash, opacity, whether its last value goes on the scale),
  `levels` (TradingView's defaults), `levelsWas` (the levels drawn before they could be set), `fills` (kind `levels`,
  `plots`, `above`/`below` (between two plots only where the first is over or under the second: MA cross) or
  Ichimoku's `cloudUp`/`cloudDown`, with `was`: shown before), `swatches` (the Studies row's color boxes
  where one color can't stand for it) and `more` (a second copy's next setting, indAdd; `sets`: a pair of them).
  - A `value` plot is a number in the legend and the data window, never drawn (ADR's average and used). `mark` and `leg`
    are the triangles and legs web/indmore.js draws from the runner's `turns` (`i: null`: no value a bar, so Save data
    has no column for them).
  - Further words on a definition: `tfs` (the only timeframes it is worked out on, "wait" off: ADR), `stretch: false`
    (its lines never count in the price's scale), `quick` (the choices its Studies row has too: the pivots' formula), `unit` (a
    size that goes with its unit: ZigZag), `alert: false` (none offered: Accumulation/Distribution, whose total starts at the
    first bar loaded; `no_alert` in ta.py says why to a request for one), `final` (its lines only move at a close, to a new turn), `grow` (the
    pane's fixed range makes room for a value past it), `why(v)` (what the legend says in place of its values), `note(v, i)`
    (added to a level's label). On a plot: `show: false` (off to start with), `legend: false` (left to the data
    window), `text` (words in place of the number), `tail(v, c)` (words after it), `fmt`, `four` (the four colors on).
- **How to add one**: a runner in web/ta.js and its twin in ta.py (`step(bar, commit)` gives its values; the forming bar
  steps with commit false and must leave no trace); an entry in `IND_DEFS` and in `IND`, in the same order, with the same
  settings and lines, and its `LABELS`; its case in `indRunner` and `runner`; a palette in `IND_COLORS`; what a new alert
  starts against in `IND_AGAINST` (a value, or one a line with its direction, so that it can fire as it stands); `IND_NT`
  (web/indmore.js) if its formula is NinjaTrader 8's; notes on its settings in `IND_INPUT_NOTES`; a case worked out by hand in
  `tests/test_ind_more.py`. The Studies search, the dialog, panes, higher timeframes, presets, Save data and alerts come by
  themselves, and `test_ta.py`, `test_ind_style.py` and `test_ind_htf.py` pick it up.
- **Upgrade**: a list saved before (no `v`) is read through `indsFrom` (web/app.js): each copy without a color takes
  the one it showed (by its place among its kind's, IND_COLORS), and `indUpgrade` (ta.js) writes the levels it drew
  (dim and dashed) and turns off the fills it never had, so it draws as before. A copy without an id gets `n<place>`
  until the list is saved again. `server/tests/ind_fixtures/main_draw.json` is what the code before this drew for such
  records, and `tests/test_ind_style.py` holds every series to it.
- **Dialog**: `indStdAdapter('ind:<id>')` (web/app.js) is the copy's adapter for web/indicators.js: `indSchema` gives
  its rows (groups Inputs, Style, Levels, Fills, Price scale; the control types `plot`, `levels` and `fill` are
  indicators.js'), `indStdValues` the record as flat values, `indRecord` the values back as a record keeping only what
  differs from `indFresh` (the copy at its defaults, its color kept). Presets are templates of kind `ind:<type>`.
- **Drawing**: `makeInd` makes a series per plot from `indStyle` (the plot's style, tokens resolved), levels as price
  lines on the first plot shown, fills with `IndFillPrimitive`, Ichimoku's cloud with `IchimokuPrimitive`, pivots with
  `IndLevelsPrimitive`. A pane indicator's header (name, values, eye, ⚙, ⋯) is HTML over its pane (`paneHds`).
- **Apply to all charts**: `indsAllCharts` puts the record on the copy of its kind in the same place (`tkIndsPut`,
  web/layout.js) on every tab here, then `workspaces.indsAll` on the other chart positions and saved workspaces.
- **Alerts** compute from the parameters only (ind_alerts.py `clean_line`, ta.py); the style never reaches the math.
  `tests/test_ind_style.py` checks that an alert started from a styled chart copy computes the chart's values.

### For developers: indicator panes

TradingView's pane controls (Move to, Pin to scale, Move pane up and down, Maximize pane, Collapse pane) on the standard
indicators, a pane above the price pane, and the price pane's own moves from the Tatanka studies' legend rows.
Everything is on each copy's record, so a tab, a layout's chart, a workspace and an indicator template keep it with
the rest of its settings (`studyStore('inds')`); nothing else is stored.

1. **Record** (ta.js `indPaneClean`): `pane` holds only what is not the copy's default; absent, it draws where it always
   did (an oscillator in a pane of its own below the others, an average on the price pane, Volume MA on the volume's
   scale). `g`: its pane, `'price'` or a key the copies sharing one pane have (a copy's own pane's key is its id, so an
   RSI alone needs no `g`); `scale`: on the price pane, `'own'` or `'price'` where not its kind's default (an
   oscillator's is `'own'`, an average's `'price'`); `n`: its pane's place from the top; `h`: its pane's height against
   the price pane's (1; a new pane is `IND_PANE_H`, 0.5); `max`: its pane fills the chart; `up`: its pane is above the
   price pane; `fold`: its pane is collapsed to its header; `pmax`: the price pane fills the chart (on every copy: no
   copy stands for the price pane). A pane's `n`, `h`, `max`, `up` and `fold` are written on every copy in it, so
   removing one leaves them with the others, and the pane goes with its last copy. A record without them is a pane below
   the price pane, at its height, as before. A key stays a key after the copy it came from is removed or moved out;
   `indAdd` never gives a new copy an id that is a pane's key.
2. **Layout** (web/app.js): `indPanes(cfg)` gives the price pane's copies, the indicator panes from the top (those `up`
   first, then those with an `n`, then the rest in the list's order; a pane's `n`, `h`, `max`, `up`, `fold` are its
   first copy's; one maximized at most, the price pane first), `above` (how many are above the price pane), `pmax` and
   each copy's scale on the price pane. The library makes a pane only at the next index, so pane k is made at k + 1 and
   then `indsMake` moves the price pane below the ones above it (`chart.swapPanes`, the model's: `moveTo` needs the
   pane's widget, not made yet at the start) and sets `S.pp`, its place (`pp()`; `indLib(lay, k)` is pane k's).
   `indPlaces` gives `lib` too, the place in the library; `at.pane` stays the place as made (0: the price pane).
   `indPlaces` gives each copy its pane number, its row in its pane's header (`k`) and its price scale: `''` the pane's
   own (the axis), `'vol'`, or `i-<id>` (an overlay scale of its own, no axis). In a shared pane the copy whose id is
   the pane's key (else the first) has the pane's scale and the first row; each other copy has `i-<id>`, so each
   autoscales on its own (RSI and Stochastics have the fixed 0 to 100 range, `IND_DEFS.range`, so they line up; MACD
   fits itself). Such a copy's last values stay off the axis (`tags: false`, makeInd) unless it has the axis copy's
   fixed range; a copy on the price pane on its own scale never puts them there. `indsMake` calls `makeInd(c, at)` in
   pane order (the library makes a pane when the first series asks for its index); `makeInd(c)` with no place is the
   code from before, which `tests/test_ind_style.py` holds to `main_draw.json`. `indPaneSizes` sets the stretch factors
   (price pane 1, each pane `h`, a collapsed one the share that makes it `IND_FOLD_PX` (7 px and 19 a header row) of the
   panes' height, again when the chart's height changes or once the panes are drawn), or for a maximized pane (the price
   pane with `pmax`) 1 and 0.003 for the others, turns off `layout.panes.enableResize` while one is maximized, and puts
   `pane-max` on `#chart-wrap` when it is an indicator pane (style.css hides the price pane's legend and controls); the
   price pane's shows Restore pane by the legend (`ppRestore`). `makeInd` with `at.fold` makes the copy's series
   invisible, no levels, fills or cloud, and its pane's axis numbers transparent; its values go on in its header. **The
   price pane's place**: `pp()`, `ppTop()` (its top in the chart: the panes above and their 1 px separators), `ppSize()`
   (`paneSz`: none before the library draws a pane). Everything drawn on the bars or measured on them goes by them: the
   price scale is `candles.priceScale()` (`PS`; `chart.priceScale('right')` is the top pane's), the legend and the AMT
   dashboard at `--pp-top` (`layoutControls`, again from `paneHds` once the panes are drawn), the + and its price, the
   crosshair's price (`p.paneIndex === pp()`, `p.point.y` the pane's own row), the right-click menu, the price axis'
   drag, wheel and lock, alert lines, anchored VWAP handles and drawings (`env.pane` in web/drawings.js). Levels (price
   lines), fills and Ichimoku's cloud hang on the copy's series, so they go with it.
3. **Edits**: `indPaneEdit(edit)` takes `indPanes()`, lets `edit` change it, writes every copy back (`indPaneKeep`,
   only what differs from its default) and draws again (`indsChanged`). The edits: `indPaneMove(id, ±1)` (past the price
   pane it changes sides: `above` ± 1), `pricePaneMove(±1)`, `indPaneMax(id, on)` and `pricePaneMax(on)` (`paneMaxSet`),
   `indPaneFold(id, on)` (maximizing a collapsed pane expands it, collapsing a maximized one restores it),
   `indMoveTo(id, key | 'price' | 'new' | 'newUp', scale)` (a new pane goes right under or right above the one it left,
   on its side of the price pane; from the price pane the first below it or the last above it; keyed by the copy's id
   when no pane has it), `indScaleSet(id, scale)`. Every one but Maximize restores a maximized pane. An average moved
   out and back has no `pane` again.
4. **Heights**: the library says nothing when a separator is dragged (it changes the two panes' stretch factors). After
   any press ends (`pointerup`, `touchend`), `indPaneHeights` reads every pane's stretch factor against the price
   pane's (at `pp()`) and, if one changed, writes `h` on every copy and saves without drawing again (`indsSave`); a
   collapsed pane keeps its `h` and goes back to its header's height.
5. **Menu and keys**: `indMenu(id)` (header ⋯, legend ⋯, right-click) adds `indPaneItems(c)` (Move pane up and down,
   Maximize, Collapse, the panes next to it on its side of the price pane, Merge into the others, new panes above and
   below; on the price pane `pricePaneItems` first); `menuAt` opens a menu under its button and, opened from the
   keyboard (`detail` 0), focuses its first item (`ctxFocus`; `#ctx` takes ↑ ↓ Home End, Esc gives the focus back to the
   button). The header's `keydown`: Shift+↑ / Shift+↓ is `indPaneMove`. Every legend row now has a ⋯ and is reached with
   Tab (`tabIndex`; its buttons show on `:focus-within`): `studyMenu(id)` is a standard indicator's `indMenu`, else a
   Tatanka study's (Settings, Hide, Add alert where it has them, `pricePaneItems`, Remove; also its right-click menu);
   Enter on the row opens it, Shift+↑ / Shift+↓ is `pricePaneMove`. The shortcuts dialog's "Indicator panes" rows are
   made in app.js (web/index.html is left as it is).
6. **Headers** (`paneHds`): one row per copy in an indicator pane (`ind.at.pane > 0`), the rows of a pane one under the
   other in `k` order; none in a pane shorter than 24 px (a maximized pane's neighbours), and only the rows that fit in
   a short one. The maximized pane's first row shows **Restore pane** (`.lg-restore`), a collapsed pane's **Expand
   pane** (`.lg-expand`); a Wait-off copy's estimated forming bar is in its tooltip (`htfNote`). A copy on the price
   pane is a legend row (`legendRows`, by `ind.at.pane`), with a ⋯.
7. **Data window and pictures**: `indDataCells(i)` lists the copies by pane from the top (`at.lib`, the price pane in
   its place) and row (`dw-pane` marks each other pane's first, a rule in style.css); `indValueParts(ind, v, prev,
   true)` gives each line's name. `chartImage` writes the pane headers where they are on screen, skipping hidden ones (a
   collapsed pane's) and dimming a hidden copy's; it leaves the price pane's legend rows out (a copy on the price pane
   is named on the screen only).
8. **Apply to all charts** sends the record without `pane` (`indStdAdapter.applyAll`), and `tkIndsPut` (layout.js)
   keeps the other chart's copy's `pane`, as its id and eye. The dialog's `indRecord` keeps the copy's `pane`.
9. **Scale price chart only** (`priceOnlyLayout`) leaves a copy on a scale of its own (`i-<id>`) alone, so it keeps
   fitting its values.
10. **Tests**: `tests/test_ind_panes.py` (node: records saved before drawn as main did through the new layout, where
    each copy draws, merged copies' levels, fills and ranges, every edit on the records, heights, maximize, the
    record's cleaning, the dialog and Apply to all charts) and `tests/test_pane_page.py` with `pane_page.js` (Chrome:
    the menu, Shift+arrows, maximize from the keyboard, the price pane and back, the data window and picture, a
    dragged separator over a reload, tabs, a two-chart layout, the workspace, removing from a shared pane).
    `tests/test_ind_panes_above.py` (node: the record, the panes above made and the price pane moved, every move past
    the price pane, collapse and the price pane's maximize on the records, a collapsed pane's height, the menus) and
    `tests/test_pane_above_page.py` with `pane_above_page.js` (Chrome: Move pane up and Shift+↑ above the price pane,
    the legend, the +, the right-click price and the price axis below it, Move to new pane above and a reload, a
    collapsed pane's header still moving, the AMT Toolkit's ⋯, its Shift+↓, the price pane maximized and restored).
11. **Not built**: a second visible axis (TradingView's Pin to left scale; the library has one left scale for the whole
    chart, so a merged indicator's scale has no axis). For the Tatanka studies (AMT Toolkit, TPO, Level Lines, the
    volume profiles, VWAPs, Gap Analysis, If/Then, HTF EMA, Daily SMA x4, opening range, ES levels on SPX): their ⋯
    moves and maximizes the price pane; left out are Move to, Merge into, a new pane and the price or own scale (each is
    drawn on the bars at their prices, by primitives on the candles' series and the bars' scale: in a pane of its own it
    would mark nothing) and Collapse pane (the price pane holds the bars, the drawings, alert lines and the + that every
    study and the chart's own controls stand on).

### For developers: source and moving average inputs

The record keeps them only when they are not the indicator's own, so absent means NinjaTrader's formula as before and
a list saved before needs no upgrade (`tests/test_ind_style.py` holds every series of the first 33 to
`ind_fixtures/main_draw.json`).

1. **Record** (ta.js `indClean`, ta.py `clean_calc`): `src` (a key of `IND_SRC`: `open`, `high`, `low`, `close`,
   `hl2`, `hlc3`, `ohlc4`, `hlcc4`), `ma` (`{ <slot>: type }`), and the xp numbers by key (`atrLen`, `maLen`,
   `bbDev`). Each is dropped when it is the indicator's own; a bad one is dropped (the chart) or refused (the server).
2. **IND_DEFS** says where they apply: `src` (the default source; absent: none), `ma` (`{ slot: [default, [[type,
   label, short], ...], label] }`; `short` is what `indTitle` adds when picked), `xp` (as `params`, with `on: [slot,
   types]`: used only with those types), `order` (the Inputs rows' order, TradingView's for RSI). A plot or fill with
   `on` is drawn only with those types (`indOn`): `makeInd` makes no series for it and `ind.plots` holds the drawn
   ones; `indLinesOn` gives the lines a copy draws (If/Then's Input series and the alert dialog list only those, so
   names saved before stay the same). ta.py's `IND` has the same `src`, `ma` (`{slot: (default, ((type, short),
   ...))}`), `xp` and `on` (by line); `tests/test_ta.py` checks the two tables against each other.
3. **Runners**: `IND_SRC[name](bar)` (ta.py `SRC`; a runner keeps the name, so a pickled one goes to a worker) where
   the close was read, and `maRun(type, n)` (ta.py `ma_run`) over NtSmaRun, NtEmaRun, TaWmaRun, TaSmmaRun (`rma`),
   TaVwmaRun, TaHmaRun, TaDemaRun, TaTemaRun, each `step(x, commit, volume)`. `TaSmoothRun` (`Smooth`) is RSI's and
   CCI's smoothing line and bands, `TaTrRun` (`Tr`) the true range for Keltner's True Range and ATR's other smoothings.
   The default paths are the code from before, so they give the same numbers bit for bit.
4. **Dialog**: `indInputs` gives the Inputs rows (`by`: param, src, ma, xp) with their notes (`IND_INPUT_NOTES`) and
   dialog names (`IND_INPUT_LABELS`); `indStdValues` and `indRecord` map them (an ma value is its label in the dialog).
   `IND_TV` holds TradingView's settings, given to the dialog as the adapter's `builtins()` (Presets ▾, indicators.js).
   A row can change others: `moves(now, was, get)` gives the settings that go with it (`unit` in IND_DEFS: ZigZag's size with
   its unit), `redo` names the rows drawn again, `greyed(get)` says why a row's colors do nothing now; `noline`: no width or
   line style (marks, legend values). `ST_READY` (app.js) are the results only a search shows: settings ready made for a row,
   under the name people look for (Woodie, Awesome Oscillator, the session sets).
5. **Alerts**: `indDlgBuild` builds the same rows (from `indInputs`, each in a `label.al-ip` with its name),
   `indDlgLines` the lines the settings draw, `indDlgBody` sends what is not the indicator's own;
   `ind_alerts.clean_line` checks them with `ta.clean_calc` and refuses a line the settings never draw (`ta.line_on`);
   `line_name` and the chart's `indLineName` add `calc_words` / `indCalcWords` to the name. A channel
   (`ind_alerts.CHANNELS`: `enter`, `exit`, `inside`, `outside`) keeps its upper bound in `b` and its lower bound in
   `c` (each a line with the same settings or `{value}`; `a` the price or a line); `met` takes the three values, a
   bound counting as inside. The dialog's `indChanDefaults` (`IND_CHAN_PAIR`: the lines a channel starts on) and
   `indChanBody` make them, `indChanName` and `ind_alerts.channel_name` name them alike (`tests/test_ind_channel_*.py`).
6. **Tests**: `tests/test_ta.py` (every source, every type in every slot and each xp number, chart against server bar
   for bar), `tests/test_ind_style.py` (every combination through the alert dialog, the server's check and both
   formulas), `tests/test_ind_tv_reference.py` (against TradingView's formulas written from Pine's reference manual).
   Not built: another indicator's line as a source (`line:<id>:<line>`), and a smoothing line on OBV and the moving
   averages (TradingView has one there too).

### For developers: higher timeframes

1. **Record** (ta.js `indClean`): `tf`, one of `IND_TFS` (1m to 1M) or a typed one (`indTfOk`: whole minutes to 1440,
   hours to 24, days, weeks and months to bars.py's `CAL_MAX`; `indTfParse` reads what is typed, "45 min" as 45m, 120m
   as 2h), and `wait: false` only when off; absent, the chart's bars as before, so a list saved before needs no
   upgrade. `indTfOf(c, spec, kind)` gives the timeframe a copy uses on a chart (`{tf: null}`: the chart's; `why`: below
   the chart's), `indTfChoices` the dialog's. `indTitle` adds ` · 1h`.
2. **Mapping** (ta.js `IndHtf`, `indHtfAll`): `at(bar, end, h, hEnd, keep, now)` takes the chart's bars in order, each
   with when it closes (`end`), and the higher timeframe's bars with when each closes (`hEnd`). It steps the runner
   (`indRunner(c, false, span)`, the copy's formulas) through those with `hEnd <= end`; for the forming chart bar
   (`keep` false) only those a later bar follows or whose close `now` has passed. Wait on returns the last closed one's
   outputs (`IND_NONE` before any), Wait off a step not kept on the forming bar built from the chart bars since the last
   close (`agg`, stamped with that bar's open `h[k].t`), and the closed one's at the chart bar ending with it. A chart
   whose first bar is partway into a bar marks that `agg` `cut`: none. Nothing here reads a bar of the higher timeframe
   that has not closed by the chart bar's end, so no chart bar sees a later trade; the forming bar's own data never
   comes from the server. `at(..., m)`: with finer bars (`htfFine`), Wait off builds the forming bar from those opened
   in it before the chart bar's end (`fine`: kept for closed chart bars, `mi`/`ma`; none in it yet, the closed one's
   value; where they don't reach back to its open, the chart bars' `agg`).
3. **Bars** (web/app.js): `htfWant` gives the timeframes the copies need and, for a Wait-off copy whose timeframe the
   chart's bars don't divide (`htfDivides`), the finer bars (`htfFine`: the greatest common length in minutes, or 1D or
   1W for days, weeks and months; none on a free-data chart, seconds, tick, volume, range or Renko charts, where
   `htfNote` is the tooltip that says the forming bar is estimated), with how far before the chart's first bar they
   must reach (`fine`: the copies' longest timeframe; `htfOlder` loads them back that far, not `HTF_WARM` bars).
   `S.htf[tf]` per timeframe, shared by its copies: `htfFeed` subscribes over the chart's
   websocket (`{op: 'sub', spec: tf, rth: S.rth}`, ids from 5e6; the server's chart series for that timeframe, as for a
   chart), called when the copies change and by `htfData` as the chart's bars come when the symbol, session (`htfKey`)
   or connection is another, `htfHistory`, `htfBars`, `htfReload`, `htfError` take its messages (before the compare lines', which take
   every id over theirs), `htfOlder` loads older ones from `/api/older` until `HTF_WARM` (300) come before the chart's
   first bar. `htfEnds` is `barCloseMs(bar, tf)` (barCloseMs takes a timeframe now: the countdown's closes, with
   holidays), `htfChartEnd` the chart bar's (`barCloseMs`, or the next bar's open on tick, volume, range and Renko
   charts, bar replay's `e`). `htfData` gives the bars a copy may use (and the finer ones, `m`): in bar replay those
   opened before its clock, the clock as `now`. On a free-data chart (`S.ext`) `htfOf` takes the timeframes its source
   charts (`specOk`), `htfExtLoad` gets each from `/api/ext/bars` (keyed `ext|symbol|rth|tf`, no subscription) and polls
   it as that chart polls (`extEvery(tf)`), a poll's bars joined by `htfBars`; `extClose` (with `extDayEnd`, `nyseDay`)
   is when a bar closes on the exchange's clock, for that timeframe's bars and the chart's alike (a future's from Yahoo:
   `barCloseMs`). The free-data chart's legend lists the standard indicators now (`indLegendRows`).
4. **Drawing**: `indFull` and `indLive` take `htfFull` and `htfStep` for a copy with a timeframe (the engine kept between
   updates; `htfStale` asks for a full pass when bars a copy took as closed change, older ones come, or the replay clock
   goes back). A message that opens a bar of the timeframe draws again (`htfRedraw`); `htfWake` draws again when one
   closes inside the forming chart bar with no trade. `makeInd` draws lines as steps with Wait on; a copy below the
   chart's timeframe draws nothing and `htfWhy` says why (`indParts`, `legendRows`). Ichimoku on a higher timeframe
   fills between the spans as each bar shows them (`ichimokuState`: `ia`, `ib`, no shift) and has no lagging line; the
   regression channel runs through its last bars' closes (`htfPositions`).
5. **Dialog**: `indTfRows` adds Timeframe and Wait for timeframe closes at the end of the Inputs; `indStdValues` and
   `indRecord` map them (`'Chart'`: none). Its `custom` ({label, title, placeholder, message, check}) is a choice the
   dialog (web/indicators.js) adds to a select: Custom… asks for one (`env.ask`), `check` gives its value or what is
   wrong, and it joins the list. **Alerts**: `indDlgDefaults` sets `dlg.htf` from the copy and starts the alert on its
   timeframe (`indAlertSpec`; `indSpecOk`: whole minutes and hours to a day, N days, 1W and 1M, as `clean_params`
   takes them; `alSpecs` adds a chart's or a copy's own to `IND_SPECS`' list) with Bar close or Intrabar;
   `htfAlertNote` says what it watches. An alert on 1h (or 45m, 3h, 2D) runs on that timeframe's series, the same bars
   and formulas; one on 1W or 1M (`ind_alerts.clean_params` takes those two, not 2W or 3M) on the server's weekly or
   monthly series, built as a 1W or 1M chart's (the subscription a copy on it draws from), a week's close checked once
   its last trading day is over (`_ended`, the watchdog's check when the market shuts).
6. **Tests**: `tests/test_ind_htf.py` (node: by hand; what each chart bar sees against the server's bars on ETH, RTH,
   Thanksgiving's halt and early close, 3-minute bars on 5 minutes; every indicator against that timeframe's chart and
   ta.py; cuts of the history live and in replay; tick, range and volume charts; the record, the dialog, the alert
   dialog, an alert fed the same trades, on 1h and on 1W and 1M over months of trades with their holidays, bar for bar,
   and the server's own load of a 1W and a 1M alert against a chart's history; the subscriptions) and
   `tests/test_ind_htf_page.py` with `htf_page.js`
   (Chrome: the dialog, steps, Wait off, legend, data window, picture, Add alert, a 4h and a tick chart, replay, a
   template, a two-chart layout). `tests/test_ind_htf_custom.py` (node: what is typed; 45m, 3h, 2D bars and closes
   against the server's, every indicator against that timeframe's chart and ta.py; their alerts in the dialog and the
   server's, a 45m alert fed trades; which pairs need finer bars and which are estimated; uneven ones exact for every
   indicator from 1-, 3-minute and hourly bars, the server's intrabar value bar for bar, no lookahead with them, the
   subscription), `tests/test_ind_htf_free.py` (node: a stock's hours, days and weeks on its clock against ext.py's
   bars, crypto, currencies, FRED and a future's clocks, every indicator on a stock's 1h, 1D and 1W, the timeframes a
   free-data chart takes, the polled bars) and `tests/test_ind_htf_more_page.py` with `htf_more_page.js` (Chrome: 45m
   typed in, its bars a 45m chart's, its alert; the 1-minute bars of a Wait-off 5m on a 2m chart; AAPL's 1h copies).

## Level Lines

Studies ▾ → **Level Lines**. A port of the NinjaTrader Level Lines v1.1.1 OnRender: a range (top, bottom, optional
midline and shading) and any number of custom lines, labels on the right above each line with the price, moved
down instead of overlapping. Range and lines are per symbol, on the Plan tab.

- **Shared, as NinjaTrader's Sharing mode** (Source and Follow): every chart of a symbol shows its range and levels,
  and a micro shows its full-size contract's: ES/MES, NQ/MNQ, YM/MYM, RTY/M2K, CL/MCL, GC/MGC, SI/SIL, HG/MHG. Typed
  on an MES chart, they are ES's. NinjaTrader shares within one contract month; here a symbol's levels stay through
  a roll. Only the range and levels are shared: each chart keeps its own line styles, labels and shading, where a
  NinjaTrader Follow chart draws its Source's. Levels an MES chart had of its own before this went to ES, unless ES
  had some: then ES's show on both, and MES's old ones are listed on the Plan tab of both charts to copy from until
  you dismiss them.
- **Level Lines 2** (its row's **+ Add another**, up to 4): its range and levels are this chart's only, in its
  Settings, as a second Level Lines with Sharing mode Off in NinjaTrader's guide.

- Colors in a level as NinjaTrader reads them: a WPF color name (Orange, Magenta, Gray; not the CSS-only ones such as
  Grey) or hex `#RGB`, `#ARGB`, `#RRGGBB`, `#AARRGGBB` (alpha first: `#80F0` is a see-through green). Anything else
  takes the Default line's color.
- A line between ticks (a range's mid on an odd number of ticks, a level typed off the tick) is labelled at its own
  price, with the decimals the instrument shows and up to 4 more: ES 5027.625, ZN 110.50781 (not the 32nd it rounds to).
- The range lines' Opacity (in their line settings, 0-100) applies to the line and its label, as NinjaTrader's Stroke
  opacity. The Default line has none: NinjaTrader draws each custom level at full opacity, whatever the Default
  line's. A see-through custom level takes an `#AARRGGBB` color.
- The label font has Bold and Italic, as NinjaTrader's.

## Tatanka AMT Toolkit

Studies ▾ → **Tatanka AMT Toolkit**. A line-for-line Python port of the NinjaTrader AMT Toolkit v1.2.4
from tatankatrading/tatanka-indicators (MPL 2.0; the ported files keep its license header). It runs on the
server, so it draws the same lines the NinjaTrader version does and can alert with no chart open.

- Draws: IB high/low and extensions, overnight high/low, prior day/week/month levels, naked POCs, poor
  highs/lows, single prints, the developing profile in the right margin, past profiles, the 80% rule fill,
  and the dashboard (session, day type, pivot, overnight inventory, open type, ATR, 80% rule).
- The daily levels (Plan tab) feed it as PIVOT/RES/SUPP lines (the Daily levels study's plain lines are hidden
  while it is on). Levels more than one trading day old show a STALE LEVELS warning, as in the original.
- Engine bars are 1-30 minutes: minute charts use their own size, longer time charts 30, tick/volume/range
  charts 5, made smaller where the instrument's regular hours don't open or close on them (GC's 07:20: 10-minute bars
  on a 30-minute or longer chart, 5 on a 15-minute one; a 20-minute ES chart 10), so the IB and the RTH open start
  where they should. With Use Instrument Hours off (below) those are ES's hours on every instrument (a 30-minute GC
  chart runs on 30-minute bars, as NinjaTrader v1.2.3). NinjaTrader works on the chart's own bars: there a 15- or
  30-minute GC chart starts the IB and the RTH open at 07:30, the first bar at or after 07:20. It loads the last 90
  days of stored 1-minute bars, or 400 with Profile Period on Yearly (NinjaTrader's guide sets Days to load the same
  way), so the year's profile starts at January 1. The server keeps 12 months and more; backfill first. A Yearly load
  takes about four times as long (a 5-minute chart on a year of minutes: about 12 s, against 3 s), on the server's
  study workers (one on a 4-core computer), so other Toolkit loads can wait behind it. While the alerting Toolkit
  loads again (after each close's prior-day job, or a gap fill), the one it replaces keeps watching the live prices
  for level alerts.
- **The prior day's value** (pdPOC, pdVAH, pdVAL and the 80% Rule) comes from that day's **trades** at one-tick
  rows, as a tick volume profile and the Session VP do, for the RTH sessions NinjaTrader downloads ticks for: **Value
  From Ticks (Sessions)** in *4. Previous Day Value & 80% Rule* (5 by default, 0 to 20) counted back from when the
  Toolkit loads (weekdays of the RTH Session for VA, a holiday's included), then each one that closes while it runs.
  Older sessions, and every one at 0 (or with the 80% Rule section off), come from 1-minute bars, as NinjaTrader's.
  For the last 7 days, with the NinjaTrader add-on connected,
  the trades are **NinjaTrader's tick history** for the session (asked of the add-on as a gap fill is, not stored), so
  the values are worked out from the same trades as the NinjaTrader AMT Toolkit (the trades
  recorded here can differ from them by a few hundred contracts, a few ticks on a value area edge); a trade stamped on
  the minute counts in the minute it ends, as NinjaTrader's bars. Otherwise, the trades stored here (a minute with none:
  its 1-minute bar's volume spread evenly over its ticks); a recent day worked out that way is asked of NinjaTrader
  again after a restart. Each day is worked out once in the background and kept; until it is, and for older
  sessions, it comes from the day's minutes as in the NinjaTrader original (each minute's volume spread over
  its range, in rows of the Profile Row Scale), which on a fast day can put the POC 20 or more points away (NQ, Nov 5:
  26902.50 from minutes, 26880.00 from trades). Its value area is **Value Area %** in *4. Previous Day Value & 80%
  Rule*, a fraction (0.68 by default; 0.70 to compare with a 70% profile). The one in *11. Volume Profile* is the
  developing profile's.
- With *11. Volume Profile → Profile Period* on Session (its Session Time on the same hours, 08:30-15:00 CT), the
  prior day's drawn profile comes from the same trades as its pd lines at one-tick rows (v1.2.1), so its tallest row
  is pdPOC and its shaded value area ends at pdVAH and pdVAL when the two Value Area % match. A Weekly or longer
  profile shades the whole period's value area.
- **The current profile** (Profile Period Session or Weekly, the default), its POC and value area and the Developing
  POC, VAH and VAL lines come from the period's **trades** at the Row Scale's rows (v1.2.2), as a tick volume profile:
  the stored ones from the start of the session or week as the Toolkit loads, then each live trade. A minute whose
  trades don't add up to its 1-minute bar's volume (gap-filled history is bars only) is spread over its range as
  before. Monthly and Yearly profiles and older weeks come from 1-minute bars (at Calc Precision's bars, v1.2.3).
  **Profile From Ticks** (*11. Volume Profile*, on by default) off: 1-minute bars only, as before v1.2.2.
  Loaded over a weekend or a holiday (Monday before the session, say), a Session profile is the last session that
  traded, from its trades (v1.2.3); a Weekly one after a Friday holiday halt starts at Thursday's 17:00 open. A
  Session Time through midnight (1700-1600, a whole Globex day, or 1700-0830) is one profile from its start (v1.2.3;
  it split at midnight).
- Every pd line (pdHigh, pdLow, pdOpen, pdPOC, pdVAH, pdVAL) switches to the session just closed at its close
  (15:00 CT; CL's 13:30), and that session's profile is redrawn from its trades at the same moment (v1.2.2; before,
  they waited for the 17:00 open, all weekend after a Friday). Live, the close's trades are worked out in a few
  seconds: the lines and profile come from its minutes until then. From the close to the 17:00 open the new lines
  start at the close and the chart keeps the old ones over the day before it; today's 80% Rule fill, OPEN and day type
  stay measured against the value in force at today's open.
- When a session's trades are worked out after the Toolkit loaded (at its close, or on a first load), it loads again
  with them, so it draws what NinjaTrader draws once it has the ticks (its load waits up to a minute for them). For a
  chart that stays open, that reload, and one after a gap fill, keeps the sessions Value From Ticks took from trades
  (those counted when the chart loaded the Toolkit and each one closed since), as a running NinjaTrader chart keeps
  them: at the close it shows what that chart shows when the ticks come. A Toolkit no chart shows (the alerts' alone,
  or one whose charts closed) counts them afresh at the reload, so a chart opened later draws what a NinjaTrader chart
  opened then draws. New settings count them again from then, as NinjaTrader's reload does. Charts that run the
  Toolkit on the same symbol, bars and settings share one: one opened while another is open draws the sessions of the
  one open longest (its load and each close since), and its own from the first reload after that one closes, where
  NinjaTrader counts them from each chart's own load (the pd lines of the oldest of them can differ). A NinjaTrader
  chart whose download outlasts its load's wait clears today's 80% Rule fill drawn before they came (until it
  reloads); this one draws the whole fill. Prior days worked out for a replay load only the replaying charts again.
- The **DAY TYPE** is measured against today's IB (IB Calc Period) once it is complete, and against the overnight
  range before that. It says Non-Trend Day only after today's IB (v1.2.3). With an IB Calc Period from 09:00, it read
  yesterday's IB from 08:30 to 08:59; with one to 10:00, NinjaTrader said Non-Trend Day from 09:30.
- **Alerts** run on the timeframe and own settings of the chart you switched them on from (as NinjaTrader alerts per
  chart), so they fire at the lines that chart draws. To move them to another chart's, switch them off and on there.
  Alerts switched on before this version run on a 5-minute engine with the symbol's settings until switched again.
- **Settings…** opens every Toolkit setting in the Indicators dialog (above): the same 19 groups, checked the way
  the indicator's own validation does; the Toolkit reloads on Apply. Each chart's own, like the other indicators
  (the server runs one Toolkit per distinct set of settings; charts on the same settings share it), except:
  - the **alert settings** (the Alerts group, every group's Alert switches and the level zones' width, which Zone
    Entry alerts use; marked with the symbol in the dialog), which are the **symbol's**: the same on every chart of
    it, as AMT alerts come from one run per symbol. Turning one off on an NQ chart turns it off on every NQ chart, tab
    and device, and leaves ES's as they are; Apply to all charts on an ES chart gives them to ES's charts only. Each
    instrument has its own (micros too: MES's are not ES's); one added later starts at NinjaTrader's defaults.
  - the **levels file**, which is the same on every chart and symbol (`{root}` makes it each one's file or link);
  - **Paste Levels Here**, which is the symbol's.

  A change to those on any chart, tab or device shows at once on every other showing them (each saves only what it
  changed). Presets (Presets ▾) are the chart's own settings only: loading one leaves those as they are. From a
  version before the alert settings were each symbol's, the first start gives every instrument (and each symbol whose
  AMT alerts are kept off Instruments) the ones every chart had, once, so nothing set is lost. Left out because they
  only mean something inside NinjaTrader: alert sound and the indicator's own Discord webhook (this app has its own
  alert channels). With the session-change warning on (the default), the chart says so when a session field differs
  from its default: all session fields are Central exchange time.
- **The alerts follow their Alert switches only.** The alert run works out every group whose Alert switch is on
  (Alert VWAP Cross computes the RTH VWAP, Alert IB High Cross the IB, Alert nPOC Touch every kind of nPOC...), whatever
  a chart shows: a group's Enable and Show switches (Enable IB, Enable RTH VWAP, Show Late Spike, Enable Prev Day
  Levels, Show pdPOC, Show Weekly Open, Show pmHigh/pmLow, Enable Volume Profile...) are each chart's own and only show
  or hide the group or line on that chart. To stop a group's alerts, untick its Alert switch (on a chart of that
  symbol). An Alert switch a chart's tab had turned off in its own settings before they were shared is turned off on
  every chart of that tab's symbol once (a linked tab's: its symbol's), the first time that chart opens (it only ever
  turns alerts off), and a message says so.
- **Each instrument's own hours.** The session fields are written for ES/NQ's regular hours (08:30-15:00 CT), as
  NinjaTrader's defaults; on another instrument they move with its own (config/instruments.json `rth`): a time nearer
  the open moves with the open, one nearer the close with the close, the overnight stays. CL (08:00-13:30): IB
  08:00-09:00, overnight 17:00-08:00, its settle the 13:30 close. GC (07:20-12:30): IB 07:20-08:20. ES and NQ as
  written. TPO Profile, Gap Analysis and Session VP have the same setting of their own (below), as in NinjaTrader since
  their v1.1.0. A short
  window either side of 11:45 whose two ends would land on the same minute or past each other moves as a whole, as
  its middle does, and keeps its length: 11:00-12:00 is 10:30-11:30 on CL and 09:50-10:50 on GC (it was all day on
  CL and through the night on GC). Gap Analysis refuses such times instead (below). The TPO periods behind single
  prints and Poor High/Low move as the Toolkit's TPO Session does, so they fall in it as they do on ES. On GC the
  default TPO Session runs 07:20-12:30 and its periods 07:20-07:50, 07:50-08:20 and so on (its first one was
  07:20-07:30). A TPO Session of 1200-1500 runs 09:30-12:30 on GC. Its periods are 09:30-10:00, 10:00-10:30 and so
  on, as before. In the Toolkit this is *1. Global Settings → Use Instrument Hours*, on by default, as in the NinjaTrader
  Toolkit since v1.2.4, which moves its fields the same way at the hours config/futures.json gives each root (before,
  it ran ES's hours on every market). Off, the Toolkit runs every field as written, on ES's 08:30-15:00 and on
  bars that fit them, on every instrument, as NinjaTrader v1.2.3 did.
- **Holiday halts** (MLK Day, Thanksgiving, ...: no settlement that day): the short session counts toward the next
  trade date, as CME's daily bars: Tuesday's prior day and settle after MLK Day are Friday's, and Monday's trading
  is Tuesday's overnight.
- **Yearly open (yrOpen)**: a Tatanka Charts addition, not in the NinjaTrader Toolkit v1.2.4 (everything else here
  mirrors it). It is the open of the year's first trade date, which is that session's Globex open the evening before:
  for 2026, the session that opened Thursday Jan 1 at 17:00 CT for Friday Jan 2 (New Year's Day is closed). It rolls at
  the first bar of the new year's first trade date, with holidays read as for the weekly open. Its settings sit beside
  the weekly open's in *8. Daily & Weekly Open*: Show Yearly Open (on), Yearly Open Color (cyan), Width, Style, Label
  Size, Label Offset and Alert Yearly Open Cross (off by default, so no alert set starts sending new messages).
  The 90 days the Toolkit loads seldom reach January, so the open is looked up once per symbol and year and kept: the
  year's first stored 1-minute bar when the store has that session's open (its first 15 minutes), else the open of the
  daily bar a 1D chart shows for that day before its stored minutes (Yahoo's front month). The Toolkit never waits for
  that daily bar: it loads and draws every other line at once, its status says "Yearly open: looking it up", and the line
  appears when the daily bar comes (waited for 10 s at most; if it doesn't come, the status says so and it is asked again
  10 minutes later). With the NinjaTrader add-on connected it is also asked for the older minutes, as a 1D chart
  scrolled back asks, and once they are stored the Toolkit loads again with them. Both are the prices traded then, not
  adjusted for rolls: late in the year the line sits where the year's first contract opened, as a 1D chart shows that
  day, and as the weekly open and the prior day, week and month lines sit at the prices stored (NinjaTrader's *Merge
  non back adjusted*). With neither, no line is drawn and the status says why.
- **Profile rows on a market's own tick**: a Tatanka Charts addition, not in the NinjaTrader Toolkit v1.2.4. There, *Row
  Size* (*11. Volume Profile*) is 0.25 or more on every market. That is ES's tick, so CL's rows were 25 ticks tall (a $5
  week: 20 rows) and a whole day of NG or HG was one or two. Here the default, 0.25, stands for the market's own tick
  where that is finer: CL and MCL 0.01, NG 0.001, HG 0.0005, SI 0.005, RTY 0.1, the Treasuries and currencies theirs. ES,
  NQ, YM and GC (0.5) are as before. Another size can be typed, down to one tick (0.05 on CL: 5 ticks a row; 0.1 on GC);
  it is rounded up to whole ticks. Profile Row Scale's 2x to 100x make rows that many ticks. The naked POCs, the
  Developing POC, VAH and VAL, and pmPOC, pmVAH and pmVAL sit on these rows, so on those markets they can differ from
  the NinjaTrader Toolkit's, which sit on its 0.25 rows (CL's POC of the week of Dec 20, 2026: 81.33 on 0.01 rows, 81.25
  on 0.25 ones). pdPOC, pdVAH and pdVAL of the sessions taken from trades were on one-tick rows already.
- **Fill From Daily Bars When Minutes Are Short**: a Tatanka Charts addition, not in the NinjaTrader Toolkit v1.2.4,
  in *1. Global Settings*, on by default (off: only the stored minutes, as NinjaTrader v1.2.4). When the stored
  1-minute bars don't cover the whole prior week (the store starts inside it or after it), pwHigh and pwLow come from
  the daily bars; the same for the prior month's pmHigh and pmLow; and with fewer days of minutes than the Daily ATR
  Period before today, ATR(14), the ATR zones and the day type get a Daily ATR seeded with the daily bars before the
  first stored day. The daily bars are the ones a 1D chart of that symbol shows: the stored days, built from the
  stored minutes, and before them Yahoo's front month (none on the simulator). A week or month is the Toolkit's own:
  trade dates from the 17:00 CT open, the week opening Sunday at 17:00 CT, a holiday halt counting toward the next
  trade date.
  - **Minutes win.** A week or month the stored minutes cover whole is theirs, exactly as before, and a whole day of
    stored minutes is never replaced by a daily bar (the ATR's seed is only the days before the first stored one). A
    first stored day the minutes hold only part of (the store starting after its 17:00 CT open, or at a holiday
    halt's reopen) takes the 1D chart's bar for it: its minutes merged with Yahoo's whole day.
  - **Nothing from the day it stands on.** No day from the trade date the Toolkit is on (today, or a replay clock's)
    is used, nor Yahoo's bar of it: it isn't done. A line that can't be had yet for that reason (Yahoo's bars can be
    checked only against a whole stored day before it, as below) is asked for again at each new trade date: a store
    starting partway through a Friday draws the prior week from Tuesday's session on (opening Monday at 17:00 CT, with
    Monday whole by then), and
    one starting partway through a month's last trade date draws the prior month from the trade date after the next.
  - **Minutes only:** pmPOC, pmVAH, pmVAL and the prior month's profile (they need the volume at each price), and
    every other line (the prior day's, the weekly open, the profiles).
  - **Contract rolls.** Prices are not adjusted for rolls, as everywhere in the Toolkit, but one line's high and low
    never come from two contracts. The app records only its own last roll and the contract it is on now, and Yahoo
    doesn't say when its front month changes (on Sunday Dec 13 2026 its ES=F still named itself the December
    contract, three sessions after the chart rolled to March). So a line from daily bars is drawn only when no contract
    change can fall inside its week or month: no roll the chart recorded; nothing inside the exchange's roll window for
    that future, which holds both the chart's roll (by volume, or NinjaTrader's dates) and Yahoo's (at the latest the
    session after the old contract's last trading day): ES, NQ and the other equity index futures from 12 days before
    the third Friday of March, June, September and December to 4 days after it, the Nikkei (NKD) from 14 days before
    the second Friday (its last trading day the business day before it) to 4 after, currencies from 14 days before the
    third Wednesday to 3 after, metals and the 10-year, Ultra 10-year, bond and Ultra bond futures from the 10th of the
    month before a contract month to the 3rd of the month after (the 2- and 5-year notes, whose last trading day is the
    month's last business day, to the 7th), crude oil from the 3rd to the 27th of every month, natural gas, gasoline,
    heating oil and crypto from the 12th of every month to the 6th of the next; and where a line takes Yahoo's days and
    stored days together,
    Yahoo's high and low agree with the stored minutes' (within 4 ticks) on the first whole stored day before the day
    it stands on, so both are one contract, and no contract change can fall from the line's week or month to that
    day either. A future with no roll calendar here (SR3, or one added by hand) gets no line from daily
    bars. Otherwise the line is left off and the status says why, for example "Prior week high/low: ES can change
    contract from Dec 6 to Dec 22 (its December 2026 contract), inside that week." The Daily ATR's seed takes the
    days before the stored minutes as they are, as the minutes' own days are taken: a roll's step can be in one day's
    true range there, as it is in the minutes' days across a roll.
  - **Which futures fill.** With those windows (2026 to 2028), a prior week from daily bars can come in about 3 weeks
    of 4 for the equity index futures and currencies (2 of 3 for the Nikkei), 1 in 3 for the Treasuries, platinum and
    palladium, 1 in 5 for silver and copper, and almost never for gold (1 week in 20), crude oil, natural gas, gasoline,
    heating oil and crypto (about 1 in 13). A prior month from daily bars comes only for the equity index futures,
    the Nikkei and currencies (2 months of 3; the Nikkei 1 of 3): for Treasuries, metals, energy and crypto every month
    touches a roll window, so their pmHigh and pmLow never come from daily bars.
  - **The status** says where a line or the ATR came from ("Prior week high/low from daily bars: stored minutes start
    Dec 8 17:00 CT.", "Daily ATR from daily bars: ...") and why one is missing ("Prior month high/low: looking up the
    daily bars.", "... no daily bar for Nov 9 (Yahoo's daily bars couldn't be read).", "Prior week high/low: Yahoo's
    daily bars can't be checked yet: no whole day of stored minutes before Nov 16 (asked again at each new trade
    date).").
  - **Loading.** No Toolkit waits for Yahoo: it loads with the daily bars kept for its symbol, or without them, and
    when it wants them they are looked up once per symbol in the background (one read of Yahoo's daily bars serves
    them and the yearly open). When they come, each Toolkit of the symbol they give a line or the ATR to loads again
    with them, as after a prior-day job. Yahoo not answering (an error, or nothing in 10 s): asked again 10 minutes
    later, the days it gave before used meanwhile with the store as it is now (a day the minutes hold since a gap fill
    is theirs). Found ones are looked up again after a gap fill or a contract roll, at the first step on a new trade
    date (Yahoo's bar of the day just done is new), and every 6 hours while a Toolkit still wants them.
  - **Alerts.** A line from daily bars alerts as the minutes' line does (pwHigh and pwLow crosses are on by default),
    only on a live cross after it is drawn: never from history, and never when it appears (loading again with the
    daily bars, or its coming at a new trade date, sends nothing for it).
  - **Replay.** A replaying chart's Toolkit fills the same way, from the days before its replay clock's trade date
    only: Yahoo's days before the stored minutes and its own whole stored days before the clock, never Yahoo's bar of a
    day from the clock's on. It draws what a Toolkit loaded live at that clock drew.
- **Every chart of a symbol draws the same lines at the same prices**, whatever its timeframe (minute, tick, volume,
  range, 1D) and however little history it has loaded: the Toolkit runs on the server from the stored minutes (the 90
  or 400 days above), not from the chart's bars. Where the stored history doesn't reach a period, the prior week's and
  month's high and low and the Daily ATR come from the daily bars (Fill From Daily Bars, above), the same on every
  chart; a line still missing says why in the status, as the yearly open does.
- **IB Stop Time and Delete OVN Lines At** are NinjaTrader's defaults: 0830-1515 and 1500-1505. The OVN High/Low lines
  show from the RTH open to the RTH close, and their alerts end with them (NinjaTrader since v1.2.2). With Use
  Instrument Hours on both move with the market: the OVN lines go at 12:30 on GC and 13:30 on CL. Before, this app
  kept them to the 17:00 open (1700-1705) and stopped the IB at 15:00, so OVN alerts came from 15:00 to 17:00 that
  NinjaTrader doesn't send. Set Delete OVN Lines At to 1700-1705 to keep the lines to the 17:00 open. A chart that has
  its own 1700-1705 or 0830-1500 keeps it, and so do AMT alerts switched on from it before the update.
- Profile: Day, Week, Month or Year is also a quick switch in the menu.
- Alerts: "Alerts to Discord/phone" turns on the Toolkit's own level alerts for that symbol (on the chart's timeframe
  and own settings, with the symbol's alert settings; its storm cap applies). How levels alert is its Level Alert Mode setting (Cross by
  default). Off by default.
  Turned back on, they start afresh: nothing that happened while they were off is sent.
- API: `GET /api/amt` gives the settings schema, the defaults and the current changes: every chart's (`overrides`)
  and each symbol's alert settings (`symbols`, by symbol; their names in `per_symbol`). `PUT /api/amt/settings`
  takes the changes as a JSON object (same names as the NinjaTrader properties, e.g. `ib_session`), all of them;
  `PATCH /api/amt/settings` takes only those that change (one at its default goes back to it). With `?symbol=NQ` the
  alert settings in either are NQ's; with no symbol, every symbol's. Every open page hears each change
  (`amt_settings`, with every chart's and each symbol's).
  `server/tools/gen_amt_schema.py` regenerates the schema from a new version of the C# source.

Parity check against the original C# (needs mono), from `server/`:
`tests/amt_csharp/build.sh <tatanka-indicators checkout> <workdir>`, then
`python tests/amt_parity.py <workdir> [days] [minutes] [seed] [root] [settings file]`. It replays the same synthetic
bars through both engines and compares every value. Each completed bar runs on the engine itself, carrying the IB,
settle, prior day, 80% Rule and profiles from the bars before; only the forming bar's preview runs on a copy. The
runner's own frames must equal the replayed ones, so its choice of the sessions taken from trades is checked too.
Both run the settings (the file: one `name=value` a line, as typed, `inst_hours=False` for Use Instrument Hours off)
at the root's own hours: this port at config/futures.json's, the C# at its own table (InstrumentHours). With
`TATANKA_INDICATORS=<tatanka-indicators checkout>`, `tests/test_amt_inst_hours.py` also checks that table against
config/futures.json, root for root (skipped without it).

## Tatanka TPO Profile

Studies ▾ → **TPO Profile**. A port of the NinjaTrader TPO Profile v1.1.0 from
tatankatrading/tatanka-indicators (MPL 2.0). Letters for each 30-minute block of the session, coloured from
the open (blue) to the close (pink), drawn one bar apart from the session's first bar as on NinjaTrader (the width
settings below widen or narrow that); the last 3 days get letters, the 15 before them a grey outline. POC in yellow,
value area optional. The developing POC, and a POC extended to the latest bar, also show their price on the price axis,
as do the value area's VAH and VAL (below). Under each profile with letters, its stats (volume, delta, trades, range),
and on every profile an orange dashed 50% line, HB 50% (below).

- Minute and hour charts only (it is built from the chart's bars). The server rebuilds those bars from
  stored 1-minute bars, so it draws all 18 days even when the chart holds fewer. A bar that a holiday's halt or early
  close cuts short ends there, as on NinjaTrader: CL's 13:00 1h bar on Thanksgiving ends at the 13:30 halt, so it is
  in that day's 0800-1330 profile.
- Session Time is in CT, NinjaTrader's 0830-1500 (Settings…). With **Session → Use Instrument Hours** on (the
  default, as NinjaTrader v1.1.0) it runs at each instrument's own hours, moved as a whole as the AMT Toolkit's fields
  are (above): 0800-1330 on CL, 0720-1230 on GC, 0725-1225 on SI. Off, it runs as typed on every instrument, as
  NinjaTrader v1.0.0 (and v1.1.0 with it off). The Studies panel shows the session it runs. A Session Time the profile
  can't read (0860-1500) filters nothing on every instrument, as on NinjaTrader. Untick "Filter by Time" for one
  profile per 17:00-16:00 Globex day.
- Row height comes from the daily ATR(10) / 80 rows, as on NinjaTrader; the daily bars are built from your
  stored 1-minute bars, so it needs 11+ days of history (8-tick rows until then).
- On an RTH chart it runs on that chart's bars, as on a NinjaTrader chart with an RTH trading-hours template: the
  regular hours only, counted from the RTH open (a 60-minute chart's first letter is the 08:30-09:30 bar, with no
  pre-market in it), one session per regular session (with "Filter by Time" off too), and the ATR from daily bars
  of the regular hours.
- Like the original it only uses closed bars; "Developing" adds today's profile, updated as each bar closes (its stats
  and 50% line move as it trades: below).
- **History → Shift At Roll** (on by default; this app's own, the NinjaTrader TPO Profile has none): after a contract
  roll, the days charted on the old contract move up by the roll's spread, so the days before the roll line up with the
  new contract's prices (CHARTS.md, Contract rolls and drawn lines). It starts once the spread is known: from TWS's
  closes when TWS is connected, else kept from the chart's Roll shift dialog. The old contract's days are those since
  the roll before it (an equity index future's: about a quarter). The row height's daily ATR is the stored bars' either
  way. Off: each day at the prices it traded. The prior POC alert keeps the chart's setting.
- **Visuals → Width Mode, Letter Width (Bars), Profile Width (% of Session)**: how wide each letter column is drawn.
  These are this app's own settings: the NinjaTrader TPO Profile has none (it draws each letter one bar wide).
  - **Width Mode** picks which of the two below is used. **Bars** (the default) uses Letter Width (Bars),
    **Percent** uses Profile Width (% of Session).
  - **Letter Width (Bars)**, 0.1 to 50: each letter column is this many chart bars wide. 1 (the default) is one bar,
    as NinjaTrader; 0.5 is half a bar, 3 is three bars.
  - **Profile Width (% of Session)**, 10 to 300: each letter is this percent of its own block's time (Block Size) wide,
    so at 100 a row holding every letter of the session spans the whole session, and a profile looks the same width
    on every timeframe. With 30-minute blocks, 100 is 1 bar a letter on a 30-minute chart (as NinjaTrader), 6 bars on
    a 5-minute chart, half a bar on a 60-minute chart; 50 is half of each.
  - The older days' outlines, the POC line and the value area lines widen and narrow with the letters. With Extend POC
    the POC still runs to the next session (with Extend VAH/VAL the VAH and VAL too), and never ends short of the
    letters. X Offset (Bars) stays in whole chart bars.
  - Columns are placed by time, as NinjaTrader places its letters. Above 100% a long session's letters can run past
    its close, and a column that falls where the chart has no bars (16:00-17:00 CT, a weekend or holiday halt, the
    night on an RTH chart) draws narrower there, or not at all.
  - Drawing only: the rows, letters, POC and value area are the same at every width, and a change redraws the chart
    without asking the server again (the server takes no such setting). A value out of range draws as the default.
- **Visuals → POC label on price axis** (on by default; this app's own, the NinjaTrader TPO Profile has none): the
  POC's price in a tag on the price axis, to the instrument's tick, in the POC Color (the line's own color, drawn
  opaque as the line is) with black or white text on it, whichever reads better, as the volume profiles' tags.
  - **Which POCs**: each POC line that runs on to the latest bar gets its own tag. That is the developing profile's
    (Show Developing (Current Day) on), which moves with the POC as each bar closes, and with Extend POC on the last
    completed session's, carried on through the session after it. A POC line that ends with its own session (or,
    extended, with the next one) gets none. So with Show Developing and Extend POC both off (the defaults) there is no
    tag: turn either on for one.
  - The tags stack with the other price axis tags (drawn lines, alerts, the AMT Toolkit's, the volume profiles' and the
    live price's label) instead of covering them: tags at nearby prices are spread a tag apart around their prices.
  - Hiding the TPO Profile (its eye in Studies ▾) or turning it off hides its tags with its lines. Untick the setting
    for the lines without the tags.
  - Drawing only: a change redraws the chart without asking the server again. Settings saved before it existed (the
    chart's own, or for every chart) have it on.
- **Visuals → Extend VAH/VAL Through Next RTH Session** (off by default, as Extend POC; this app's own, the NinjaTrader
  TPO Profile has Extend POC only): each completed session's VAH and VAL lines carried on through the next session, as
  Extend POC carries its POC: from the same start to the same end (with Extend POC on, they stop where its POC stops),
  dashed, 1 wide and in the Value Area Color, as in their own session. The last completed session's run on through the
  developing one to the latest bar. It works with Extend POC on or off, and needs Show Value Area (VAH/VAL) on: without
  the value area there are no lines to extend.
  - Drawing only: a change redraws the chart without asking the server again (each answer says where an extension
    through the next session ends, Extend POC on or off). Settings saved before it existed have it off.
- **Visuals → VAH/VAL labels on price axis** (on by default, right after POC label on price axis; this app's own): the
  VAH's and VAL's prices in tags on the price axis, as the POC's (above): to the tick, in the Value Area Color (opaque,
  as the lines are drawn) with black or white text on it.
  - **Which**: each VAH and VAL line that runs on to the latest bar gets its own tag. That is the developing profile's
    (Show Developing (Current Day) on), which move as each bar closes, and with Extend VAH/VAL on the last completed
    session's, carried on through the session after it. A VAH or VAL line that ends with its own session (or, extended,
    with the next one) gets none, and with Show Value Area (VAH/VAL) off (the default) there are no lines and no tags.
  - They stack with the POC's tags and the other price axis tags, and go around the live price's label: a VAH a tick
    from a POC or an alert is spread a tag apart from it, in price order.
  - Hiding the TPO Profile or turning it off hides them with its lines. Untick the setting for the lines without the
    tags; the POC's tags have their own setting.
  - Drawing only: a change redraws the chart without asking the server again. Settings saved before it existed have it
    on.
- **Stats → Show Stats** (on by default; this app's own, the NinjaTrader TPO Profile has none): under each profile drawn
  with letters (Days with Letter Detail, and the developing one with Show Developing), at its bottom left, a line each:
  - `Σ Vol: 438K`: the session's total volume;
  - `Δ Vol: -3.7K`: buy volume minus sell volume (bought at the ask minus sold at the bid);
  - `Σ NT: 410K`: the number of trades;
  - `Δ NT: -5.6K`: buy-aggressor trades minus sell-aggressor trades;
  - `Δ HL: 592.25 (2369)`: the session's high minus its low, in points, with the ticks in brackets.

  Numbers in thousands (K) and millions (M), three figures. The Δ Vol and Δ NT lines are in the chart's up and down
  colors (Chart settings) by their sign, the others in the Text Color, in the letters' font, on the chart's background
  a little see-through so they read over the candles. The older days' outlines have none. Each line has its own box
  below Show Stats (Σ Vol, Δ Vol, Σ NT, Δ NT, Δ HL), all on by default.
  - **Where they come from**: the profile's own bars (with Filter by Time, the session's; a bar that starts before the
    Session Time and closes in it counts whole, as its letters do). Σ Vol, Δ Vol and Σ NT from the stored 1-minute bars
    (their volume, buy and sell volume and trade count), Δ NT from the stored trades (each trade's aggressor side, as
    the footprint and the tape have it: the live feed's, or a Databento import's), Δ HL from the bars' high and low.
  - **n/a and ≈**: some minutes have no such data. Minutes filled from NinjaTrader's history after an outage have no
    trade sides (their volume and trade count are there); 1-minute bars imported (the NinjaTrader export, a backfill)
    or filled from NinjaTrader's 1-minute history have neither sides nor trade counts; Interactive Brokers' history (a
    stock's volume profiles) has no sides. Where every minute with volume has a line's data, the line is exact. Where
    some don't but those that do hold 95% of the session's volume or more, the line is marked ≈ and is the rest
    scaled up to the whole volume (a short outage: `Δ Vol: ≈-3.7K`). Under that, or with none, it reads n/a: a delta
    from part of a session is no delta of the session. Σ Vol and Δ HL are always there.
  - **The developing profile's** are through now: its forming bar too while it is in the session, its high and low
    with the chart's own bars as they trade, the others asked again every 3 seconds between bar closes.
  - Drawing only: every answer has the stats, so a change redraws the chart without asking the server again. Settings
    saved before they existed have them on.
- **Halfback (50% Line) → Show 50% Line** (on by default; this app's own): a line at the session's 50% retrace (its
  halfback), halfway between its high and its low (the profile's own bars, as the stats), labelled HB 50% at its right
  end. On every profile, the older days' outlines too, as far as the profile's POC line runs. The developing profile's
  moves with its high and low as it trades, before the bar closes.
  - **50% Line Color** (orange), **50% Line Width** (1 to 4, 1) and **50% Line Style** (Solid, Dashed or Dotted;
    Dashed).
  - **Extend 50% Line Through Next RTH Session** (off by default): each completed session's 50% line carried on through
    the next session, as Extend POC carries its POC (to the same end); the last completed session's runs on to the
    latest bar. With it on, each 50% line drawn on to the latest bar (that one, and the developing profile's) shows its
    price in a tag on the price axis, in the 50% Line Color, stacked with the other tags. Off: no tags.
  - Drawing only, as the stats: a change redraws without asking the server again. Settings saved before they existed
    have the line on, orange, 1 wide, dashed, not extended.
  - API: `/api/tpo`'s answer gives each profile `win` (its bars: the first one's open to the last one's close; the
    developing one's to its forming bar's close), `hl` ([high, low]) and, with letters, `stats` (`v`, `dv`, `n`, `dn`:
    null for n/a; `approx`: the ones marked ≈). `GET /api/tpo/live?symbol=ES&start=..&end=..` (the developing
    profile's `win`; `until` in bar replay) gives `hl` and `stats` now; a window that is empty, backwards or over 26
    hours is refused (400).
- One deliberate difference: with "Session only" off, the NinjaTrader version re-prices a finished day's rows
  when the daily ATR changes the row height at the 17:00 open, so that day draws at the wrong prices. The
  port keeps the height the rows were built with. On an RTH chart the same happens with it on (a day is saved
  at the next RTH open, after the daily bar).
- **Alert prior POC cross** (the box in the Studies panel's TPO Profile row): this app's own addition, as the width
  settings are. The NinjaTrader TPO Profile v1.1.0 has no alerts. Off by default.
  - **What fires**: a live trade crossing the POC of the prior session's profile (the last one completed), as the TPO
    Profile on the chart you turned it on from computes it: that chart's timeframe, all hours or RTH, and its Session
    Time, Use Instrument Hours, Filter by Time, Block Size and row height settings. Only a real cross counts: a trade
    strictly above the POC when price was last strictly below it is a cross up, and the other way a cross down. A trade
    at the POC keeps the side price came from, so touching the POC and going back the way it came sends nothing, and
    touching it and going on through sends. (The AMT Toolkit's line alerts, with Level Alert Mode on Cross, send that
    touch and back as a cross; they stay as they are.) Each direction sends once per bar of that chart's timeframe.
  - **When the target switches**: when a session completes, as its POC can't change after that. With Filter by Time on,
    at the end of Session Time: 15:00 CT for ES and NQ (0830-1500), 13:30 CT on CL and 12:30 CT on GC with Use
    Instrument Hours on. So yesterday's POC is the one watched until today's session completes at 15:00 CT, through the
    overnight and the morning. With Filter by Time off, a session is the 17:00-16:00 CT Globex day, and the switch is at
    16:00 CT (at a holiday's halt or early close when the day ends there: on ES 12:00 CT on Thanksgiving, 12:15 CT the
    day after). On an RTH chart, at the RTH close. The chart draws a completed session from its next bar, as NinjaTrader
    does (an RTH chart from the next morning), with the same POC the alert watches from the session's end. A few seconds
    after each session ends the server works the new POC out from the stored 1-minute bars with the TPO Profile's own
    code, the same rows and row height the chart gets; it does not work it out again until the next session ends, the
    alert's settings change or a gap fill changes the history. A trade of the session that reaches the server later than
    that (a late print) is not in the POC the alert watches; the chart has it the next time it asks.
  - **Turning it on**: on a minute or hour chart of the symbol (up to 24 hours), Studies ▾ → TPO Profile (open its row
    with the name) → tick **Alert prior POC cross**. It is the symbol's: every chart of it shows the tick, and it runs
    on the server with no chart open, on the timeframe, hours and TPO settings of the chart you ticked it on. It stays
    on through restarts until you untick it. The panel says the POC it watches, the session it is from and when it next
    switches, or why it has none yet (no completed session in the stored 1-minute bars, say). On a chart whose bars or
    TPO settings differ from the ones it runs on, the panel says so: untick and tick it again on the chart you want it
    to follow. A daily, weekly, tick, range, volume or seconds chart, or one over 24 hours, can untick it but not tick
    it, and its panel says which bars the alert runs on.
  - **Where it goes**: where the AMT Toolkit's alerts go: the app's alert list and your channels under Connections >
    Alerts and Discord (app notifications, your private Discord alert webhook, ntfy). Nowhere else. It reads like the
    AMT Toolkit's line alerts, with the trade's time in CT: `[ES] TPO prior POC Cross Up @ 6912.25 | close 6912.50 |
    10:14:03 CT`.
  - **Never from history**: nothing is sent when you tick it, after a restart, a gap fill, a page reload or new
    settings, or when the target switches to a new session's POC with price already past it. The first trade seen at a
    POC only marks which side price is on; only a live trade crossing it after that sends. From a gap fill until the POC
    is worked out again from the filled history, nothing is watched. While the stretch before the live trades is still
    being filled (see [Alerts](ALERTS.md#alerts)) and for 15 minutes from a contract roll's first trade, nothing is
    sent, as with the AMT Toolkit. Turned on from an RTH chart it watches the regular hours only, each day starting
    afresh at the open.
  - **A contract roll** pauses it: the prior session's POC is the old contract's price, off from the new contract's by
    the spread between them (the stored bars are not adjusted for rolls). It watches nothing until a session that began
    after the roll completes, then that session's POC; the panel says it is paused and when the next session's POC
    comes. A restart in between stays paused.
  - API: `GET /api/tpo/alerts` gives each symbol's, with the POC it watches (`paused` after a roll); `PUT
    /api/tpo/alerts/ES` with `{"on": true, "minutes": 30, "rth": false, "set": {"SessionTime": "0830-1500", ...}}` turns
    it on, `{"on": false}` off. `on` and `rth` must be true or false and `minutes` a whole number (422 if not); minutes
    outside 1 to 1440, a name in `set` that is no TPO setting, a bad value, or a Session Time whose start is its end is
    refused (400). Every open page hears each change.

Parity check against the original C# (needs mono), from `server/`:
`tests/tpo_csharp/build.sh <tatanka-indicators checkout> <workdir>` (v1.0.0 or v1.1.0), then
`python tests/tpo_parity.py <workdir> [days] [minutes] [seed] [ES|NQ|CL|GC|SI] ['{"UseInstrumentHours": false}'] [rth]
[zone=America/New_York] [holidays]` (`rth`: an RTH chart's bars; the deliberate difference above is undone for the
comparison; `holidays`: days up to Dec 1 2026 with config/holidays.json's halts and early closes, Thanksgiving's
short bars in them).
The record carries the typed Session Time, the root and the setting: the C# v1.1.0 moves it itself (its own hours
table), this port at config/futures.json's hours, and both print the session they run. A v1.0.0 build matches with
the setting off only. `zone`: the C# runs as NinjaTrader set to that time zone (its Session Time is in chart time, so
0830-1500 is typed as 0930-1600 in New York), moving it in CT each day; its profiles must be this port's in CT. A zone
whose offset from CT changes over the days generated is refused.

## Tatanka volume profiles: Auto Anchored, Periodic, Session

Studies ▾ → **Auto Anchored Volume Profile** (AAVP 1.1.0), **Periodic Volume Profile** (PVP 1.0.1) and **Session
Volume Profile** (SVP 1.1.0): ports of the three Tatanka NinjaTrader indicators, with their settings (Settings…, the
same on every device), defaults, colors, labels, price markers and on-chart messages. Up to 4 of each on a chart,
each with its own settings (a Weekly and a Monthly PVP, a Year and a Quarter AAVP: its row's **+ Add another**,
CHARTS.md Studies).

- AAVP and PVP are built from 1-minute bars, each bar's volume spread evenly over its ticks (up volume when it
  closed at or above its open), exactly as the indicators do it. AAVP is one profile from the anchor (default the
  Year) to now; PVP one per day, week (default), month or year, the last 20 kept. They read the stored 1-minute bars
  as far back as the anchor or the oldest period needs; when the stored bars start later, the notice at the bottom
  says so (backfill to fill it in). An AAVP whose anchor is older than the chart's first bar (a Year on 30 minutes)
  holds the whole stretch but is drawn from where that first bar opens, where NinjaTrader's (which loads only the
  chart's days) starts.
- SVP is built from every stored trade in each custom session (default 08:30-15:00 CT; the last 20), split into up
  and down volume by the tick rule. Trades are stored here only while the NinjaTrader add-on is connected (or from a
  Databento import); history filled in from NinjaTrader is 1-minute bars. A minute with no stored trades takes its
  1-minute bar instead (its volume spread over its range, up or down by its close), and a note at the bottom says
  how many sessions have such minutes. For a profile that matches NinjaTrader exactly, keep the add-on connected
  through the session.
- SVP's **01. Session → Use Instrument Hours** (on by default, as NinjaTrader v1.1.0) runs the window at each
  instrument's own hours, moved as a whole as the AMT Toolkit's fields are (above), in every Session time zone. In CT
  (ExchangeTemplate and Central) 08:30-15:00 runs 07:20-12:30 on GC and 08:00-13:30 on CL. An Eastern, UTC or Chart
  window is typed in that zone: each date's is put in CT at that date's offset, moved there and put back, as
  NinjaTrader's. Eastern's 09:30-16:00 (ES's hours there) runs 08:20-13:30 on GC all year. UTC follows
  Chicago's daylight saving date by date: 14:30-21:00 is 08:30-15:00 CST and runs 13:20-18:30 on GC; in CDT it is
  09:30-16:00 and runs 13:20-21:00. With it off every window runs as typed. Its label and the Studies panel show the
  window it runs (outside CT, the newest session's).
- SVP's **Session time zone → Chart** is the chart's own time zone (click the clock), as NinjaTrader's Chart is its
  General options' zone: 09:30-16:00 on a New York chart is 08:30-15:00 CT. Changing the clock's zone works the
  sessions out again. A chart in Chicago time runs it as Central. With the clock on **Local** (the default) it is each
  device's own zone, so a phone in another zone runs another window (the Studies panel names the zone); pick a city or
  Exchange on the clock to have one window on every device. Before, Chart was always CT.
- On an RTH chart (the ETH/RTH button) SVP takes only what traded in the instrument's regular hours, as NinjaTrader's
  tick series follows the chart's RTH Trading Hours template: a 17:00-16:00 window holds that day's RTH session.
- Every window with trades in it is a session, as on NinjaTrader: a holiday halt's own window is its partial session
  (MLK Day's 08:30-15:00 runs to the 12:00 halt), and the window that opens on a halt's evening is kept (17:00-16:00
  from MLK Day's 17:00: Tuesday's Globex day). Before, both were left out.
- **Shift At Roll** (each one's first group; on by default, this app's own): after a contract roll the minutes
  charted on the old contract move up by the roll's spread, once it is known (TWS's closes, or kept from the chart's
  Roll shift dialog), so the profiles from before the roll line up with the new contract's prices: SVP's sessions of the
  old contract, a PVP or AAVP period that began on it (last week's, last month's) and the roll's own week or month (its
  days before the roll). A period that began before the old contract was charted (a year's, a Year AAVP) holds older
  contracts' bars too and stays as it traded, so no profile gets a step inside it it didn't have. Off: every profile at
  the prices it traded.
- They run on the server, so every chart and device shows the same profiles (SVP's Chart zone aside, above); the chart
  asks again every 3 seconds and gets only what changed. Finished SVP sessions are kept in the database from two
  minutes after their end. Until then a trade stamped before the end but stored a moment later (a feed's delay, a
  clock behind this one) still counts, as on NinjaTrader. Those older than any Sessions to retain can reach (about
  160 days) go at the daily upkeep.
- PVP's "until touched" lines end at the first chart bar after their period whose high and low reach the level, as
  NinjaTrader checks it (v1.0.1: within a billionth of the level's price). It is the chart's own bars, so on Renko the
  bricks and on Heikin Ashi the Heikin Ashi highs and lows, as drawn. A period that ended before the chart's first
  loaded bar keeps its 1-minute bars' touch when that came before the first bar. Not copied: NinjaTrader's history
  pass skips chart bars that close inside the next period's first minute, except the last (seconds, tick and Renko
  bars at a fast open); live it checks them all.
- Times are placed as NinjaTrader's GetXByTime does: inside a bar between the previous bar's center and its own, in a
  gap (a session's open, a weekend) on the previous bar. So a period or anchor that opens with a session starts one
  bar left of its first bar, and a forming profile ends partway to the forming bar, by its last minute.
- Where a profile starts before the chart's first loaded bar, minute and hour charts place it where those bars would
  be, as if more were loaded (NinjaTrader loads both from the same days, so it never has to).
- POC, VAH and VAL are written to a tick (NinjaTrader's FormatPrice): an SVP with an even Ticks per row has its POC
  between two ticks.
- The **data window** (Chart settings) shows each profile's POC, VAH and VAL at the bar under the crosshair, as
  NinjaTrader's Data Box has the plots. SVP: the session's as of that bar's close, to the minute (the last session's
  between sessions, none before the oldest of Sessions to retain; NinjaTrader keeps the values it set on older bars).
  A finished session's are worked out in the background, newest first, the first time it is asked for with those
  settings (a busy session takes a second or two), and kept; until then its bars show none (the chart asks again every
  3 seconds, in a paused replay too). A late trade (stored after its minute was counted) is taken into the values of
  the forming session, or of one that ended under two minutes ago, from its minute on.
  AAVP and PVP: NinjaTrader leaves the bars of history empty and fills the bars that form while it runs. At load it
  fills the last bar, and on a minute or hour chart the bar before it too: its history ends with the forming minute,
  which comes before the forming bar, so it lands on the bar before. Not when that minute is the forming bar's last
  (so never on a 1-minute chart), nor once the last bar has closed. This does the same, from when the chart loaded
  (in replay, by the replay clock). Changing a setting empties them again, as NinjaTrader loads the indicator again.
  NinjaTrader has the new setting's levels at once; here they take a moment to come, and a bar that closes before
  they do stays empty, but for the bar before the forming one, as at load (never the old setting's). The legend row
  stays NinjaTrader's label, with the latest values.
- Their texts on the chart are NinjaTrader's, but name this app's settings: the 1-minute history stored here
  (Backfill) for AAVP and PVP, the trades stored here and ETH/RTH for SVP, instead of Days to load and Trading Hours.
- AAVP and PVP also draw on D, W and M charts (2D, 1W, 1M, 3M...; NinjaTrader's run AAVP on intraday and 1 Day charts,
  PVP on intraday ones): the profiles are the same, from the stored 1-minute bars, each drawn edge to edge across the
  bars its stretch falls in. A Quarter AAVP on a weekly chart starts at the week its first trading day is in, a
  Monthly PVP on a weekly chart runs from the week its month opens in to the week it ends in (so a month that starts
  mid-week shares that week with the one before), and on a monthly chart it is one bar wide. A PVP period over before
  the chart's first bar is left out; an AAVP anchor older than it is drawn from that bar. PVP's "until touched" ends
  are those bars' too (the first bar opening after the period). SVP needs an intraday chart (seconds to hours, tick,
  volume, range, Renko), as on NinjaTrader: a session's profile is narrower than one D, W or M bar. Otherwise they say
  so on the chart. The colors can be None (NinjaTrader's Transparent).
- **On a stock's chart from Interactive Brokers** (a stock or ETF charted from the IBKR quotes connection) all three
  work too, from its history at IBKR, fetched in the background once a profile is on it and stored here
  ([CONNECTIONS.md](CONNECTIONS.md), "Interactive Brokers: history for a stock's volume profiles"): 1-minute bars for
  the last year, 30-minute bars for the three years before, daily bars further back, as far as the profiles on it read
  (at most 20 years). Newest first, so the recent periods draw first; the profiles draw from what has come.
  - While it loads, the notice at the bottom says how far: "Loading 1-minute history from Interactive Brokers: 14 of
    52 weeks", or by tier, "Loading history from Interactive Brokers: daily bars: done; 30-minute bars: 3 of 36
    months; 1-minute bars: 14 of 52 weeks". With IBKR not connected, or refusing (no market data permission for the
    stock, its pacing), the notice says so in the same place, with when it is asked again (CT).
  - Each New York day counts from the finest bars that cover it whole: its minutes, else its 30-minute bars, else its
    daily bar; never two of them. A 30-minute or daily bar's volume is spread over its own range, as a minute's is, so
    an older profile is coarser. The notice says from when ("Periods before Dec 17, 2025 from 30-minute bars, before
    Nov 21, 2022 from daily bars: the volume at each price is spread over each bar's range, so older profiles are
    coarser."), and the pointer over a period says which bars it took ("PVP from 2019-01-01, this period: daily
    bars"). Daily bars are of the regular hours only. An AAVP with an older anchor (a Decade) takes the tiers alike.
  - A stock's day runs from midnight New York, as its D chart's: its pre-market, regular hours and post-market are one
    day. An RTH chart, and the stock's D, W and M charts (their bars are its regular hours), count 08:30-15:00 CT only.
  - IBKR's bars carry no up and down split, so each bar's volume counts up or down by its close, as a future's minutes
    with no stored trades do. SVP takes 1-minute bars only (a session from 30-minute or daily bars says nothing at a
    price), every minute from its bar, and its notice says so; sessions older than the minutes here are left out, and
    the notice says from when.
  - Other free-data charts (Yahoo, Alpaca, FRED and EIA, an index or a currency) have no bars here to build them from:
    the Studies menu says "Needs this app's own futures trades: there are no 1-minute bars of (symbol) here".
  - For developers: `server/chartsrv/ib_history.py` (the tiers, the requests, `tiered`: each day's bars from its finest
    tier, `status`), `feeds/ibkr.py` (`paced_bars`, `HistPace`), `vp_service.py` (`NyMinuteSource`: New York's days;
    `build_tiered`; each AAVP and PVP profile's `tiers` and the answer's `tier_from` and `ib`), the ext answer's
    `minutes: "ibkr"`, and in `web/app.js` `vpIbNote`, `vpTierNote`, `vpSvpNote`, `vpTierTip` and `vpHover` (the
    chart's tooltip over a profile drawn, studies.js `vpHit`). Tests: `tests/test_ib_history.py`, its TWS made up.

Parity check against the unchanged C# in `server/tests/vp_csharp` (copies of tatanka-indicators' files; needs mono),
from `server/`: `tests/vp_csharp/build.sh <workdir> [<tatanka-indicators checkout>]` (a checkout's files instead of the
copies), then `python tests/vp_parity.py <workdir>/harness.exe [seed]`. It compares every number of 116 cases (every
anchor and period, year ends, a bar too wide for 20,000 rows, PVP's touches on a 1-minute chart, overnight and odd
session times, SVP's window on ES, NQ, CL, GC and SI with Use Instrument Hours on and off, and SVP's window in other
time zones) as raw double bits. `tests/test_parity_vp.py` runs the same harness for PVP's touches on 5-minute, Heikin
Ashi and Renko bars against `pvpTouches` in web/studies.js. The zone
cases run the C# as NinjaTrader set to a time zone, with the window in that zone or another: Eastern and UTC with
NinjaTrader on Central, ExchangeTemplate on a Berlin template, Chart on London, Los Angeles and Tokyo, and Central with
NinjaTrader on New York. UTC, Berlin, London and Tokyo cross the weeks their offset from Chicago changes (London's
daylight saving ends a week before Chicago's and starts two or three weeks after, two in the 2027 data), and Eastern
and UTC cross both US changes. A window can cross midnight in one zone and not the other: Tokyo's 23:30-06:00 crosses
its own, London's 05:00-21:00 and Berlin's 06:00-22:00 cross Chicago's (23:00-15:00 CT). The C# and this port each move
every date's window and print each one they run. A C# from before NinjaTrader's zone fix runs those windows as typed,
so its zone cases with the setting on differ.

## Tatanka Gap Analysis

Studies ▾ → **Gap Analysis**. A port of the NinjaTrader Gap Analysis v1.1.0 from
tatankatrading/tatanka-indicators (MPL 2.0). A gap is the RTH open against the last RTH bar's close the day
before (the chart's close, not the exchange settlement). Unfilled gaps extend right and shrink as price
trades into them; the table shows the latest gap, its fill, bars elapsed and the consecutive-gap count.

- Minute, hour and second charts, as NinjaTrader's Minute and Second charts (any other chart says to use one). On a
  minute or hour chart the server runs the engine over the last 90 days of the chart's bars (rebuilt from stored
  1-minute bars, so old unfilled gaps show even when the chart holds fewer bars), up to the bar forming now; the
  chart then fills gaps from every live tick, as the indicator does on each price change. A bar that a holiday's halt
  or early close cuts short ends there, as on NinjaTrader: CL's 13:00 1h bar on Thanksgiving ends at the 13:30 halt,
  inside its 08:00-13:30 hours, so the next day's gap is measured from its close. The alerts' bars end there too.
  On an RTH chart those are its regular-hours bars from the RTH open, as on an RTH trading-hours template: the gap
  opens at the 08:30 bar's open, not at a pre-market price, and its bar counts are the chart's.
- On a second chart (1s to 59s) it runs over the chart's own bars, as NinjaTrader runs it over the bars loaded: built
  from the stored trades from the chart's first bar on, each stamped at its end as NinjaTrader stamps it. A gap shows
  once the chart holds the RTH close before it: scroll left to load older bars and older gaps come with them. In bar
  replay, where older bars do not load, it runs from the session before the replay clock's at the latest, so the
  replayed day's gap shows, as NinjaTrader's Playback has the days before it loaded. History
  (days) does not apply; at most the last million stored trades are read, and older bars show no gaps. With a bar
  size that fits the minute (1s, 5s, 15s, 30s, ...) the gaps are the 1-minute chart's (same open, RTH close and size);
  a size that does not (7s) can straddle the RTH open, its open then that bar's, and the RTH close, which is then the
  close of the bar before it (on an RTH chart the last bar ends at the close), as in NinjaTrader. "in N bars" counts
  the chart's bars.
- RTH start and end are NinjaTrader's HHmmss settings, Chicago time (83000 and 150000). With **01. Gap Settings → Use
  Instrument Hours** on (the default, as NinjaTrader v1.1.0) they run at each instrument's own hours, each moved on
  its own (CL 80000 and 133000, GC 72000 and 123000); off, as typed on every instrument, as NinjaTrader v1.0.0. With it
  on, times that an instrument's hours move to the same minute or past each other (110000-120000 is 10:30-10:30 on CL
  and 09:50-09:30 on GC, a session through the night) are refused on that instrument's chart and for its alerts,
  naming it, as NinjaTrader shows on its chart (fine on ES, they are ES's: CL's alerts keep theirs); a change for
  every symbol (the API with no symbol, below) is checked on every instrument's hours, and on
  those of one taken off Instruments whose gap alerts are kept on (its saved or catalog hours). Alerts stored with
  such times from before stay off, the Studies panel saying why. History (days scanned) is in the Studies menu.
- Alerts: "Alerts to Discord/phone" turns on new-gap and full-fill alerts for that symbol, with its current RTH times,
  Use Instrument Hours and minimum size. They run on the server on the bars of the chart that turned them on (its
  minute or hour timeframe), as NinjaTrader alerts from its chart's bars, so "filled in N bars" counts that chart's
  bars. Turned on from a second chart they run on 1-minute bars ("in N bars" counting minutes), and so do alerts
  turned on before the timeframe was kept. With a size that fits the minute (1s, 5s, 15s, 30s, ...) that is the
  chart's gap and fill; with one that does not (7s, 13s, ...) it is the 1-minute chart's open and RTH close, which
  differ from the chart's when its bar straddles the RTH open or close (NinjaTrader alerts from that chart's own bars,
  so its alert says what the chart draws). Turned on from an RTH chart they watch only the regular
  hours, so a gap fills when it does on that chart (the Studies panel then says "Alerts: ... (RTH)"); from an ETH
  chart, all hours. One setting per symbol: the timeframe and hours of the chart that last turned them on. Off by
  default; history never alerts, only live data (and none while the stretch up to the live trades is still being
  filled: see [Alerts](ALERTS.md#alerts)).
- A contract roll: the gap from the old contract's RTH close to the new one's open is drawn but not alerted, nor its
  fill. NinjaTrader's chart merges contracts back-adjusted by default (Merge Back Adjusted): the old contract's bars
  are shifted by the spread between the two at the roll, so the gap it finds and alerts there is the market's own.
  This app's bars are not adjusted (as NinjaTrader's Merge non back adjusted), so the drawn gap holds that spread, and
  the market's own gap can't be measured: the new contract's prices from before the roll are not stored. Rather than
  alert a gap that is mostly the spread, it sends neither. See [Connections](CONNECTIONS.md) for how futures roll.
- **The alert settings are each symbol's**, as the AMT Toolkit's. The alert switches (Alert on new gap, Alert on full
  gap fill; marked with the symbol in the dialog) are the same on every chart of the symbol: the dialog shows the
  server's for the chart's symbol, and unticking one on an NQ chart turns it off on every NQ chart, tab and device at
  once and leaves ES's as they are. Saving Gap Analysis' settings on a chart gives its RTH times, Use Instrument Hours
  and minimum size to that symbol's alerts only (a minimum is in the instrument's points, and the hours are each
  product's), which stay on or off at their own hours, whichever chart or device last switched them. Apply to all
  charts on an ES chart gives the alert switches to ES's charts only, and only ES's alerts take its RTH times, Use
  Instrument Hours and minimum size (every chart starts from them as usual). Each instrument has its own (micros too:
  MES's are not ES's); one added later starts with both on. A preset leaves the switches as they are, and one a
  chart's tab had turned off in its own settings before they were shared is turned off on every chart of that tab's
  symbol once (as above).
- From a version where the switches were the same on every chart and symbol, the first start gives every instrument
  (and each symbol whose gap alerts are kept off Instruments) the ones it had, once, so nothing set is lost; each
  symbol's alerts keep their own RTH and minimum size. From one older still, the server works the switches out first
  from each symbol's alerts as saved (off where a symbol whose alerts are on had it off; with no alerts saved, as the
  starting settings have it), and the next page to open says which it turned off.
- API: `GET /api/gaps/alerts` gives each instrument's gap alerts (`alerts`: on, rth, RTH times, minimum size and
  switches) and its alert switches (`switches`, by symbol); `?symbol=NQ` gives NQ's only. `PUT
  /api/gaps/alerts?symbol=NQ` takes a chart's Gap settings for NQ (`new`, `fill`, `RthStart` with `RthEnd`,
  `MinimumGapPoints`, `UseInstrumentHours`; what is left out stays as it is); with no symbol, every symbol's, as
  before. New times or `UseInstrumentHours` are checked with what each symbol's alerts keep: `UseInstrumentHours`
  alone is refused (400, nothing stored) where it would make their times no session. `PUT /api/gaps/alerts/NQ`
  switches NQ's alerts on or off (its body takes `UseInstrumentHours` too). Every open page hears each change
  (`gap_alerts`, with each symbol's).

Parity check against the original C# (needs mono), from `server/`:
`tests/gap_csharp/build.sh <tatanka-indicators checkout> <workdir>` (v1.0.0 or v1.1.0), then
`python tests/gap_parity.py <workdir> [days] [minutes] [seed] [ES|NQ|CL|GC|SI] ['{"UseInstrumentHours": false}']
[rth] [holidays]` (`rth`: an RTH chart's bars; `holidays`: days up to Dec 1 2026 with config/holidays.json's halts and
early closes, Thanksgiving's short bars in them). The record carries the typed times, the root and the setting: the
C# v1.1.0 moves them itself (its own hours table), this port at config/futures.json's hours, and both print the times they run or the
same refusal. A v1.0.0 build matches with the setting off only. `tests/test_gap_seconds.py` runs the same C# engine over
second bars built from synthetic trades by NinjaTrader's rule (7s, 10s, 15s and 30s, ETH and RTH, ES and GC) and checks
every gap against this port's.

## Tatanka HTF EMA

Studies ▾ → **HTF EMA**. A port of the NinjaTrader HTF EMA v1.0.1 from
tatankatrading/tatanka-indicators (MPL 2.0): a 21-period EMA of a higher timeframe (1 hour by default) on any
chart, including tick and range charts, updated on every price change. Up to 4 on a chart, each with its own timeframe, length and color
(its row's **+ Add another**, CHARTS.md Studies). Three modes, as in the original:

- **Smooth** (default): an EMA of this chart's own bars with the length scaled to the higher timeframe
  (21 x 60/5 = 252 on a 5-minute chart, 1260 on a 1-minute chart, 5040 on a 15-second chart; tick and range charts
  use 21).
- **Exact**: the EMA of the last closed higher-timeframe bar, a step line. It steps at the first chart bar after that
  bar closes, and an hour counts as closed with the first trade after it (or once the market is shut), as in
  NinjaTrader 1.0.1. A live chart and a reload draw the same line where the chart and the source are both Second or
  Minute bars and the source's bars end on chart bar closes; elsewhere a live bar can keep a value a reload draws
  differently, as on NinjaTrader (below).
- **Live**: one EMA step from the last closed higher-timeframe bar, with the current price as the forming bar's close.

The line is left out of the price auto-scale: after a big move it can sit hundreds of points from price, and fitting
it squashed the candles flat. Far from price, it goes off screen.

The server computes the higher-timeframe EMA and, for seconds, minute and hour charts, the chart EMA before the
chart's first bar, from enough stored history (8 EMA lengths) that the line starts settled; the
browser runs the indicator's OnBarUpdate on the chart's bars. Source timeframe, length,
mode and the plot's color, dash style and width are in Settings…; the legend shows its value. On tick, volume and range charts a bar's close time is taken as the next
bar's open, so an hour that ends in the gap between two bars can land one bar later than on NinjaTrader.

Source timeframe and length take what NinjaTrader's dialog takes for time bars:

- **Second**, **Minute**, **Day**, **Week**, **Month** and **Year**, any number of them (2 Day, 3 Week, 90 Second).
  A Minute or Second bar counts from the session open (the RTH open on an RTH chart) and ends at its close; one longer
  than the session is the session. Second bars are built from the stored trades, as the seconds charts are, one only
  where a trade printed; a Second source in whole minutes is that Minute source.
- Day bars are the 1D chart's (a holiday halt's short session in the next day's). Week, Month and Year bars group those
  days by their trade date; 2 Day, 2 Week and longer group them from fixed starts, as this app's 2D and week charts do.
  NinjaTrader groups from the first day it loads, so its multi-day and multi-week bars can start on another day.
  These come from the daily bars kept for Daily SMA x4, up to 20 years back.
- Length 1 to 2147483647 (NinjaTrader's Int32). A length longer than the stored history shows no line, as on
  NinjaTrader with too few bars loaded. A Smooth length past Int32 is 1, as NinjaTrader's arithmetic makes it.
- Tick, Volume, Range, Renko and NinjaTrader's other bar types are not offered as sources: they would need every trade
  of the chart's span, and their bars are not this app's to rebuild for a study.
- A Second source works on seconds, minute, hour and 1D charts. On tick, volume, range and Renko charts and on 2D, week
  and month charts the server would have to send every source bar of the chart's span (it can't tell which one each
  chart bar ends on), so it says so: use a Minute or longer source there. It reads at most 4 million stored trades a
  request; further back, and where only 1-minute bars are stored, each minute counts as the source bars closing in
  it, all at its close and no more than its trades. The first answer for a chart reads its span of trades; each
  after goes on from the last, reading only the trades since.

Live bars keep their last value, as NinjaTrader's do (Exact and Live). On NinjaTrader (Calculate.OnPriceChange) a chart
bar that ran live keeps what it showed at its last price change, and its chart series runs first on the trade that
opens the next source bar. So a source bar that closes inside a chart bar counts from the chart bar's next price change
after that trade; with none, from the next bar on. A reload counts it in the bar it closed in. The chart here does the
same:

- A live bar keeps the value of its last price change (or of the trade that opened it), also once it has closed and
  later answers have come; a source bar that closed inside it after that counts from its next price change or the
  next bar. A trade at the same price changes nothing.
- A source bar that closed by the bar's open counts at the bar's first trade where both the chart and the source are
  Second or Minute bars (seconds, minute and hour charts; NinjaTrader's catch-up), here once the server's answer to
  that trade is in, a moment later. With a Day or longer source, or on a tick, range, 1D or longer chart, it counts
  from the bar's next price change, as on NinjaTrader. One the server has closed while the market was shut (no trade
  after it yet) follows the same rule at the session's first trade.
- A reload draws every bar as of its close, as NinjaTrader's does: a new symbol, timeframe or session, Reload, a
  reconnect, a gap fill's reload, another tab and back where that tab shows another symbol, timeframe or session, and
  bar replay starting, jumping or ending. A tab with the same symbol, timeframe and session shows the same bars, and
  they keep their live values (an HTF EMA with other settings there starts anew, as below). Changing an HTF EMA's
  source, length or mode, or turning it off and on, also from another device, starts that one anew the same way
  (NinjaTrader adds the indicator anew); an answer the server was still working on for the old settings is dropped.
  Its color, style and width keep what it shows. Older bars loaded at the left leave the live bars' values as they
  were. Each HTF EMA on a chart keeps its own.
- With a Second source in a quiet market such bars are common: in the parity check's thin market (4 to 10 trades a
  minute) 176 of 330 live bars of a 1m chart with 15 Second, and 25 of 67 of a 5m chart with 45 Second and gaps, keep
  a value a reload draws differently, on NinjaTrader and here alike (no bar differs between the two). Where the
  chart and the source are both Second or Minute bars and the source's bars end on chart bar closes (a whole number of
  chart bars), live and reload draw the same, as does Smooth (this chart's own bars) on any chart. With a Day or
  longer source, or on a tick, range, 1D or longer chart, the first bar after a source close keeps the value without
  it when it has no price change after its opening trade, as on NinjaTrader's live chart: in the parity check, 1 of
  306 live bars of a 1m chart with 1 Day and gaps (the session's first bar, 17:01, with one trade).
- The chart has a closed source bar once the server's answer with the trade after it is in. The server sends bar
  updates to browsers in batches every 150 ms, and the page asks on the first update after the source bar's close, at
  most every 10 seconds (with a Second source shorter than 10 seconds, or a close within 10 seconds of the last ask,
  up to 10 seconds later). Until the answer is in, about 150 ms plus its round trip after that trade, a price change
  keeps the value without the closed source bar where NinjaTrader's counts it. Price changes within one batch reach
  the page as one update, so as one price change (NinjaTrader's later ones in that batch would count a source bar
  that closed in it), and a batch that ends at the price shown before is no price change here. The parity check gives
  the browser each trade as an update, with the answer to it before the next, so it does not cover these.
- Bar replay steps whole bars, each at its close, with no trades inside them: each bar shows what a reload shows.
  NinjaTrader's Playback runs replayed trades as realtime, so its bars would keep their last values as on a live
  chart; a replayed bar here can show a source bar that NinjaTrader's playback counts from the next bar. With
  NinjaTrader's Tick Replay on, its historical bars keep their last values too; history here loads as a reload.

On an RTH chart the higher timeframe follows the chart's hours, as NinjaTrader's added series follows an RTH
trading-hours template: hour bars 08:30-09:30 ... 14:30-15:00 (7 a day, not 23), Day bars of the regular hours, and
the Smooth line's start from the RTH bars before the chart's first.

A seconds chart's length is far more bars than the chart holds (75600 on a 1-second chart), so the server rebuilds
its last 4 lengths of bars from the stored trades, at most 4 million trades a request. Further back, and where only
1-minute bars are stored (bars imported, or a gap filled from a provider without tick history), each minute counts as
the seconds bars that open in it, all at its close and no more than its trades. With the trades stored the line is
NinjaTrader's to well under a tick. From 1-minute bars alone it is close on 15- and 30-second charts but can be a few
points off on 1- and 5-second ones: NinjaTrader's seconds bars exist only where a trade printed, and a minute bar
doesn't say how many seconds did.

Parity check against the original C# (needs mono and node), from `server/`:
`tests/htfema_csharp/build.sh <tatanka-indicators checkout> <workdir>`, then
`python tests/htfema_parity.py <workdir> [days] [5m|1D|t3|15s] [seed] [ES|NQ|CL|GC] ['{"Mode": "ExactHTF"}'] [rth]`
(`rth`: an RTH chart's bars; the settings can name any source, e.g. `'{"HtfPeriodType": "Week", "HtfPeriod": 1}'`).
Add `live` (chart 5m, 1m or 4h) to run it as NinjaTrader runs a live chart with
Calculate.OnPriceChange: every call is checked against what the browser shows then (htfEmaLive, with the server's
answer to that trade), every bar the live chart ends on against the browser's, and a reload of each against the other
(see the script's header for its variants). `tests/test_parity_hema.py` runs a set of these for every source type when `TATANKA_INDICATORS` points
at a checkout and mono is installed.

## Tatanka Daily SMA x4

Studies ▾ → **Daily SMA x4** (off until you turn it on). A port of the NinjaTrader Tatanka Daily SMA x4 (kept
unchanged in `server/tests/dsma_csharp/`): four simple moving averages of real daily closes, 8, 21, 50 and 200 days
by default, on any chart: tick, minute, hour, day, week or month.

- The daily bars come from the 1-minute bars stored here, as CME's daily bars are: one per trading day (17:00-16:00
  CT; a session cut short by a holiday halt joins the next day's, as it has no settlement). On an RTH chart, one per
  regular session, a halt's joining the next day's there too: the RTH 1D chart's bars. Like NinjaTrader's
  `AddDataSeries(Day, 1000 bars)`, at most the last 1000.
- A line only starts once a full window is stored (Pine's `ta.sma`): the 200 needs 200 trading days of 1-minute
  history. The Studies panel says when there are too few.
- Each chart bar shows the SMAs as of the last day that closed by that bar's close, as NinjaTrader runs it: today's
  bars show yesterday's values, and the last bar of a day (and a daily bar) its own. The forming bar shows the
  developing values with the live price; a bar that formed live keeps the values it had then, until the chart
  reloads (NinjaTrader's realtime bars do the same).
- Labels "200 SMA - 6897.25" in each line's color, Label Offset bars right of the last bar, only while the last bar
  is on screen; the chart's right margin grows to fit them. Price markers on the axis; the legend shows each value.
- Settings…: the four lengths (1-1000), Line Width, Show Labels, Label Offset, Label Size, and each plot's color and
  dash style (their width is Line Width, as in the original). Futures only, not on free-data charts.

Parity check against the original C# (needs mono and node), from `server/`:
`tests/dsma_csharp/build.sh <workdir>`, then
`python tests/dsma_parity.py <workdir> [days] [5m|30m|4h|t3] [seed] [ES|NQ|CL|GC] [8,21,50,200]`: history plus 90
realtime minutes, every value equal.

## Tatanka If/Then

Studies ▾ → **If/Then Bias Table**. A port of the NinjaTrader If/Then Bias Table v1.0.0 from
tatankatrading/tatanka-indicators (MPL 2.0). Paste an If/Then block on the **Plan tab**, one band per
line, top band first, and press **Save**. Save keeps it as the chart's symbol's plan. When the bands' prices are far from
that symbol's price (the middle of their edges more than 1.5 times off it, as NQ's plan pasted on the ES chart), the
first Save doesn't save. It says in red whose prices they look like and becomes **Save to ES anyway**, which saves them.
An edit or another symbol goes back to plain Save:

```
BIAS|LO|HI|TEXT
U|7450|9999999|Accepts above 7450 → continuation, next target 7480
P|7405|7420|Pivot ~7412
D|0|7385|Below 7385 → range break
```

`0` = no bottom, `9999999` = no top, a literal `\n` breaks the text, `#` at the start of a line is a comment.
The block is stored on the server per symbol, so the phone shows what you pasted on the PC (open charts update
right away). A line and a label at each band's bottom; the band price is in now is highlighted, on every tick.
**Alerts on the plan**: **Create alert** under the block on the Plan tab (or Condition → **If/Then bands** in the
alert dialog). A line row alerts when price touches it, a zone row when price comes into it, with no chart open, and
the alert follows each new paste (see [Alerts](ALERTS.md#alerts)).
On a phone-width chart the labels are one line each (… where cut, at the chart's edge) and the table shows only the
band price is in, so the chart stays readable; the whole block is on the Plan tab. **Tap a label** (or the table) for
the full text, wrapped to fit; tap again for one line. The same switch is **Full text** in Studies > If/Then (this
device).
Color by **Bias** (U/V/D/P/N) or **Position** (above price = resistance, below = support, within 10% of the
previous day's ATR = neutral). The table and ATR zones are off by default, as in the original.

- **Price source** as NinjaTrader's: Close (default), Open, High, Low, HL2, HLC3, OHLC4, HLCC4, or **Input series**,
  which reads the **Input series** setting (NinjaTrader's Data Series > Input series, at the top of its Settings): the
  bars as a price type (Close by default, Open, High, Low, Median, Typical, Weighted) or a line on this chart: an
  indicator's (EMA 21, Bollinger 14 2: Upper), the session or RTH VWAP and the bands shown, an HTF EMA, or a Daily SMA
  x4 plot. The anchored VWAP and the Tatanka profiles are not offered. It is this chart's own, and Apply to all charts
  leaves it as each chart has it (this chart's as the dialog shows it). A line taken off the chart reads Close.
- The table's **Background** and **Border** colors have an opacity, as NinjaTrader honors their alpha. The Position
  colors have none: NinjaTrader sets the zones', lines' and labels' alpha itself, so theirs never shows.
- The header's **Instrument label** starts as the chart's symbol, not NinjaTrader's fixed "ES": NinjaTrader's is typed
  on each chart, while here it is kept per symbol with the block, so each symbol's starts as its own name (ES shows
  ES, as NinjaTrader's default does).

Labels sit at the chart's right edge, so they stay in the same spot when you zoom or scroll (NinjaTrader draws them
75 bars after the last candle, which moves them as the bars get wider or narrower). The chart keeps Label Offset bars
of room right of the last candle while labels are shown (75); lower it in Settings… to take that room back. The previous day's ATR comes from your stored 1-minute bars.

Parity check against the original C# (needs mono and node), from `server/`:
`tests/ifthen_csharp/build.sh <tatanka-indicators checkout> <workdir>`, then `python tests/ifthen_parity.py <workdir>`.

## VWAP (session, RTH, week, month, quarter, year)

The VWAP as TradingView's VWAP indicator and NinjaTrader 8's Order Flow VWAP have it: the average price of every trade
since it started, weighted by volume, with up to three bands around it. Each VWAP starts over at its **anchor period**:

| Anchor period | Starts over at | As |
|---|---|---|
| Session | each 17:00 CT open (on an RTH chart too: the night's trades count) | TradingView's Session, NinjaTrader's Session |
| RTH | each regular-hours open (ES and NQ 08:30 CT, CL 08:00, GC 07:20), on half days too | an RTH trading hours template |
| Week | the Sunday 17:00 CT open | TradingView's Week, NinjaTrader's Week |
| Month | the 17:00 CT open of the month's first session (the evening before its first trading day) | TradingView's Month, NinjaTrader's Month |
| Quarter | the same for January, April, July and October | TradingView's Quarter |
| Year | the same for January (New Year's Day is closed: 2027 starts Sunday January 3, 17:00 CT) | TradingView's Year |

A session belongs to the period of the day it trades for (its trade date): the 17:00 CT open trades the next day. So
August 2026, which starts on a Saturday, starts at Sunday August 2, 17:00 CT, and December 2026 at Monday November 30,
17:00 CT (the session that trades Tuesday December 1). A holiday's short session that CME settles with the next
trading day counts toward that day, as the app's daily, weekly and monthly bars count it: Thanksgiving's (Thursday,
halted at 12:00 CT) is Friday November 27's, and the Friday July 3, 2026 session (Independence Day observed) is the
week of July 6's. Why trade dates: it is how CME settles, how its daily, weekly and monthly bars group sessions, and
how TradingView and NinjaTrader (on CME's trading hours) draw them, so the VWAP starts over where the chart's own W and
M bars start, and an alert sees the same line.

**Where it is worked out.** On the server, from every trade, as the session VWAP always was: each bar carries the
VWAP and its standard deviation of each period. So it is the same on every chart and device, keeps running with no
chart open, and alerts can watch it and its bands. A chart's history (and older history, a replay, an alert's start)
is rebuilt from the stored 1-minute bars, each one's typical price (high, low and close over 3) times its volume, as
the session VWAP's history is: a reloaded chart's line can differ from the live one by a few hundredths of a point,
and the alert's line is rebuilt the same way as the chart's.

**How far back it is complete.** The server keeps the 1-minute bars for good (only trades older than the retention, 5
years unless changed, are deleted). A monthly, quarterly or yearly VWAP is the whole period's when the stored 1-minute
bars reach back to the period's first session: with NinjaTrader's history or a Databento import, years back. On a new
install, or for a symbol added this month, the stored minutes start inside the period, and the VWAP starts at the
first stored minute until the next period starts (it can't know the trades before). A chart that starts inside a
period (a 5-minute chart holds about two weeks) still has the whole period's VWAP: the server adds the period's stored
minutes before the chart's first bar.

**On the chart.** Studies ▾ > **VWAP (session)** and **VWAP (RTH)** turn the two VWAPs from before on and off. Open
either row (its name) for its panel:

- **Anchor period**: Session, RTH, Week, Month, Quarter or Year.
- **Settings…**: its settings in the Indicators dialog (below).
- **+ Add another**: one more VWAP on this chart, with settings of its own: the first period the chart's VWAPs don't
  have yet (Week, then Month, Quarter, Year), in a color of its own, with band 1 and its fill on (TradingView's
  defaults for a new VWAP). It gets its own row ("VWAP (week)") and legend row. Up to 8 VWAPs on a chart. **Remove**
  (or unticking its row) takes one of these off, with its settings.

Each VWAP's legend row shows its name and value in its line's color, then each band that is on in its own; ⚙ (or a
double-click) opens its settings, the eye hides it, and the right-click menu has **Add alert…**. The data window lists
them too. Two of the same period are numbered: "VWAP (week) 2".

**Its settings** (Indicators dialog), as TradingView's VWAP Inputs and Style:

- **Inputs**: **Anchor period**; **Bands calculation mode**: **Standard deviation** (of the prices traded since it
  started, weighted by volume: band 1 at 1 is one standard deviation above and below) or **Percentage** (of the VWAP:
  1 is 1% above and below, 68 points on ES at 6,800); **Band 1, 2, 3**: each on or off, with its multiplier (any value
  from 0 to 100: 0.5, 1.5, 2.25...).
- **Style**: the VWAP and each upper and lower band: shown, color, opacity, width (1 to 4 px), solid, dashed or dotted.
  **Fill 1, 2, 3**: the shading between each band pair (drawn while its band is on, over the smaller one when two are
  on, as TradingView's), its color and opacity. A fill stops where the VWAP starts over (it is not drawn across the
  17:00 CT open, nor over the RTH VWAP's nights). **Prices on the price scale**: its lines' last values as labels on
  the price axis. A new color for the VWAP goes to the bands and fills that had its color.
- **Reset to defaults**: the session and RTH VWAP as they were always drawn (2 px in lavender `#b39ddb` and cyan
  `#4dd0e1`, the bands in the same color 53% opaque, 1 px, dashed; no bands, no fills, no prices on the scale); another
  one as + Add another made it. Its period and color stay.
- **Presets ▾**: save these settings under a name, load them into any VWAP, on any device.
- **Apply to all charts** (the dialog's button, as for the other indicators): these settings (its bands, lines, fills
  and prices on the scale) on the VWAP of the same period in the same place on every tab of every chart, layout and
  workspace: from the weekly VWAP, each chart's weekly VWAP (from a second weekly one, each chart's second); from the
  session or RTH VWAP, each chart's, on or off. A chart without one is left as it is, and each keeps its own eye
  (shown or hidden).

**Whose they are.** Each chart's own, as its other studies: the open tab's (or its linked tabs' shared set), a
layout's chart its own, saved in the workspace, on every device. A new tab starts as a copy of the chart it comes
from. Indicator templates carry the VWAPs and their settings. On a free-data chart: "Needs this app's own futures
trades", as before.

**From before.** A chart saved before this version had one set of 1σ, 2σ and 3σ switches for both VWAPs. It opens
exactly as it was: each VWAP with the bands those switches had on, in its colors, no fills, no prices on the scale.
The only change you see is the legend: the session VWAP's row is in its line's lavender (it was amber), and the RTH
VWAP's in its cyan (it had no color), each with its bands' values when they are on. From the first change to a VWAP's
settings, its bands are its own.

**Alerts**: Create alert > **Session VWAP**, **RTH VWAP**, **Weekly VWAP**, **Monthly VWAP**, **Quarterly VWAP** or
**Yearly VWAP**, the line or a band ([ALERTS.md](ALERTS.md#alerts)).

### For developers: the VWAPs

- **Server** (`server/chartsrv`): `bars.Series` keeps a `studies.Vwap` per session (keyed by its 17:00 open), RTH day
  and period (`Series.periods`: week, month, quarter, year, keyed by `studies.period_key`, the trade date after
  `sessions.counts_toward`). Every trade (and every stored minute, by its typical price) goes into all of them;
  `Series._set_st` writes each bar's `st`: `[session VWAP, sd, RTH VWAP, sd, week, sd, month, sd, quarter, sd, year,
  sd]`, the RTH pair empty outside RTH. A history that starts inside a period is seeded by `studies.PeriodSeeds`: it
  sums the period's stored minutes before the history's first one in SQL, relative to the period's first price as
  `Vwap` keeps its sums. Chart history and the study alerts' series (`workers.build_series`) and replays give the
  series one as its `seeder`, called at the first trade or minute it reads; older history uses `studies.seed_vwaps`
  (`older._vwap_from`), and older tick charts, built session by session, move those sums from one session to the next
  by that session only. (market.py is left as main has it.)
- **Alerts**: `study_alerts.VWAPS` maps `vwap`, `rth_vwap`, `vwap_week`, `vwap_month`, `vwap_quarter`, `vwap_year` to
  the series' VWAP; `band` is any multiplier from -100 to 100 (an integer one is stored as one, as before) and
  `mode: "pct"` makes it percent of the VWAP (`band_level`). A new period's line appears at its first trade: a first
  look, never a touch.
- **Chart** (web/app.js): the VWAPs are study keys in `S.st`: `ve`, `vr` and `vw_2` on (up to 6 more); their settings are
  `S.vwSet` (key -> settings), kept with the chart's studies as `vwaps` (`studyStore`; `TK_PER_CHART` in layout.js), in
  tab snapshots and indicator templates. One VWAP's settings (`vwClean`):

  ```
  { anchor: 'session' | 'rth' | 'week' | 'month' | 'quarter' | 'year',
    mode: 'sd' | 'pct', bands: [{ on, m }] x3,
    plots: { v, u1, l1, u2, l2, u3, l3: { on, color, op, width, style } },
    fills: [{ on, color, op }] x3, axis }
  ```

  The bands, plots, fills and axis are `vwapLook`, the anchored VWAP's too (`avClean`); `vwOf(key)` is a VWAP's
  settings, or for `ve` and `vr` never set, the look from before with the bands of the old `b1` to `b3` switches.
  `vwDraw` draws one from `bar.st` at its period's place (`VW_ANCHORS[anchor].at`) with `avPoint` and `lineLook`;
  `vwPrim` (an `AnchoredVwapPrimitive`) draws the fills, broken where the period changes (`vwPeriod`, client side:
  the trade date, `taTradeDay` for holiday halts). The dialog entry is `vwAdapter('vw:<key>')` (`vwSchema`,
  `vwDlgValues`, `vwDlgRecord`), presets of kind `ind:vwap`. Apply to all charts: `applyAll` returns `{ vw, key, anchor,
  k, rec }` (`vwPlace`: its place among the chart's VWAPs of that period, `vwKeys` order); `vwAllCharts` sends it on
  as the Opening range's does (`vwAllHere` on this chart's tabs and shared set, layout.js `vwAll` (its `ownSetAll`,
  the Opening range's too) on the other charts open, the chart positions not open and the other workspaces, each chart's
  set through `tkVwPut`).
- **Tests**: `tests/test_vwap_periods.py` (server: math, boundaries, seeding, alerts), `tests/test_vwap_chart.py` (the
  chart, held to main's drawing in `tests/vwap_fixtures`), `tests/test_vwap_apply_all.py` (Apply to all charts: the
  VWAP each chart's set gives it to, this chart's tabs and shared set), `tests/test_vwap_page.py` (the page in Chrome,
  Apply to all charts in a two-chart layout too).

## Anchored VWAP

A VWAP that starts at a bar you pick, as TradingView's Anchored VWAP: from that bar on, the average price weighted by
volume, with bands around it. A chart can have several (up to 10 for one symbol), each with its own anchor and
settings. Studies ▾ > **Anchored VWAP**.

**Whose it is.** Each one belongs to the chart you added it on, kept with that chart's other studies: the open tab's
own (or, for linked tabs, their shared set), and in a layout, that chart's own. It is also the symbol's it was added
on: switch that chart to NQ and it hides, switch back to ES and it is there again. Other charts of ES, other tabs and
the layout's other charts don't show it. A new tab, and a layout's chart opened for the first time, start as a copy of
the chart they come from, its anchored VWAPs too, as with every study. It is saved in the workspace, so it is there
after a reload and on your other devices.

**Add one:**

- **+ Tap a bar**, then tap (click) the bar to start at. Esc or a right-click cancels. Ticking the row's box does the
  same.
- **+ Quick anchor…**:
  - **This session's open**: the 17:00 CT open of the session the last bar is in (on a Monday, Sunday 17:00).
  - **RTH open**: the latest regular-hours open (ES and NQ 08:30 CT, CL 08:00, GC 07:20), on a half day too. Before
    today's open, the last trading day's.
  - **Prior session's high bar** and **low bar**: the bar with the highest high (lowest low) of the session before
    this one, split as the chart's session breaks are (the first of two equal ones). That session must be on the bars
    loaded: scroll back, or pick a longer timeframe.
  - **Start of the week, month, quarter, year**: the 17:00 CT open before its first trading day (a day CME is closed,
    as New Year's Day, is skipped).
  - **Highest high in view** and **lowest low in view**: of the bars on the screen.

  A quick anchor is a fixed moment once picked, as in TradingView: tomorrow it does not move on to tomorrow's open (the
  session and RTH VWAPs restart by themselves).
- **A date and time** typed in Central Time, then **+ Add**. A time after the last bar starts when that bar comes.

On a longer timeframe the line starts at the bar that holds the anchor (on an RTH chart, the next day's bar for an
anchor after the RTH close); on tick, volume, range and Renko bars, the first bar after it. An anchor before the bars
loaded loads the older bars back to it, up to the 60,000 bars a chart holds; when those can't reach it, it starts at the
first bar and its settings say so. Each one has a small ▲ under its anchor bar.

**Move it**: drag its ▲ left or right (mouse or finger); or in its settings type a new date and time, press **Tap a
bar**, or pick one under **Move to…**.

**Its settings**: click its name under Studies ▾ > Anchored VWAP (or ⚙ on its legend row). Two tabs, as TradingView's:

- **Inputs**: the anchor (CT); **Source**: hlc3 (the default: high, low and close over 3), close, ohlc4 or hl2;
  **Bands**: **Standard deviation** or **Percentage**; three bands, each on or off with its multiplier. TradingView's
  defaults: band 1 on at 1, bands 2 and 3 off at 2 and 3. So a new one shows the VWAP and its 1 standard deviation band.
- **Style**: the VWAP and each upper and lower band: on or off, color, opacity, width (1 to 4 px), solid, dashed or
  dotted. The bands start in the VWAP's color, see-through and dashed, as the session VWAP's bands. **Fill 1, 2, 3**:
  the shading between each band pair (over it when two are on, as TradingView's), with its color and opacity (8% to
  start). A new color for the VWAP goes to the bands and fills that had its color. **Prices on the price scale**: its
  values as labels on the price axis. **Name on the line**: "AVWAP Nov 20 08:30" (its anchor in CT) at its end.
- The eye hides it and keeps it on the list; ✕ removes it. Each new one takes a color of its own. Unticking the
  Anchored VWAP row removes all of this chart's for this symbol.

**What the bands mean:**

- **Standard deviation**: how far prices have traded from the VWAP since the anchor, weighted by volume (TradingView's
  formula: the volume-weighted spread of the source around the running VWAP). Band 1 at 1 is one standard deviation
  above and below. If prices since the anchor spread like a bell curve, about two thirds of the volume traded inside
  band 1 and about 95% inside band 2 at 2. The bands widen while price travels away from the VWAP and narrow while it
  holds near it.
- **Percentage**: a fixed share of the VWAP: 1 is 1% above and below (68 points on ES at 6,800), 0.25 a quarter of that.

**Legend and data window**: its legend row shows the VWAP's value and each band's at the crosshair, in their colors;
the data window (⚙ Chart) lists them too, after the bar's prices.

**Not offered**: alerts on an anchored VWAP or its bands (alerts run on the server with no chart open, and an anchored
VWAP is worked out in the browser from the chart's own bars; use a price alert at its level); an anchored VWAP as the
If/Then **Input series**. Indicator templates don't carry anchored VWAPs: an anchor is a moment on one symbol's chart.
On a free-data chart it says "Needs this app's own futures trades", as before.

**From before**: an anchor set before this version was one per symbol and showed on every chart of that symbol. After
the update it goes to one chart, as its own anchored VWAP (with the settings above), and the old anchor is removed, so
the other charts don't show it: in a layout, the first chart that shows that symbol by its place in the layout (chart
1, else chart 2...), whichever chart's page happens to load first; on a single chart (a phone shows a layout's first),
that chart. A layout's chart opened for the first time doesn't copy that one. For developers: `avMigrate` leaves it
when `avEarlierChart` finds a chart before this one (layout.js `tkCellSym`: its open tab's symbol as the browser keeps
it, the first chart's for one never opened) showing the symbol; tests in `tests/test_avwap.py` (two and three charts,
every load order, chart 1 on another symbol) and `tests/test_avwap_page.py` (Chrome, chart 1's page held back).

## Opening range and session levels

Studies ▾ > Price and levels > **Opening range and session levels**. Opening range breakout levels and the day's key
prices as lines, the way ES and NQ day traders draw them: TradingView has no built-in for it (community scripts do it),
NinjaTrader 8 has Current Day OHL and Prior Day OHLC, and opening ranges come from third-party indicators. All times are
Central Time. A day is drawn once the two sessions before it are stored; until then its legend row says so.

**Opening range windows.** One or more at once, each with its own color:

- **Length**: 5, 15, 30 or 60 minutes, or any number of minutes (Other…, 1 to 1380); or up to a time that follows the
  symbol: **To London open**, **To RTH open**, **To RTH close** (an early close on a half day).
- **Start**: the **RTH open** (each instrument's own, from config/instruments.json: ES and NQ 08:30, CL 08:00, GC 07:20),
  the **Globex open** (17:00 the evening before; a Monday's is Sunday 17:00), the **London open** (08:00 in London: 02:00
  CT, and 03:00 CT for the few weeks in March and at the end of October when only one of the two has changed its clocks),
  or a **time** (Time (CT); 17:00 or later is the evening before; 16:00 to 17:00 is the daily break and is refused).
- While a window is forming its box grows with each trade. Once it is over, its **high**, **low** and **mid** (half way
  between them) run from its end to the close of its session: the RTH close (15:00 on ES, 13:30 on CL, 12:30 on GC)
  for a window that starts in regular hours, else the 16:00 Globex close. A window that lasts to the RTH close itself has
  its lines from there to the Globex close. A holiday's halt or early close ends them there.
- **Name**: up to 16 characters, said on its box, its lines, the legend and its alerts ("Asia high 6812.25"). Left empty
  it goes by its length and start: "OR 15", "OR 30 Globex", "OR Globex to RTH".
- **Extensions**: lines a multiple of the range above the high and below the low, from the list typed (0.5, 1, 2: half a
  range, one range, two ranges). Off to start with.
- **Shade the window**: the window as a box from its high to its low, in its color (Box opacity, 10% to start).

**Sessions: Asia, London, New York.** Two sets are ready made. Search Studies for "london", "asia" or "overnight" and tick the
set, or press its button in this row's panel: it goes on as another copy, without session levels, and what is on the chart
stays as it is. Presets ▾ in the settings has them too, for the copy open there: they fill in the windows and show the last
three days, and leave the session levels as they are:

- **Asia, London, New York**: Asia from the 17:00 CT open to London's open, London to the symbol's RTH open, New York the
  regular hours. They meet and never overlap, on ES (08:30 to 15:00), CL (08:00 to 13:30) and GC (07:20 to 12:30) alike.
- **Overnight high and low**: from the 17:00 CT open to the RTH open. Its high and low are lines from the first minute of
  the regular hours, for a break or a fade of the overnight range, and for an alert.

These are this app's session times, not an exchange's: TradingView's Trading Sessions draws its own hours. On an RTH chart the
night windows have nothing in them, and New York's lines, which start at the RTH close, never show.

**Session levels**, each with its own Show, color, opacity, width, line style and label text:

| Line | What it is |
|---|---|
| Session high, low, mid | The session's high and low so far, as of each bar's close (a step line, as NinjaTrader's Current Day OHL), and half way between them. They move with each new high or low. |
| Session open | The first trade of the session (the 17:00 open; on an RTH chart, the RTH open). |
| RTH open | The first trade at or after the regular-hours open, from there to the RTH close. |
| Prior high, low, close | The session before's high and low, and its close: **the last trade at or before its regular-hours close** (15:00 CT on ES and NQ, 13:30 on CL, 12:30 on GC; an early close's time on a half day), as NinjaTrader's Prior Day OHLC takes it on an RTH template. It is not CME's settlement price (on ES the volume-weighted average of 14:59:30 to 15:00:00), which can be a tick or two away. |
| Prior week high, low | The week before's high and low: Monday to Friday trade dates, as the W chart groups them. |
| Prior month high, low | The month before's, by trade date, as the M chart. |

To start with: one 15-minute window from the RTH open, and the session high and low and the prior high, low and close.

**What a session is.** A trade date, as the 1D chart's bars and the AMT Toolkit's prior day: from the 17:00 CT open to
the close. A holiday halt has no settlement, so its short session counts toward the next trade date, as CME's daily bars
count it:

- **Thanksgiving** (Thursday, halt at 12:00 CT): no opening range or levels of its own; its trading is part of Friday's
  session, which runs from Wednesday's 17:00 open.
- **The day after Thanksgiving** (Friday Nov 27, 2026): the app's exchange calendar (config/holidays.json) has CME's
  early close at **12:15 CT** for ES and NQ (13:45 for CL and GC); the lines end there and the next session's prior close
  is the last trade before 12:15. The stock market closes at 12:00 CT that day; ES and NQ trade on to 12:15.
- **A closed day** (Christmas, New Year's Day, Good Friday): nothing is drawn for it; the next session's prior session
  is the last one that traded (Dec 28's is Dec 24's, which closes at 12:15).

**Every timeframe and bar type draws the same levels.** They are worked out from **1-minute bars** of the chart's symbol
and hours, whatever the chart shows: on a 7-minute chart the 15-minute window is still 08:30 to 08:45 exactly, and on
tick, volume, range and Renko charts it is the same high and low as on a 1-minute chart (not the bars that happen to
overlap the window). The lines are placed by time on the chart's bars, part way into a bar where the window ends inside
one. On a chart of bars shorter than a minute (seconds) the session's step lines change once a minute. On a D, W or M
chart it draws nothing (intraday levels). On an RTH chart the levels are the regular hours' (its 1-minute bars are the
regular hours only): a Globex or night window has nothing in it there.

**On the chart.** Labels are on the latest day's lines: the name and price ("OR 15 high 6812.25"), two at one price as
one label ("OR 15 low, Low 6796.75"), in the room the chart keeps right of the last bar (as the AMT Toolkit's labels),
one that would cover another moved down (another copy's too), none under the legend. Each window's box has its name over its top left
corner ("OR 15"). **Labels on the price scale** (Price scale group) puts the latest day's prices on the price axis too.
**Days shown**: 1 (today only, the default) to 20; the older days draw their boxes and lines without labels. The
labels and boxes' names draw in front of the bars; the lines and boxes are a layer (Studies ▾ > On this chart) like
any study.

**Legend and data window.** Its legend row shows each window's high and low and each level's value at the crosshair, in
their colors (⚙ settings, the eye, and in the right-click menu Add alert… and Remove). The data window (⚙ Chart) lists
every line, the mids and extensions too.

**Its settings** (⚙ in its legend row, or Settings… in its Studies row), in the Indicators dialog as the other studies:
**Inputs** (the windows, extensions, extension multiples, days shown), **Style** (the box, the range lines' show,
opacity, width and line style, in each window's color; labels on the lines), **Levels** (each session level) and
**Price scale**. **Presets ▾** saves them under a name for any copy on any device; **Reset to defaults**; **Apply to all
charts** gives them to the same copy (the first, the second...) on every tab of every chart, layout and workspace. They
are each chart's own, as the VWAPs': the open tab's (or its linked tabs'), a layout's chart its own, saved in the
workspace, on every device; indicator templates carry them.

**Several on a chart.** Its Studies row's **+ Add another** puts another copy on the chart (up to 4), with the next
window length the chart doesn't have yet in the next color and no session levels: a 60-minute range in its own copy,
say. Each has its own row, legend row, settings and layer; **Remove** (or unticking it) takes one off with its settings.

**Alerts.** Create alert > Condition **Opening range and session levels** (or Add alert… in its legend row): the Line list
has each window's high, low, mid and extensions of the copy it came from (the first one shown, else a new one's), then
every session level. It fires when price touches the line (within *Touch within* ticks) and re-arms once price has moved
*Re-arm after* ticks away, as the VWAP alerts do ([ALERTS.md](ALERTS.md#alerts)). The server works the line out from
its own 1-minute bars of the chart's hours with the same rules as the chart, so it fires at the chart's number with no
chart open. An opening range line has no level until its window is over, and none after its session's close; the
session high and low move with each new high or low, so price running through an old high fires there, and a retest
after it has re-armed fires again.

### For developers: opening range and session levels

- **Chart** (web/app.js): study keys `orng` and `orng_2` to `orng_4` in `S.st` (on, off, hidden), settings in `S.orSet`
  (key -> settings, kept with the chart's studies as `orngs`: `studyStore`, `TK_PER_CHART` in layout.js, tab snapshots,
  indicator templates, the layout page's messages). One copy's settings (`orClean`):

  ```
  { wins: [{ on, start: 'rth' | 'globex' | 'london' | 'HH:MM', min, color,   // up to 6
             to?: 'london' | 'rth' | 'close', name? }],   // to: where it ends in place of its minutes
    extOn, ext: [0.5, 1, 2], box, boxOp, days, labels, axis,
    lines: { h, l, m, x: { on, op, width, style } },                // the range lines, in each window's color
    levels: { hi, lo, open, mid, rth, ph, pl, pc, wh, wl, mh, ml: { on, color, op, width, style, text } } }
  ```

- **Bars**: `orFeed` subscribes to the chart's symbol's 1-minute bars (`op: 'sub'`, spec `1m`, the chart's RTH flag,
  ids from 3e6) for every copy at once; `orBack` loads older ones from `/api/older` until they hold the days shown plus
  two; `orDaily` the 1D bars (`/api/older`, 80 of them) for the prior week and month, again each trade date. A replay
  cuts them at its clock.
- **Levels**: `orCompute(minutes, { rth, rthOnly, windows, days, asOf, cut })` (web/studies.js) gives each day shown
  (the first two trade dates in the minutes are never shown: the first can be cut short, so it is never a prior
  session, and the second is the third's prior session); `orDevAt` the session's high and
  low as of a time; `orPeriods` the prior week and month from 1D bars. `orBuild` (app.js) turns them into boxes, flat
  lines and step lines for `OrLevelsPrimitive` (lines and boxes: a layer; its `labels` twin: labels, boxes' names and
  price-scale tags, in front of the bars). `orLabelRoom` sets the right margin (`amtLayout`).
- **Dialog**: `orAdapter('or:<key>')` (`orSchema`, `orDlgValues`, `orDlgRecord`), presets of kind `ind:orng`; the
  windows are indicators.js' control type `orwins`, the levels its `plot` with `text`. Apply to all charts: `orAllCharts`,
  `tkOrPut` and `workspaces.orAll` in layout.js.
- **Server** (`server/chartsrv/orng.py`): the same `compute`, `dev_at`, `periods`, line by line; `level` gives an alert's
  line at a moment (the closed minutes worked out once a minute, the forming minute's high and low added as they move).
  `study_alerts` keeps, per symbol and hours, a 1-minute series built as a chart's (`_OrSource`) and the same 1D bars as
  the chart (`older.build_older`). The alert is a study alert `{study: 'orng', line: {or?: {start, min, to?, name?}, line, m?},
  rth?}` (`orng.clean`, `orng.describe`); app.py's `AlertIn` takes `study: "orng"` and `line`.
- **Tests**: `tests/test_orng.py` (the levels against a hand computation, holidays, CL and GC, an RTH chart, the prior
  week and month, chart against server number for number, an alert firing), `tests/test_orng_page.py` (the page in
  Chrome: put on, replay, dialog, a live new high, reload, tabs, a layout, Apply to all charts, an alert).

## ES levels on SPX

Studies ▾ > Price and levels > **ES levels on SPX**, on an SPX chart (free data: Yahoo's ^GSPC, or IBKR's). Your ES
daily levels, the ones the **Daily levels** study draws on the ES chart, drawn on SPX: each day with its own levels and
its own basis. On an NDX chart it does the same with your NQ levels.

**The basis, fixed at the open.** The basis is ES minus SPX at the same moment, **08:31:00 CT**: the close of each one's
08:30 one-minute bar. It is not SPX's first 08:30 print: at 08:30 many stocks have not opened yet, so the index's first
value is often stale. Checked on Yahoo's minutes of Oct 29 to Nov 25, 2026 (20 days): SPX's first 08:30 print put the
basis 8.79 points from where it settled that day (its median from 09:00 to 15:00) on average, 32.94 at worst; 08:31's
was 2.08 away (4.42 at worst), 08:35's 1.23 (4.72). 08:31 stays: later is a little closer on average, no better at
worst, and four minutes later.

- Each SPX line is the ES level minus that day's basis, to the cent, flat for the whole day.
- ES's price: your ES feed (the chart's front contract, the one your levels are for), else Yahoo's ES=F. The legend
  names both sources: "basis 41.25 (08:31 CT, your ES feed and Yahoo)".
- Both prices are of the same minute. When either has none at 08:31, the first later minute both have, up to 08:35, and
  the legend says so ("08:33 CT, the first minute both had"). With none by 08:35: no lines that day, and the legend says
  why ("basis not available: no SPX price from 08:31 to 08:35 CT").
- A contract roll: your feed and Yahoo's ES=F can be on different contracts for a few days (Yahoo rolls on its own
  schedule). The basis then takes the contract your levels are for: the one nearer the price they were made at, when
  they carry it; else your feed's.
- Days older than SPX's 1-minute bars (Yahoo keeps about 7 days) use its 5-minute bars: their 08:30 bar closes at 08:35,
  so those days' basis is at 08:35 ("5-minute bars" in the legend).

**Before 08:31.** When the day's levels are there before 08:31 CT (or the evening before), until 08:31 the day's lines use a
**provisional basis** from the session before: ES at SPX's close (15:00 CT, 12:00 on a half day) minus SPX's close, the
same minute. They are dashed, drawn right of the last bar (SPX has no bars of the day yet), and labelled "provisional
basis 38.50 until 08:31". When 08:31's basis is in, the lines move to it with no reload: the chart asks every 10 seconds
around the open. Yahoo's SPX minutes come a few seconds late; its ES=F about 10 minutes late, so with ES=F the switch
comes about 08:41. With no open basis by 08:50: no lines, and why. **Provisional lines before 08:31** (Settings) turns
them off.

**Days.** Every trading day on the chart, up to 60, from the app's calendar: a day CME halts or closes for a US holiday
(Thanksgiving, Good Friday...) has no SPX session and no lines; a CME early close (the day after Thanksgiving, Christmas
Eve) is a half day for SPX, its close 12:00 CT. A day's levels are those for that day as they stood at its close; a day
with none of its own (only an earlier day's) has no lines and says so.

**On the chart.** As the Daily levels study: P, R1... and S1..., in the AMT Toolkit's level colors, P 2 px wide. The
latest day has labels (name and SPX price) and its prices on the price scale; older days are lines only. Its legend row:
the latest day's basis; hovering a bar of another day, that day's; hovering near a line, that line's SPX value and ES
level side by side ("R1 6809.00 (ES 6850.25)"). The data window (⚙ Chart) lists the day's basis and each line's SPX
value and ES level. On a D, W or M chart: the latest day only, from the last bar on. Saved pictures (📷) include the
lines and their labels; the legend row stays on the screen (a picture leaves the price pane's study names out).

**Settings** (⚙ in its legend row, or Settings… in its Studies row), in the Indicators dialog: **Levels** (by the
chart: ES on SPX, NQ on NDX; or one of them), **Provisional lines before 08:31**, each kind's line (Pivot, Resistance,
Support: shown, color, opacity, width, style, and the label text before each number: R gives R1, R2...), **Labels**
(name and price; name, price and the future's level; none) and **Prices on the price scale**. Presets ▾ and Reset to
defaults as the other studies. Each chart's own, as the other studies (each tab, each chart of a layout, the workspace,
every device).

**Alerts.** **Add alert…** in its legend row's menu (or Create alert… on the SPX chart, Condition **ES levels on SPX**;
**NQ levels on NDX** on an NDX chart): an alert when SPX touches or crosses one of the lines, on SPX's quotes as a price
alert on SPX is (IBKR live, or Yahoo's every 15 s, delayed), with no chart open. The server works the lines out the way
the chart draws them, from the same answer asked as often (every minute, every 10 s about the open, at once when new
levels come): before 08:31 CT the provisional lines (or none, with **Before 08:31 CT: the provisional lines** unticked,
which starts as the chart's copy has Provisional lines), then the open's as soon as the chart switches to them. Each line
fires as a Daily levels alert's level: within **Touch within** ticks of ES (0.25 points), then quiet until SPX has been
**Re-arm after** ticks away (8 unless you change it: 2 points); Every time, Only once or Once every … min (each line
waits by itself). A line that moves (the 08:31 switch, a new day, new levels) starts from the next quote, so one that
lands on SPX's price never fires for that. The message names the line, its SPX value, the ES level and the basis:
`SPX touched S2 6015.75 (ES 6035.00, basis 19.25)` (a provisional basis is named so before the switch). The Alerts tab reads
*SPX touches ES levels on SPX* (*from 08:31 CT* without the provisional lines).

**Not here yet.** Bar replay does not run on an SPX chart (it runs on this app's own trades: ⏪ is off there); the server
already answers as of a replay clock and never looks past it (a replayed 08:20 has the provisional basis).

### For developers: ES levels on SPX

- **Server** (`server/chartsrv/index_levels.py`): `answer(market, future, days, until, now)`; app.py's
  `GET /api/index_levels/{future}?days=1..60&until=<ms>` (`until`: bar replay's clock, `_until`). `PAIRS`: ES to SPX
  (`^GSPC`), NQ to NDX (`^NDX`), with Yahoo's `ES=F` and `NQ=F`. The answer:

  ```
  { future, index, symbol, clock, replay, poll_ms (when to ask again, live: 10 s around the open, else 60 s),
    days: [{ date, open, close, half, why,
             levels: LevelSet.to_dict() | null,
             basis: { value, kind: 'open' | 'provisional', at, minute, es, index, es_from: 'feed' | 'yahoo', es_name,
                      index_name, note, coarse (5-minute bars), from (provisional: the session it came from) } | null,
             lines: [[name, es, index]] }] }    // oldest first; the last is the day in session or still to open
  ```

- Prices are each bar's close at its end (`closes`): the feed's stored 1-minute bars (`bars_1m`, only the minutes asked
  for), the index chart's own source (`m.ext.bars`, 1-minute, and 5-minute bars for older days) and Yahoo's ES=F
  (`m.ext._yahoo`). A bar counts once its end is at or before the clock; another source's last bar also only once a
  later one came or 15 minutes passed (Yahoo stamps its forming bar with its last trade's time; its futures lag).
  `basis_from` tries `OPEN` (08:31) and the next 4 minutes, `es_order` the feed then ES=F, or on a roll (the two
  `ROLL_GAP`, 0.1%, apart at one minute) the levels' contract. The provisional basis: the session before's close and
  the 4 minutes before it, until `WAIT_UNTIL` (08:50). Days: `exthours.trading_day`, `close_time`, `previous_day`.
  The levels: `m.levels.get` live for the day in session, else `m.levels.as_of` at the day's close (or the clock);
  `level_date` must be the day.
- **Chart** (web/app.js, study key `lvidx`; web/studies.js `IX_PAIRS`, `ixClean`, `ixBuild`, `ixBasisText`,
  `drawIxLevels`, `IxLevelsPrimitive`): `ixSync` asks when the symbol, pair or days needed change (`ixRequest`, again
  at `poll_ms` and on a `levels` message), `ixRender` builds and draws; the lines are a layer (`LAYER_PRIMS.lvidx`), the
  labels, the provisional caption and the price-scale tags always in front. Settings: `tabSet().lvidx`, what differs
  from `ixClean(null)` (`tabSetSave`), dialog adapter `ixAdapter` (presets of kind `ind:lvidx`). A free-data chart's
  legend shows this row alone (`ixLegendRows`).
- **Alerts** (kind `lvidx` on the index's symbol, `params.free` as an SPX price alert, so free_alerts.py feeds it SPX's
  quotes): `{ free, future: 'ES' | 'NQ', tolerance_ticks, rearm_ticks, prov: false (only when left out) }`.
  `index_levels.AlertLines` keeps, for each future an enabled one watches, the latest day of `answer(m, fut, 1, None,
  now)` (its lines and basis kind), asked again at that answer's `poll_ms` (5 s at least, as `ixRequest`), at once on
  `levels_changed`, from `Market.start`'s loop (a look each second). `AlertEngine._check_lvidx` takes `lines(fut, prov)`
  and checks each line as `_check_levels` does a level (its state by name, its wait by its price; a line whose price
  moved since its state was set takes a first look: `ix_at`), its ticks the future's (`alert_tick`). The dialog:
  `ixDlgSync` (the condition's name, the provisional lines' box from the chart's copy), `al-ix-row`, `dlgBody`'s
  `future` and `prov`; `describe`.
- **Tests**: `tests/test_index_levels.py` (the basis rule and its minutes, ES's source and a roll, provisional and the
  switch, history, Thanksgiving and the half day, 5-minute bars, replay, the reasons, the arithmetic, the route; the
  chart's side in node), `tests/test_index_levels_alerts.py` (the alerts: the provisional lines and the switch at 08:31,
  asked when the chart asks, bar for bar the lines ixBuild draws with the provisional lines on and off, new levels, the
  API and SPX's quotes), `tests/test_index_levels_page.py` (the page in Chrome: put on, the switch with no reload,
  hover, data window, the saved picture (its lines, not its legend row), the dialog and a reload, an alert from its
  legend row, a layout).
