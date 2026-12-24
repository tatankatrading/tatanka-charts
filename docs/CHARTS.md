# Charts

Chart types, controls, studies, drawings, replay, footprint, big trades and your fills.

## Charts

Timeframes: the dropdown next to the symbol lists seconds, minutes, hours (1-12), days (1D, 2D, 3D), weeks (1W, 2W),
months (1M, 3M, 6M, 12M), ticks (trades per bar), volume (contracts per bar), range (ticks high to low) and Renko
(brick size in ticks). **Custom** makes any size (e.g. 15 seconds, 7 minutes, 2 days, 750 ticks); it is kept in a
Custom group (right-click one, or long-press it on a phone, to remove it). Star a timeframe to pin it to the toolbar; favorites are remembered per device.
Short codes: `15s` `5m` `4h` `1D` `2D` `1W` `3M` `2000t` `5000v` `16r`. Seconds bars are built from stored trades, so
they reach back as far as those do (their VWAP still counts from the session's open). Several days, weeks or months group
whole sessions from a fixed start, so a 2D bar is the same two sessions on every device. A day is one 17:00-16:00 CT session, a week the sessions of one
Monday-Friday trade week, a month those whose trade date falls in it; they are built from stored 1-minute bars
(1D opens with 400 days, 1W with 5 years, 1M with 20 years), so they reach as far back as your backfill or import does. All times are CT. Time bars align to the 17:00 CT
Globex open; tick, volume and range bars restart at each session open. Range bars close at the range limit
and the next bar opens one tick beyond; gaps are filled with zero-volume bars.

**Older history**, as TradingView's: a chart opens with its last 3000 bars (`CHART_MAX_BARS`); scroll or zoom out to
its first bar and the bars before it load, on and on, as far back as the stored history goes (up to 60,000 bars on a
chart; a longer timeframe reaches further). **Go to date** and a journal trade load back to their date too. They are
built as the chart's own bars: minute, hour, day, week and month bars from the stored 1-minute bars, exactly; seconds
and tick bars from stored trades, stopping where those do; volume, range and Renko bars from stored trades, and for a
session without its trades stored (history filled in from NinjaTrader is 1-minute bars), from its 1-minute bars
(each minute's open, high, low and close as prints of its volume: close to what the trades would make, not the same;
a note says so once). Past the stored minutes, the NinjaTrader add-on (20+) is asked for older ones ("loading older
bars from NinjaTrader…"), so a minute-or-longer, volume, range or Renko chart keeps going as far back as your data
provider's history does, and each future's last year is filled in the background once NinjaTrader connects
([NINJATRADER.md](NINJATRADER.md#the-ninjatrader-feed), Older history). The indicators, VWAP, HTF EMA, Daily SMA and your fills run over the older bars too; the
volume profiles, TPO, Gap Analysis and the AMT Toolkit keep their own history settings (Gap Analysis on a second chart
runs over the chart's bars, so older gaps come with older bars). "All the stored history is
loaded" says when there is no more (or "that's as far back as NinjaTrader's history goes"; while NinjaTrader isn't
answering, that it didn't send older history: the chart asks again when it does). A reconnect, a history reload or
another tab and back loads back to the older bars you were on. API: `GET /api/older?symbol=ES&spec=30m&before=<first bar's ms>&count=1000&rth=false`
(`count` 1-5000; `have`: for tick, volume, range and Renko bars, how many of the chart's first bars open on `before`'s
millisecond, so the ones before them on it come too. `bars`, oldest first; `more`; `next`: with no bars but `more`,
the `before` to ask with next; `approx`: some built from 1-minute bars; `fetching`: NinjaTrader is asked, ask again;
`why`, when there are no more: `stored`, `limit` or `wait`).


**Renko** (`8k` = 8-tick bricks), as NinjaTrader's: bricks with no wicks, another one in the trend's direction a
brick past the last close, a reversal two bricks away (a brick past the last one's open); the last bar is the brick
forming. Built from stored trades (the Databento import), and further back from 1-minute bars (Older history below).

**ETH / RTH** (the button by the timeframe): all Globex hours, or the instrument's regular hours only (ES/NQ 08:30-15:00,
CL 08:00-13:30, GC 07:20-12:30 CT), with time bars counted from the RTH open, as a NinjaTrader chart on an RTH
trading-hours template. Per chart. The Tatanka TPO Profile, Gap Analysis, HTF EMA and Daily SMA x4 run on the same
regular-hours bars there, as NinjaTrader runs them on that template ([INDICATORS.md](INDICATORS.md)).

**The top row** (beside the timeframe and ETH): the last price and its change from the previous close (a future's from
its settlement). For a **US stock or ETF outside regular hours** it shows two parts, as TradingView's symbol header:

- **At close 335.46 -1.20 -0.36%**: the last regular session's close (15:00 CT, 12:00 CT on a half day) and that
  session's change.
- **After hours 304.45 -31.01 -9.24% (17:41 CT)**: the last trade since the close, its move from the close and when it
  traded. From 03:00 CT on the next trading day a trade is **Pre-market**, measured from the same close. With no trade
  since the close, At close alone.

It reads the same on an ETH or an RTH chart (the chart's bars follow the ETH/RTH button; the top row does not). In
the regular session (08:30 CT to the close), and for futures, indices, currencies, crypto and formulas, the top row
is as before. On a laptop screen (up to 1366 wide) the two parts are two short lines, so the header keeps its rows; on
a phone it is compact: `close 335.46 -0.36%` over `post 304.45 -9.24%`; hold the pointer over it on a PC for the whole
line. The watchlist has the same as columns ([WATCHLIST.md](WATCHLIST.md), Pre-market and after hours).

**Heikin Ashi** (⚙ → Bars): NinjaTrader's formula on the instrument's tick, drawn from the real bars; the price axis
shows the real last price and every study still uses the real bars.

**Treasury futures in 32nds** (ZT, ZF, ZN, TN, ZB, UB), as CME, NinjaTrader and TradingView quote them: ZB 115'16 =
115 + 16/32, ZN 110'165 = 110 + 16.5/32, ZF 108'162 = 16.25/32, ZT 104'057 = 5.75/32 (the last digit is eighths of a
32nd). The price axis, the labels, the watchlist and alert messages show them that way; a price box (an alert, a
drawing's points, the If/Then block, Level Lines' range and levels on the Plan tab, Paste levels) takes 110'165,
110'16.5 or 110.515625.

**Workspaces and layouts** (**▦** in the toolbar), as TradingView's saved layouts:

- **Layout**: 1 chart, 2 side by side or stacked, 1 large and 2 small (the large one left or right), 3 side by side,
  2 × 2 or 3 × 2. Each chart has its own bar (symbol, timeframe, studies, drawing, replay, alert, settings) and its
  own studies and settings; a new chart starts as a copy of the first. The chart last clicked has a gold edge: the watchlist, the Plan tab and alerts
  from the watchlist act on it. A phone shows the first chart of the layout.
- **Link the charts**: Symbol (a new symbol on one goes to all), Timeframe, Crosshair (on by default: the crosshair
  moves on every chart at the same moment).
- **Workspaces**: the layout, every chart's symbol, timeframe, tabs, studies and settings, the links and the panel.
  Saved on the server, so every device can open them: Save, Save as new, Rename, Delete, and switch by clicking one.
  The open workspace saves itself a couple of seconds after a change (untick "Save changes automatically" to stop
  that). A device opening the app for the first time opens the first workspace; when another device changes the open
  one, ▦ shows a dot and clicking it loads the newer one. Indicator settings, alerts, drawings, watchlists and the
  Plan tab's levels are on the server already, the same everywhere.

**Chart tabs** (the strip under the toolbar), as on a NinjaTrader chart window: each tab is a symbol and a
timeframe. **+** opens a new tab and the symbol search (Esc keeps the copied symbol); change its symbol or timeframe
and the tab follows. As TradingView's tabs:

- **Rename:** double-click it (or F2): Enter keeps the name, Esc cancels, an empty name goes back to symbol and
  timeframe. A named tab shows its name with the symbol and timeframe small beside it.
- **Move:** drag it along the strip (mouse), or Shift+← → on a focused tab, or **Move left / right** in its menu.
- **Menu:** right-click (a long press on a phone): Rename, Duplicate, Move left / right, Close, Close other tabs,
  Close tabs to the right.
- **Close:** **Close** in its menu (right-click, or a long press on a phone), a middle click, or Del on a focused tab.
  No ✕ on the tab, so a tap or click can't close one by mistake. The same goes everywhere: removing or deleting a
  watchlist symbol, a study, an indicator, a template, an alert, a drawing in the object tree, a custom timeframe or a
  signed-in device is in its right-click menu (a long press on a phone: hold still; a scroll doesn't count). The ✕
  left are the ones that only close a panel.

- **Indicators per tab:** each tab has its own studies, indicators, layer order, hidden studies and study settings (the
  AMT Toolkit's included), so a Yearly tab can run the AAVP on 1D while a Monthly tab runs a monthly PVP on 4h.
  Settings… on a tab edits that tab's settings only; nothing reaches another tab or chart unless you press **Apply
  to all charts** in the Indicators dialog. Right-click a tab → untick **Own indicators** to link it to its chart's
  shared set instead (⛓ on the tab): that chart's linked tabs show and edit the same indicators and settings. On a
  layout of several charts, Studies ▾ and the Indicators dialog edit the chart last clicked (the dialog says which).
  A new tab starts as a copy of the one it came from; tabs from before each started with their own copy of what they
  showed.
- **Drawings** are the symbol's: every tab of ES shows the ES lines. To keep one to a tab, tick **This tab only** in
  its settings bar; right-click a tab → **New drawings on this tab only** makes that the default there. The object
  tree lists other tabs' drawings at the bottom (⇄ shares one with every tab).
- **Chart settings per tab:** the ⚙ chart settings, price bars on/off, RTH/ETH, log/%, the footprint's settings and
  the AMT dashboard folded or not (see ⚙ Chart settings below).
- **View per tab**, as TradingView: each tab comes back zoomed and scrolled where you left it, with its price scale
  as it was (Auto, a range you dragged to, or 🔒 locked). Scrolled back in time, it returns to the same bars; at the
  latest bars, it stays on the latest. Also after the app reopens, a reconnect or a history fill (these used to jump
  to the latest bars). Kept on each device (a phone shows fewer bars than a desktop), not in the workspace.
  Replay always starts and ends on the latest bars.

Tabs are remembered per chart and saved in the workspace.

## Chart controls

- **Clock**, as TradingView's: left of % log auto at the end of the time axis, to the second, in the chart's time zone
  (on a phone without the zone, to fit).
- **News countdown**, left of the clock: the next release the Calendar shows (its impact and currency filters) within
  the hour, e.g. "CPI m/m in 12:41", red in its last 2 minutes, "now" for a minute after. Tap it for the Calendar.
  **Countdown on the chart** in the Calendar tab turns it off.
- **Go to date** (**Alt+G**, the calendar button among − + ‹ › ⟲, or the chart's right-click / long-press menu):
  a date and time on the chosen time zone's clock (on D/W/M charts a trade date, as their axis shows them); the chart
  centres there at the zoom you have, with the crosshair on that bar. Before the bars loaded, the older ones load back
  to it first (Older history above), as far as the stored history goes.
- **Compare** (**⊕ Compare** in the header, right of + Alert; ⊕ on a phone; or the chart's right-click / long-press menu > **Compare
  symbol…**): the symbol search opens; pick up to three other symbols (ES, RTY, YM, AAPL, DXY, …) and each becomes a
  colored % line over the chart, as TradingView's Compare. The price scale switches to %, so
  every line starts at 0% at the left edge of the view; the legend shows each one's change to the bar under the
  crosshair, and **×** removes it (the last one gone, the scale goes back to what it was). Live futures update
  live; free-data symbols every 30 s (D, W and M charts every 2 minutes), also after their source didn't answer once.
  A symbol that can't be had at this timeframe (a stock on 30 s) is said once. Each line takes its symbol's close as
  of each of the chart's bars, so a stock over a 24-hour future runs flat while its market is closed instead of
  adding gaps. Scrolled back (Older history), the lines load back with the chart. Kept per chart tab. Time charts.
- **Data window** (⚙ Chart settings, or the chart's menu): under the legend, the bar under the crosshair (else the
  latest): open, high, low, close, change from the bar before, range, volume and delta, each VWAP's and anchored VWAP's
  value and bands, and each Tatanka volume profile's POC, VAH and VAL there (INDICATORS.md), then the standard
  indicators pane by pane as the chart shows them, from the top (the price pane's where the price pane is; a thin rule
  before each other pane), each with its name and value, then its other lines by name (MACD's Signal and Histogram),
  each in its line's color. A hidden one is left out. With the AMT Toolkit's table in the top right corner it wraps
  before the table.
- **Time zone**: click (tap) the clock. **Local** (this device's zone, the default), **Exchange** (the chart's own
  exchange: Chicago for the futures, New York for US stocks, UTC for crypto, the exchange's zone for other markets),
  UTC or a city. Saved in the workspace, so every device and chart follows it (**Local** is still each device's own). Every time shown follows it: the time axis (the date at that zone's midnight), crosshair, clock,
  **Calendar**, **alerts** (expiration dates, entered and shown; the fired-alert log), tape, journal, bar replay
  (its date box too), drawings (vertical line labels, the object tree), the watchlist's quote times,
  levels and If/Then timestamps, screenshots, and Connections (devices, backups, check report). Session hints
  (17:00 open, RTH hours) are shown converted.
  Stays in exchange time (CT), on purpose: indicator session **settings** (AMT, TPO, Gap, profiles: entered as
  NinjaTrader's), an anchored VWAP's anchor (typed and named in CT), D/W/M bars (labelled by trade date), the "as of" date of daily series, and phone/Discord alert
  texts (written by the server; they carry no clock times).
- **Price tags** on the axis from drawn lines, alert lines and the studies (AAVP/PVP/session profile, AMT, TPO
  Profile) stack instead of covering each other: tags that would overlap are spread evenly around their prices, in
  price order.
- **Price axis** (corner under it, as TradingView's): **%** percent scale (from the first bar in view), **log**,
  **auto** (fits the data on screen; with the last bar on screen and price near the bars' low or high, it adds room
  on that side so price sits about a fifth of the way in, and none once price is back toward the middle; the room
  follows the bars' range, not each tick), **🔒** lock price to bar ratio (zooming keeps the chart's proportions, so a 45°
  move stays 45°). What is on shows blue. % and log are each other's opposite; dragging the price axis turns auto off,
  and a double-click (double-tap) on the axis or **auto** turns it back on; the lock needs a regular scale and turns
  auto off, and unlocking leaves the view where it is. % and log are kept per chart.
- **🔒 locked** (price to bar ratio): drag up or down on the price axis with one finger (or the mouse, or the wheel
  over it) to zoom in or out; drag left or right on the time axis to zoom time. Both keep the proportions, so the chart
  never needs a pinch. A double-tap (double-click) on the price axis unlocks and fits the data again. On a phone the
  time axis also zooms with one finger when not locked.
- **Moving the chart up or down** (TradingView's): with auto on, a mouse drag that goes clearly up or down moves the
  chart and turns auto off; a sideways drag's wobble doesn't. A finger never turns auto off (on a phone nearly every
  pan goes a little up or down): with auto on it moves the chart sideways only. To move the prices with a finger, turn
  **auto** off first (or drag the price axis). With auto off the chart moves freely; the price range stays where you
  put it while you scroll or new bars come. A new symbol or timeframe fits itself again (auto on), so a fixed range from another market
  never leaves the chart empty.
- **Time axis**: hover the chart for − + ‹ › ⟲ (zoom out/in around the latest bar, scroll, reset the view). **»**
  appears when the latest bar is out of view and jumps back to it. Wheel and drag work as before. Zoomed in, bars stop
  at 30 px apart (160 with the footprint on, for its numbers).
- **Price axis menu**: right-click the price axis for Auto, Lock price to bar ratio, Scale price chart only, and
  Regular / Percent / Logarithmic. The **mouse wheel over the price axis** scales the prices (auto goes off; a
  double-click on the axis brings it back).
- **Chart menu**: right-click the chart: alerts and a line at that price, copy the price, reset the view, save the
  picture or the data ([Save data (CSV)](#save-data-csv)), hide or show drawings, Studies…, Chart settings…, Keyboard
  shortcuts.
- **Keys** (not while typing in a box; **?** lists them all): ← → scroll, ↑ ↓ or + − zoom, Home/End, **Alt+R** reset
  view, **Alt+S** picture, **Alt+Shift+S** save data (CSV), **Alt+A** alert, **/** find an indicator, **Shift+drag** measure. Type a timeframe or a symbol
  anywhere (`5` = 5m, `4h`, `D`, `W`, `M` = month, `2000t`, `NQ`) and press Enter to switch. With the focus on an
  indicator pane's header (Tab to it), **Shift+↑** and **Shift+↓** move its pane up or down; on a study's row in the
  legend (Tab to it), the price pane.
- **Legend** (top left), as TradingView's: the symbol and timeframe; no open/high/low/close line, so it stays one short
  line and the AMT table sits close under it; then a row per study on the chart with its values at the crosshair. Hover
  a row (tap it on a phone, or Tab to it) for the **eye**, **⚙** its settings and **⋯** its menu; double-click a row for
  its settings; right-click it (long-press on a phone) for Settings, Hide and **Remove from the chart** (an indicator's
  also has **Add alert…**). The eye hides a study without removing it: its row stays (dimmed, struck through) with its
  settings, and it draws and computes nothing until the eye shows it again (remembered per chart). **▴** folds the rows
  away (**▾ N studies** brings them back); folded by default on a phone.
- **An indicator in a pane of its own** (RSI, MACD, Stochastics, ADX...) has the same row at the top left of its
  pane, as TradingView's: its name and values, and on hover (a tap on a phone, or Tab to it) an **eye** to hide it and
  show it again, **⚙** its settings and **⋯** for Settings, Hide, Add alert…, moving it or its pane (below) and Remove
  from the chart (also a right-click or a long press on the row). Its pane stays while it is hidden. Each button is
  reached with Tab and pressed with Enter; the menu opened with Enter takes the focus (↑ ↓ between its items, Enter
  picks one, Esc closes it). A standard indicator on the price pane (EMA, Bollinger...) has a **⋯** in its legend row
  too.
- **Indicator panes**, as TradingView's (its "Move to" and "Pin to scale"). From an indicator's **⋯**:
  - **Move pane up**, **Move pane down** (also **Shift+↑** and **Shift+↓** on its header): its pane changes places
    with the one above or below; the first pane under the price pane goes above it, the last one above it goes back
    below. A pane above the price pane works as any other; the legend, the AMT dashboard, the + and the price scale's
    controls stay with the price pane.
  - **Maximize pane**: its pane fills the chart; the others shrink to a sliver, and the price pane's legend and
    controls hide with it. **Restore pane** (on its header, and in the menu) gives every pane its height back.
  - **Collapse pane**: its pane shrinks to its header row (its name and values, still moving with every trade; its
    lines not drawn). **Expand pane** on the header (or in the menu) gives it its height back.
  - **Move to pane above** and **Move to pane below** (each says what is in that pane), and **Merge into pane with
    …** for the panes further away (and across the price pane): the indicator joins that pane, its header under the
    others'. **Move to new pane above** and **below** take one out of a shared pane into a pane of its own right above
    or under it.
  - **Move to price pane, own scale** or **price scale**: the indicator draws over the bars, its row in the legend with
    the price pane's studies. On its **own scale** it fills the price pane by its own values (RSI's 70 and 30 where they
    would be in its own pane), and its values stay off the price axis (an ATR of 5.00 among the ES prices would read as
    a price): they are in its legend row. On the **price scale** it shares the prices' scale (RSI's 0 to 100 beside ES
    at 6800 flattens the bars, as TradingView's Pin to right scale does, unless **Scale price chart only** is on). Its
    legend **⋯** switches between the two (**On its own scale**, **On the price scale**) and has **Move to new pane
    above** and **below** (a pane right above or under the price pane), **Merge into pane with …** and the price pane's
    own moves (below). An average (EMA, SMA, Bollinger...) can go into a pane of its own the same way, and back onto the
    price with **Move to price pane, price scale**. Volume MA's price-pane scale is the volume bars'.
  - **Two or more in one pane**: each keeps its own levels and fill (RSI's 70, 50, 30 and Stochastics' 80, 50, 20)
    and its own scale. The one the pane was made for has the pane's price axis; each one that joined it is scaled by
    its own values with no axis of its own (its values are in its header; its last values show on the axis only
    when it has the same fixed range as the axis, as Stochastics beside RSI). So RSI and Stochastics, both 0 to 100,
    line up exactly, and MACD beside RSI fills the pane as it would
    alone instead of squashing to a line at 0 (TradingView puts a merged indicator on the same scale unless you pin
    it to a new one; here each gets its own, so nothing is flattened).
  - **Pane height**: drag the line between two panes. The heights are kept, so changing an indicator's settings or
    reloading no longer resets them.
  - **The price pane** (the ⋯ of a Tatanka study's legend row, the AMT Toolkit, Level Lines, TPO, a VWAP and the rest,
    or of an indicator on the price pane, and their right-click menu): **Move pane up** and **Move pane down** (also
    **Shift+↑** and **Shift+↓** on the row: Tab reaches the legend's rows, Enter opens a row's menu) take the price pane
    past the indicator pane above or below it; **Maximize pane** gives it the chart (**Restore pane** beside the
    legend's first line). These studies draw on the bars at their prices, so they stay on the price pane: they have no
    Move to, Merge or Collapse.
  - Removing an indicator from a shared pane leaves the others in it; removing the last one removes the pane.
  - All of this is each chart's own (each tab, each chart of a layout), kept with the indicator in the workspace, on
    every device. **Apply to all charts** gives the settings, not the place: each chart keeps its own panes. A chart
    saved before these controls draws exactly as it did.
- **Measure**: Shift+drag on the chart, or the ruler in ✎ Draw (drag, or tap two points on a phone): the move in
  points, ticks and dollars per contract, the %, the bars and time between, and the volume. The next click clears it.
- **Bar close countdown** under the last price on time bars (to the bar's end, or the day's close: 16:00 CT, the RTH
  end on an RTH chart, CME's halt or early close on a holiday; 2D, 3D, weekly and monthly bars to the close of their
  last session, a holiday halt's short session being the next bar's).
- **⚙ Chart settings** (per tab: each chart tab keeps its own, so two ES tabs can differ; saved in the workspace;
  also **Chart settings ⚙** at the bottom of Studies ▾). A new or duplicated tab starts with the open tab's; the
  log/% price scale mode is per tab too. The settings:
  - **Bars:** candles, hollow candles, OHLC bars, a close line or Heikin Ashi; up/down/doji colors; volume.
  - **Session:** ETH (all Globex hours) or RTH (regular hours only), the same as the **ETH/RTH** chip in the header.
  - **Look:** themes (NinjaTrader, Black, Navy) set background, grid and text together; or pick each color
    (background, grid, axis text, crosshair); grid off, both, horizontal only or vertical only; axis text size;
    a faint symbol and timeframe watermark; **Price bars in front of studies** (on by default, see Layer order).
  - **Price scale:** scale on price only (studies never stretch it); last price line, in the bar's color or one you
    pick, solid, dotted, dashed or long dash, 1-4 px, 10-100% opacity; bar close countdown.
  - **Price bars** (this tab only): off hides the candles or bars, for analysis; studies, drawings, volume and
    the last price stay. Also the eye on the legend's first line, or right-click → Hide price bars. Not copied by
    Apply to all charts (nor RTH/ETH or the scale mode).
  - **Chart:** session-break lines at each 17:00 CT open (zoomed far out, one a week instead; none when even those
    would crowd the chart; also right-click → Hide session breaks); crosshair free or magnet (snaps to
    open/high/low/close); right margin. **Reset chart settings** puts all of it back.
  - **Right margin**, the empty space right of the latest bar: in **bars** (6 by default) or in **% of width** (0-90%
    of the price pane; 50 puts the latest bar in the middle). In bars, the latest bar moves when you zoom. In % of
    width it stays at its place while the chart follows the latest bars: on a new symbol or timeframe, Reset view and
    **»** (or End), as new bars come, after every zoom (wheel, pinch, + −, dragging the time axis) and a resize (the
    sidebar, a phone turned), in replay and on each chart of a layout. Reset view and a new chart show 163 bars across,
    the latest at its place. Scrolled back in time, the chart stays where you put it; **»** brings it back. The AMT
    Toolkit, If/Then and Daily SMA labels still get the room they need when that is more. Saved per tab with the other
    chart settings, and part of Apply to all charts and chart templates.
  - **Apply to all charts** (bottom of the menu): these settings on every tab of every chart: each chart of the
    layout, every chart position of the workspace, and every other saved workspace.
  - **◑ Chart templates ▾** (bottom of the menu): **Save these settings as…** keeps the look (bars, colors, grid, text,
    price line, scale, margin) under a name; click a name to apply it; right-click it (long-press) to delete it. Studies are not part of it.
- **📷**: **Save picture** (Alt+S), a PNG of the chart with its legend's first line (symbol, timeframe, the bar's
  prices) and the time, the logo and "Powered by Tatanka Charts" (Connections > Branding turns that line off). The
  panes are as on screen, with each indicator pane's headers where they are (several in one pane, one under the
  other), a hidden one dimmed, and with a pane maximized only that pane's. The price pane's study names (AMT Toolkit,
  Level Lines, an EMA and the rest, top left) stay on the screen and are left out of the picture, so a post shows the
  chart, not the list of studies; **Save data (CSV)…** (Alt+Shift+S), the bars and lines as a file
  ([below](#save-data-csv)); or **Post to Discord…**, the same picture with a caption you
  type, to the channel set in Connections > **Discord: chart posts** (also in the chart's right-click / long-press
  menu, so it works on the phone). **⛶** full screen (desktop).
- **Touch:** a long press shows the crosshair while the finger is down; lifting it ends it, so the next drag always
  moves the chart. A sideways drag that starts on an alert line pans the chart (up or down moves the alert; a tap
  edits it). The app never zooms as a page (a tap in a number box used to zoom an iPhone's page, which then took
  drags on the chart for itself).
- **On a phone** (upright or turned sideways), the AMT table starts folded to its title, a small tab in the chart's
  top-right corner beside the legend (**Tatanka AMT v1.2.4 ▾**); tap it and the rows drop down from that corner (under the legend only when the
  legend is too wide, e.g. the studies list open), tap again to fold. Settings and other
  dialogs fill the screen below the status bar, so their ✕ and buttons can always be reached.
- **On a phone**, as TradingView's app: one page at a time, with a bar at the bottom: **Chart**, **Watchlist**,
  **Alerts**, **Plan** and **More** (Tape, Journal, Calendar). The watchlist's rows are TradingView's: the symbol over
  its name, the price over its change and change % (with Volume or Ext hours ticked in **⋯**, the volume and a
  stock's pre- or after-hours move on a third line); tap a row for its chart, full screen; long-press for its menu (sort is in **⋯**). The app opens on the chart, not on the page it was left on.
- **⇥** folds the watchlist/alerts panel away; a tab opens it again. Drag the panel's edge to make it wider; a
  double-click on the edge puts it back. Kept per device.

## Save data (CSV)

A chart's bars with the lines its studies draw, a symbol's drawings, the fired alerts and the alert list, each as a CSV
file any spreadsheet or script opens. **📷 > Save data (CSV)…**, the chart's right-click menu, or **Alt+Shift+S**; the
**CSV** button of the drawings list (✎ Draw > ☰) opens it on the drawings, **CSV…** in the Alerts tab on the fired
alerts. On a phone: hold the chart, lift your finger, tap the **+**, then **Save data (CSV)…**. There the file waits for a
tap on **Save file**, or **Share…** (Files, Drive, a message). In a layout each chart saves its own.

**Bars**: all that are loaded (**On the chart**), the ones **In view**, or a range of **Dates** (trade dates, both in).

| Column | |
|---|---|
| Trade date | the session's date: Sunday evening's bars are Monday's, and a holiday halt's short session is the next trading day's, as in the daily bars. So a 5m file added up by trade date gives the 1D bars |
| Time (CT), Time (UTC) | when the bar opened, on both clocks; to the millisecond on tick, volume, range and Renko charts. Empty on a free-data D, W or M chart, whose bars have a date only |
| Open, High, Low, Close | decimals, on the exchange's own (a Treasury is 110.515625, not 110'165). On free data at least six figures of each, so the old prices of a much-split stock stay (0.0416). Always the real bars, on a Heikin Ashi chart too |
| Volume | empty for a ratio, a formula, FRED and EIA |
| Delta | buys at the ask less sells at the bid. **Empty, not 0, where no trade has a side** (1-minute bars a gap fill brought in, and stocks) |
| the lines | one column each, with their names on the chart |

- **The lines** are the values the chart draws, bar for bar, the opening ranges, VWAPs and their bands, HTF EMA, Daily SMA,
  the volume profiles' POC, VAH and VAL, every indicator's lines, a compared symbol and the Heikin Ashi candles in them. A
  cell is empty where the line is not drawn (SuperTrend has a column a side, and one of them on each bar). **Choose** leaves
  a study out (**All** and **None** tick or clear the list). One hidden with its eye is not in the file, and one with no line (the AMT Toolkit, TPO, gaps, a footprint)
  cannot be: the dialog names those.
- **The bar still forming** is the last row, as it was the moment you pressed Save CSV: untick it for closed bars only.
- **Dates before the loaded bars**: with the lines unticked they come from the stored history, in one go, up to
  1,000,000 rows a file (what a spreadsheet's sheet holds). With the lines, the chart itself loads back to the first date, up
  to the 60,000 bars a chart holds, and has the bars it had again once the file is made. A file cut there, or one that starts
  later than you asked, says so and why, with the time where it starts part way into a day, and the dialog stays open with
  it. **Stop** saves nothing, and neither does a server that stops half way: there is never a short file that looks whole.
- **Volume, range and Renko bars of days with no trades stored** are built from 1-minute bars, close to the real ones but not
  the same. The dialog says so when a file has some, whether the chart had loaded them or the server sent them.
- **Contract rolls**: prices are as traded, not adjusted, so a file over a roll steps by the spread, as the chart does.
- In a bar replay a file ends at the replay clock.
- **Interactive Brokers data** may be saved: the file is for your own use, on your own devices, and Share… is off.

Names say what is in them: `ES_5m_2026-12-01_2026-12-22.csv`, `ES_5m_RTH_...`, `VIXM-VIXY_1D_...` (a monthly chart is `1mo`:
Windows takes `1m` and `1M` for one name).

**Drawings**: one row each (type, text, up to three points with price and time, color, extensions, its alert, hidden, locked,
on this tab only) or one row a point. A price is written only where it is a level you set: empty for a vertical line, a date
range and a range volume profile. A long or short position's three points are entry, target and stop.

**Alert log**: every fired alert the app keeps (the newest 10,000), or a range of dates, of all symbols or this one, with its
message and where it was sent; the dialog counts them first. **Alerts**: the list of the Alerts tab, each with its condition, trigger, state and settings.

For a script: `GET /api/export/bars?symbol=ES&spec=5m&start=<ms>&before=<ms>` streams stored bars as lines of JSON, the newest
first (its last line has `"end": true`; without it the answer is not whole), `GET /api/export/info?symbol=ES` says how far
back they go, and `GET /api/export/alert-events` has the alert log (`count=1`: only how many, and when the first and last
fired). Files made at the same time take turns on the server.


## Studies

**Studies ▾** lists every study, one row each:

- **Search indicators** at the top: type part of a name (`vwap`, `profile`, `ema`); **Enter** turns the first one on
  and opens its settings.
- **On this chart** first, then the rest by group (Tatanka, Price and levels, Volume, Indicators). The box turns a
  study on or off; clicking its name opens its settings (the others stay folded).
- Defaults are the NinjaTrader chart set: Tatanka AMT Toolkit (with its dashboard), If/Then Bias Table, Level Lines,
  Gap Analysis, HTF EMA, the price line and your fills. Everything else starts off. **NinjaTrader chart** (Indicator
  templates, bottom of the menu) puts it back to exactly that; **All Tatanka settings…** opens the NinjaTrader-style dialog.
- **Layer order:** under **On this chart**, the list is the drawing order, front first, with a **Price bars** row.
  Drag a row's **⋮⋮** (mouse or finger; or click it and use ↑ ↓) to move a study in front of or behind the others
  and the bars. Two limits from the chart library: behind the bars, line studies (VWAP, EMA, SMA, HTF EMA) always
  draw in front of the shaded ones (profiles, AMT, TPO...); in front of the bars, a shaded study can't sit between
  two line studies. A move that breaks one snaps to where it actually draws, and says so. Drawings and alert lines
  always draw in front of everything. The price line, daily levels, volume and footprint go with the bars.
  **Price bars in front of studies** (⚙ Chart, on by default): the candles draw over every study, whatever this order
  (volume profiles, AMT and TPO shading, levels and lines behind them); your fills and big-trade bubbles stay on top.
  Untick it to put a study in front of the bars. While it is on, moving a study changes only its place among the
  studies, and the Price bars row stays where you put it, for when it is unticked.
- **Several of one** (HTF EMA, Level Lines, Auto Anchored, Periodic and Session Volume Profile), as NinjaTrader adds
  an indicator twice: open its row and press **+ Add another** (up to 4 of each). The new one starts from the first
  one's settings on this chart and opens its Settings, so you can set it apart (a 60 and a 240 minute HTF EMA, a Weekly
  and a Monthly PVP, a Year and a Quarter AAVP, Level Lines 2 with lines for this chart only). Each is its own row (**Periodic Volume Profile 2**), legend row, layer and entry in
  the Tatanka settings dialog. Its settings are this chart's only (no Apply to all charts: other charts don't have it).
  Unticking it, **Remove** in its row, or Remove from the chart in the legend takes it off with its settings; the first
  one only switches off. Indicator templates keep how many are on, not their settings.
- Remembered per chart and saved in the workspace.
- **fx Indicator templates ▾** (bottom of the menu): **Save these indicators as…** keeps which studies and indicators
  are on and their layer order under a name; click a name to apply it to any chart (the symbol, timeframe, drawings
  and chart look stay); right-click (long-press) to delete one. **NinjaTrader chart** is built in. The chart's look is a separate **◑ chart
  template** (⚙ Chart). Chart templates saved before the two were split became one of each, with the same name.
- **Presets:** in the Tatanka settings dialog, **Presets ▾** saves that indicator's settings under a name and loads
  them back (NinjaTrader's "Save as template"); Apply or OK uses what was loaded. Only the chart's own: the settings
  charts share (the AMT Toolkit's alert settings and Gap Analysis' alert switches, the same on every chart of the
  symbol; the levels file, the same on every chart) are not saved in one and stay as they are when one loads.
- All three are saved on the server: every device has them.
- **Naming one** (any template or preset, drawings' too): the name box lists the saved ones (**▾** shows them all) and
  narrows as you type; ↑/↓ then Enter or Tab, or a tap, takes one. A name that is saved already turns **Save** into
  **Replace**, so that's the one question.

What each one is:

- **Daily levels**: the symbol's daily levels (the Plan tab's: the levels file or link, else the pasted line;
  [INDICATORS.md](INDICATORS.md)) as plain lines, P, R1... and S1..., captioned with whose they are and their date
  (a micro draws its parent's). The AMT Toolkit draws the same levels with zones, so the plain lines hide while it is
  on. Level alerts (**Create alert…** > Daily levels) watch them.
- **ES levels on SPX** (an SPX chart; NQ levels on an NDX chart): the same ES levels drawn on SPX, each day with its own
  levels and its own basis, ES minus SPX at 08:31 CT (the close of each one's 08:30 one-minute bar, not SPX's first
  print, often stale), fixed for the day, so each SPX line is flat: the ES level minus that day's basis. Before 08:31,
  provisional lines (dashed) from the session before's close. The legend says the basis and its sources; hovering a
  line shows its SPX value and ES level. **Add alert…** in its legend row: SPX touching a line, checked on the server
  on SPX's quotes against the lines as drawn, the switch at 08:31 included ([INDICATORS.md](INDICATORS.md#es-levels-on-spx)).
- **Opening range and session levels** ([INDICATORS.md](INDICATORS.md#opening-range-and-session-levels)): opening range
  windows (5, 15, 30, 60 minutes or any, several at once) from the RTH open (each instrument's own: ES and NQ 08:30 CT,
  CL 08:00, GC 07:20), the 17:00 CT Globex open, London's open or a time, each a box and its high, low and mid (and extensions, a
  multiple of the range above and below) from its end to the session's close; and the session's high, low, open and
  mid (moving with each new high or low), the RTH open, the prior session's high, low and close (its last trade before
  the RTH close), the prior week's and month's high and low. Each line on or off with its color, width, style and label.
  Worked out from 1-minute bars, so every timeframe and bar type (tick, volume, range, Renko) draws the same levels;
  holidays and half days from the exchange calendar. Today only, or the last N days. Up to 4 on a chart, each with its
  own settings; alerts on any of its lines. A window can have a name and can last up to London's open or the RTH open or
  close. Two sets are ready made, right for each symbol's own hours: **Asia, London, New York**, and the **Overnight high and
  low**. Search for "london" or "overnight" and tick it, or press its button in this row's panel.
- **VWAP**, as TradingView's VWAP and NinjaTrader's Order Flow VWAP ([INDICATORS.md](INDICATORS.md#vwap-session-rth-week-month-quarter-year)):
  **VWAP (session)** (starts over at the 17:00 CT open; on an RTH chart too, the night's trades in it) and **VWAP
  (RTH)** (ES/NQ 08:30-15:00, CL 08:00-13:30, GC 07:20-12:30 CT, set in `config/instruments.json`). Open the row for
  its **Anchor period** (Session, RTH, Week, Month, Quarter, Year), **Settings…** and **+ Add another**: a weekly,
  monthly, quarterly or yearly VWAP beside them, up to 8 on a chart. A week starts at the Sunday 17:00 CT open, a
  month, quarter or year at the 17:00 CT open of its first session (the evening before its first trading day). Each
  has its own settings on this chart, as TradingView's Inputs and Style: standard deviation or percentage bands,
  three bands each on or off with any multiplier (0.5, 1.5...), each line's color, opacity, width and style, fills
  between the band pairs, prices on the price scale. **Apply to all charts** in its settings gives them to the VWAP of
  the same period in the same place on every chart (each chart's weekly VWAP, from a weekly one). Computed on the
  server from every trade, so alerts can watch any of them and their bands; history rebuilt from stored 1-minute bars
  uses each bar's typical price. Its legend row is in its line's color, with each band's value that is on.
- **Anchored VWAP**, as TradingView's ([INDICATORS.md](INDICATORS.md#anchored-vwap)): several on a chart, each this
  chart's own for its symbol (not every chart of the symbol, as before). Tap a bar, pick a quick anchor (this
  session's or the RTH open, the prior session's high or low bar, the week, month, quarter or year, the high or low in
  view) or type a time in CT; drag its ▲ to move it. Source, standard deviation or percentage bands (three), and each
  line's and fill's look. On a longer timeframe it starts at the bar that holds the anchor (on an RTH chart, the next
  day's for one after the RTH close). Computed from the chart's bars. An anchor before the bars loaded loads the older
  bars back to it, up to the 60,000 bars a chart holds. When those can't reach it (a daily chart's anchor 3 months
  back, on a 1-minute chart) or the stored history ends first, it starts at the first bar and its settings say so, and
  that timeframe doesn't load back for it again until the page is reloaded. Minute and longer charts work this out
  before loading anything.
- **Volume profile (right edge)**: against the price axis, facing left: the visible bars (on an RTH chart, their
  regular hours only), or a composite of the last 5 or 20 sessions. Ranges up to 3 days use every trade; longer ones,
  and minutes that only have backfilled 1-minute bars, spread each bar's volume across its high-low range
  (approximate). The session, auto-anchored and periodic profiles are the Tatanka ones (below). The mode it turns
  back on with (visible bars, 5 or 20 days) is this chart's, as the footprint's (Bid × Ask, Delta or Volume).

- **Indicators**, grouped in Studies ▾; tick one, and its row's settings have **+ Add another** (up to 12 on a
  chart). Another copy gets a color of its own, kept with it (removing one never recolors the others), and the next
  setting usual for that indicator (EMA 21, then 9, 50, 200; a Weekly pivot after the Daily; Bollinger at 3
  deviations):
  - **Moving averages**: EMA, SMA, WMA, HMA, VWMA, DEMA, TEMA, SMMA (Wilder's), KAMA (adapts: close to a trend, still in
    chop), and **MA cross** (two averages, the space between them filled by which one is above), on the price.
  - **Bands and channels**: Bollinger Bands, Keltner Channels, Donchian Channels, on the price.
  - **Oscillators**, each in a pane below the chart with TradingView's levels: RSI (Smooth line; 70, 50, 30 with a
    fill between 70 and 30), MACD (line, signal, histogram; a zero line), Stochastics (%K, %D; 80, 50, 20 with a
    fill), Stochastic RSI (0.8, 0.5, 0.2: its scale is 0 to 1, as NinjaTrader's), Williams %R (-20, -50, -80), CCI
    (+100, 0, -100), Momentum and ROC (0). ADX has a level at 25, MFI 80, 50 and 20. An indicator added before these
    levels could be changed keeps the ones it had (RSI 70 and 30, CCI 200 to -200...) until you change them or press
    Reset to defaults in its settings.
  - **Trend and volatility**: ADX with +DI and -DI (pane), ATR (pane), Parabolic SAR (dots), SuperTrend (candle colors:
    the chart's up color in an uptrend, its down color in a downtrend, NinjaTrader's blue and red unless you set your
    own), Ichimoku (conversion, base, lagging line, and the cloud drawn its 26 bars ahead). In panes: **Squeeze** (the TTM
    Squeeze: red dots while the Bollinger Bands are inside the Keltner Channels, and the momentum), **Choppiness**
    (sideways or trending), **Bollinger BandWidth** (how tight the bands are against the last 125 bars), **Aroon**.
  - **Volume**: OBV, MFI (panes), Volume MA (on the volume bars), relative volume at time (this bar's volume against
    the same bar of the last N days, on tick, volume, range and Renko charts the bars opening in the same minute;
    pane, 1 = normal), cumulative delta (below), **Delta** (each bar's buys less sells, from real trades; a bar whose
    buys and sells are not known is left empty), Chaikin Money Flow and Accumulation/Distribution (for charts with no
    delta).
  - **Price and levels**: **ADR levels** (how far an average day runs from its open, and how much of it is used:
    [INDICATORS.md](INDICATORS.md#adr-levels)); **Swings** (swing highs and lows, marked HH, LH, HL, LL, with the last ones as
    levels; Williams fractals) and **ZigZag** (the legs and their size), each marked only once final
    ([the rule](INDICATORS.md#marks-on-past-bars-swings-and-zigzag)); pivot points (PP, R1-R3, S1-S3: **Floor**, **Fibonacci**,
    **Woodie** or **DeMark**, which has PP, R1 and S1) and Camarilla (R1-R4, S1-S4), daily, weekly or monthly from
    the period before's high, low and close (a holiday halt's short session counts toward the next trade date, as on
    the 1D chart: Tuesday's after MLK Day are Friday's), a segment a period with each level's name and price at the
    right (the formula is in its Studies row, or search for "woodie"); the linear regression channel over the last N bars (line and width x the standard deviation from it).
  - **Other**: COT.

  Change a period or the color in its Studies row (where one color can't stand for it, as SuperTrend, Ichimoku,
  ADX, the pivots and COT, a box for each of its colors); right-click its name (long-press) to remove it. The legend
  shows each line's value at the crosshair.

  **All of an indicator's settings**: ⚙ in its legend row or its pane's header, a double-click on the row, Settings…
  in its menu, or ⚙ in its Studies row. It opens the **Indicators** dialog (the Tatanka studies' too) on that copy,
  each copy its own entry, with TradingView's groups:
  - **Inputs**: its periods and other settings, then TradingView's **Source** (close, open, high, low, hl2, hlc3, ohlc4,
    hlcc4) and **moving average types** where TradingView's has them: Bollinger's basis (SMA, EMA, SMMA, WMA, VWMA),
    Keltner's basis (SMA or EMA) and bands style (NinjaTrader's average range, Average True Range, True Range, Range),
    RSI's and CCI's smoothing line (None, SMA, SMA + Bollinger Bands, EMA, SMMA, WMA, VWMA), MACD's oscillator and
    signal (EMA or SMA), ATR's smoothing (RMA, SMA, EMA, WMA). Left as they are, each draws what it drew before
    (NinjaTrader's). Which indicator has which, and how to get TradingView's Keltner or Bollinger exactly:
    [INDICATORS.md](INDICATORS.md#source-and-moving-average-types). An alert from the copy takes them too. At the end,
    TradingView's **Timeframe** (Chart, or a higher one: an RSI 14 of 1-hour bars on a 2-minute chart, named "RSI 14 3 ·
    1h"; **Custom…** to type one, as 45m, 3h or 2D, built as the app's own chart of it; on a stock's or a FRED series'
    chart too, from its source's bars) and **Wait for timeframe closes** (on: the last closed bar's value, a step at the
    bar that ends with it; off: the forming bar's too, as of each bar's close, moving with every trade live). What each
    bar sees, and how it compares with TradingView and NinjaTrader:
    [INDICATORS.md](INDICATORS.md#higher-timeframe-timeframe-and-wait-for-timeframe-closes).
  - **Style**: each line (or histogram, dots, candles) with **Show**, its color, opacity (%), width and line style
    (solid, dashed or dotted). A line left at its default color keeps the indicator's color, or the chart's candle
    colors for those drawn in them (SuperTrend up and down, +DI and -DI, the pivots' R and S levels, MACD's histogram).
    MACD also has **Histogram in four colors**: TradingView's, above and below zero, each rising or falling from the
    bar before.
  - **Levels** (the oscillators): each horizontal level with its value, color, opacity, width, line style and a box to
    show or hide it; **+ Add level** adds one, ✕ removes one.
  - **Fills**: RSI's and the other oscillators' background between the highest and lowest level shown; Bollinger's,
    Keltner's and Donchian's between their upper and lower band; RSI's and CCI's Bollinger Bands (with that
    smoothing); Ichimoku's cloud. Each with a box to show it, its color and opacity.
  - **Price scale**: **Labels on the price scale** (each line's last value on the scale; not for indicators of levels, marks
    or bars around zero, which have none) and **Precision** (decimals, on the scale and in the legend).

  Nothing changes until **Apply** or **OK**. A setting changed from its default is marked; ↺ puts one back, **Reset to
  defaults** all of them (the copy keeps its color). **Presets ▾** saves the settings under a name and loads them into
  any copy of that indicator, on every device; for Keltner, Bollinger, RSI, CCI and Stochastics it starts with
  **TradingView's** own settings (Keltner's: EMA 20 of the close, 2 Average True Ranges of 10), for MACD with the **Awesome
  Oscillator**, for Swings with **Williams fractals**. **Apply to all
  charts** gives them to the same copy on every tab of every chart, layout and workspace (the first RSI on each chart
  takes the first RSI's), leaving a chart without one as it is. Settings are each chart's own, as before. The box beside each name in the dialog's list shows or hides it,
  as the eye does. Formulas are NinjaTrader 8's (its @Indicators source), so the warm-up bars match
  NinjaTrader rather than TradingView; after that the two agree. NinjaTrader has no SuperTrend, Ichimoku or relative
  volume, so those are TradingView's; SMMA's first bars and the regression channel's band follow the usual
  definition. They run in the browser on the chart's own bars, so they work on every bar type, and the forming bar
  updates on every tick. The server runs the same formulas for indicator alerts, and a test checks the two agree.
- **Cumulative delta**: each bar runs from the total before it to the total after it (aggressive buys minus sells),
  restarting at each 17:00 CT session open, or never. Backfilled 1-minute bars have no buy/sell split, so they add 0.
  **Add alert…** in its pane's menu: it crossing a value or its own average ([order flow
  alerts](ALERTS.md#order-flow-alerts)).
- **Headlines** (Price and levels, off at first): a small white mark along the bottom of the chart at the bar when a
  headline came out, a number on it when several fall together. Point at one to read it, a release with its number; click or
  tap it to keep the card open, with all of its headlines and links to the articles, and Esc or a click elsewhere closes
  it. **Key** marks the official releases for this chart's market and the headlines with your words; **About this chart**
  every one the Headlines list has for it. A headline from between two sessions sits on the first bar after it. Not on
  daily and longer charts. The words and sources are the [Headlines list's](WATCHLIST.md#symbol-search-and-free-data).
  A chart picture has the marks, never a headline's text.

## Drawings

**✎ Draw** shows the drawing tools down the chart's left edge (along the bottom on a phone), by group: horizontal line,
horizontal ray, vertical line; trend line, ray, extended line, arrow, parallel channel, pitchfork (with Schiff and
modified Schiff); fib retracement, trend-based fib extension; rectangle, ellipse, path, brush, highlighter;
[range volume profile](#range-volume-profile); long and short position; measure, price range, date range; text,
callout; and **paste levels**. Drawings are saved on the server per symbol, so the phone shows what you drew on the PC (and the other way round), and they keep their
place on every timeframe. Past the bars a seconds, minute or hour chart of a future holds (a point a week back on a 1m
chart, or one placed right of the last bar), a point goes on in trading hours (CME's, less the daily break, weekends
and holidays), so it sits where the bars will put it, a bar that a holiday halt or early close cuts short taking a
whole bar's room as on the chart (CL's 13:00 1h bar at a 13:30 halt); bars that don't fit the hour evenly (2h, 4h,
45m) and other charts go on by the clock.

- **Draw:** pick a tool, then click (horizontal and vertical lines, text, positions), click-click / drag (trend line,
  ray, extended line, arrow, rectangle, ellipse, fib, ranges), or three clicks (channel: the line, then its width; fib
  extension: start, end, retracement; pitchfork: start, then the high and the low). On a phone, tap the points. A bar
  over the chart says how to use the brush, the highlighter, a path and a range volume profile, with **Done** to stop;
  by touch it names the three pitchforks too.
- **Ray / extended line:** a trend line that goes on past its second point, on whichever side that is, or both ways.
  The same settings and alert as a trend line.
- **Pitchfork:** a middle line from the start through the middle of the other two points, and lines beside it at each
  of its **levels** (0.5 and 1 to start with; 1 runs through the two points). **Type** in its bar: Andrews; Schiff (the
  middle line starts halfway up in price); Modified Schiff (halfway in time and in price).
- **Path:** click each point; a **double-click**, **Enter**, **Esc**, a right-click or **Done** ends it and keeps it.
  **Backspace** (or **Undo point**) takes the last point back. Up to 100 points; the arrow at its end is a setting.
- **Brush / highlighter:** press and draw. The tool stays on for more strokes: **Esc** or **Done** stops it, **Ctrl+Z**
  takes back the last one. A stroke moves whole.
- **Callout:** click what it points at, then where the text goes, and type (several lines if you like). The text wraps;
  drag either end on its own, or the box to move both.
- **Long / short position** (TradingView's): click the entry; it starts 20 bars wide with the stop 5 % of the
  visible price range away and the target at 2R. Drag the entry, the target or the stop (the target and stop also
  set its right edge). It shows the target and stop in points, ticks and dollars for **qty** contracts, the risk to
  reward, and, from the entry bar on, whether the target or the stop was hit first (both in one bar counts as the
  stop) or the open P&L.
- **Price range / date range**: a box with the move in points, ticks, % and dollars, or the bars, time and volume.
- **Edit:** click (tap) a drawing to select it; drag it or its end points. A small bar sets color, width and line
  style; **⚙** or a **double-click** on the drawing opens all its settings (a sheet at the bottom on a phone): text,
  text size, fill and opacity, extensions, midline, fib levels (any list, e.g. `0, 0.5, 0.618, 1, 1.618`), reverse,
  price on the axis, the alert, and the **exact price of each point** (type 6905.25 rather than drag; positions:
  entry, target, stop). **Delete** removes it, **Esc** or a right-click on the chart deselects (and drops a drawing
  not finished or a tool picked; the next right-click opens the menu), **Ctrl+Z** undoes and **Ctrl+Y** (or
  Ctrl+Shift+Z) redoes (also ↶ ↷ in ✎ Draw). **⧉** clones it where it is; **Ctrl+C** then **Ctrl+V** pastes a copy, on any symbol
  and in any chart of a layout. **🔒** locks it: it still selects, but can't be moved by mistake.
- **Object tree** (the ☰ in ✎ Draw, or right-click the chart): every drawing on this symbol, newest first, with its
  color, prices and label. Click one to select it (the chart scrolls to it); its eye hides it, its lock stops it
  moving; right-click it (long-press) to delete it (Ctrl+Z brings it back); **Hide all** hides every drawing (and
  lets go of the one selected); a new drawing, or one clicked here, shows them all again.
- **Keys** (TradingView's): **Alt+H** a horizontal line at the pointer's price, **Alt+J** horizontal ray, **Alt+V**
  vertical line, **Alt+T** trend line, **Alt+F** fib retracement, **Alt+Shift+R** rectangle; **Alt+P** range volume
  profile.
- On a computer the drawing tools are a column beside the chart (they cover none of it), in each chart of a layout
  too; on a phone, a row over its bottom. Where the column is tall enough (about 1,100 px: a 1440p monitor) every tool
  has its own button. Where it isn't, and on a phone, there is **one button a group**, showing the group's tool you
  used last (kept on this device): click it for that tool; its corner triangle, a right-click or **→** opens the
  group's list. By touch, tap it for the tool and **tap it again** (or press and hold) for the list.
- **Templates:** the settings panel's **Save this style as…** keeps the tool's style under a name; click a name to
  apply it, right-click (long-press) to delete it. Saved on the server, so every device has them (templates kept in a browser before are
  moved there on its first start). New drawings start with the tool's last style. **Magnet** snaps points to the
  bar's open, high, low or close.
- **Alerts:** lines, rays and trend lines have an **alert** box (cross, above or below) and how often it alerts:
  **once** (the default: it stops after firing), **every time** (at most once a minute), or at most once every 5,
  15, 30 or 60 minutes or a number you type (**every … min**, 1 to 1440); changing it on a line that fired restarts
  the alert. It goes to Discord and the phone like any alert, follows the line when you move it (and re-arms, a wait
  from before included), and goes when the drawing does. A trend
  line alerts at the level the line is drawn at that moment on the chart its alert was switched on from. On a
  seconds, minute or hour chart (ETH) of a future it is straight in that chart's bars, so it moves on only while the
  market trades, not over the 16:00-17:00 CT break, a weekend or a CME holiday (the instrument's holiday group), and
  a bar that a holiday halt or early close cuts short counts whole, as on the chart. On a W chart it runs by the
  clock, as its bars do. On an M chart it runs in that chart's bars, however many days their months have, so it is
  the line the chart draws. An alert switched on from an M chart by an older version kept to the clock instead, which
  drifts from the line by up to about a tenth of how far it is extended when its points are a month apart: switch it
  off and on again there (the Alerts tab's "now" shows the level it alerts at). On a **log** price scale it is
  straight in log price, as the scale draws it (a line through 0 or below stays straight in price). Charts whose bars
  are spaced otherwise draw the line at another slope: tick, volume, range and Renko bars, RTH-only charts, bars that
  don't fit the hour evenly (2h, 4h: their last bar of the day is short) and D bars around holidays; an alert
  switched on there keeps to the minute charts' line. Other charts draw the same line a little elsewhere, and the
  other price scale far elsewhere: flipped to it, the line's ⏰ says which scale its alert keeps to (*log scale*,
  *regular scale*). Switch the alert off and on to keep it to the chart in view; the Alerts tab shows its level
  (now …).
- **Paste levels** (drawings you can move; the Level Lines indicator is on the Plan tab): `7845.75|VAH, 7830|POC, 7810|VAL`, separated by commas, semicolons
  or new lines, label optional; plus an optional range box (top/bottom) with a midline. A range top or bottom that is
  not a price is refused. Pasting again replaces the last pasted set.

### Range volume profile

The volume traded at each price over exactly the bars you pick, with its **POC**, **VAH** and **VAL**. It counts the
trades, as the Session Volume Profile does: over the same time, with 1 tick a row and the same value area percent, the
levels are the same. The Periodic Volume Profile counts 1-minute bars, so its levels can be a few ticks off; set
**Volume from** to **1-minute bars** (and the same rows and percent) and they are the same too.

- **Draw:** the tool or **Alt+P**, then drag across the bars, or click where it starts and where it ends. One bar:
  click it twice (on a D chart, that day's profile). The bar at the top says how many bars it is and how long, then and
  while you drag an edge.
- **Where it ends:** let go on an older bar and it ends with that bar. On the last bar (or right of it) while the
  market trades, it **takes in each new bar until the close**: 15:00 CT for ES when it starts in regular hours, else the
  session's close at 16:00. After the close it ends there: tomorrow's volume never gets in. One that starts in an
  earlier session goes on until you say otherwise, and so does one let go right of the last bar after the close.
- **While it still takes in bars it says so** under its right end: *to now, until 15:00*, or *to now*. **To** in its bar
  changes that: until the regular or the session's close, on with new bars, or ending at the last bar. In all settings
  both ends can be typed.
- **Move it:** a press on one that isn't selected pans the chart, so it is never moved by mistake; **click** it to
  select it, then drag an edge, or a row or a line to move the whole range. It keeps its two times, so on a future, and
  on a stock with Interactive Brokers history, the numbers are the same on every timeframe. On free data they are not:
  what counts there is the chart's own bars that open inside the range, so one from 9:00 to 10:00 drawn on 5m has another
  count on 1h, and on a D chart it says *no bar of this chart opens in this range*.
- **Its levels** run on to where price first came back to them (or to the chart's edge: **Extended lines end**), with
  their price on the axis while they reach it. In all settings, **Line** beside a level draws a horizontal ray there
  (*POC Dec 18*, with the trade date the range starts on), and **Alert** opens an alert at its price. Neither moves
  with the profile afterwards.
- **Settings:** total, up and down, or delta (up and down as the other profiles split them, not the footprint's bid
  and ask); number of rows, or ticks per row; value area percent, and whether it stops before a row that would pass
  that percent or includes it; colors, width, side, behind the bars or in front. With the total, the rows outside the
  value area are grey; split into up and down, or delta, they are dim forms of the two colors inside it. The width is a
  percent of the range. On a narrow range, a day on a D chart for one, the rows run on past its end, up to 70 px at the
  usual 40%, less where the next range is close. The first one takes its rows and value area from your Periodic Volume
  Profile's settings, the next ones the last one's.
- **What it counts:** every trade, and the 1-minute bar of a minute with no trades stored. Over more than 10 sessions
  it counts 1-minute bars (or always, **Volume from**). It says which under a selected profile, with how much volume it
  is, and shows a fainter estimate for the moment the trades take to count. On an RTH chart, and a stock's D, W and M
  charts, regular hours only. A
  stock or index on free data is counted from the chart's own bars (above); a stock with Interactive Brokers history from
  that, and while one is drawn the chart can be posted to your private Discord channels only. One that is over is
  counted again when older history is filled in under it (within about a minute). When the server doesn't answer, it
  says since when its numbers stand still.
- **After a contract roll**, **Shift at roll** (on) moves the old contract's part up by the roll's spread, as the other
  profiles' Shift At Roll, so a range over the roll is one profile. Without a known spread it says *two contracts, not
  joined*. One drawn after the roll on bars before it, in a bar replay of those days too, starts with it off: it sits on
  the bars you dragged over.

### Contract rolls and drawn lines

A future's stored bars are not adjusted: at a roll its chart steps by the spread between the contracts, and a line
drawn on the old contract's prices sits that far from where the same level trades on the new one. After a roll the
future's chart shows a card, *ES rolled to 03-27: 6 drawn lines are on 12-26's prices*: **Review** opens the list,
**Not now** asks again next time the page opens. **Roll** in the object tree opens it any time for the future's last
roll.

- **Spread:** the new contract's close less the old one's, the session that ended before the roll, from TWS's daily
  bars when TWS is connected (Connections). TWS is asked at the roll, each time the dialog opens and each minute after
  (for two weeks) until it answers, so a roll before TWS connected (or before an update) still gets it; the dialog
  says why while it's missing. Typed, it stays: TWS never replaces a typed spread.
- **Move by the spread:** every line the same. Where a back-adjusted chart would put it, and where a position held
  over the roll now breaks even.
- **Move by when each was drawn** (ES, NQ, RTY, YM and their micros): the spread less the old contract's premium over
  its index on the day the line was drawn (its earliest point). A future trades over its index by its carry, which
  falls to nothing at expiry: a line drawn just after the roll before moves little, one drawn in the roll's week
  about the whole spread. The premium is taken as falling evenly over the quarter.
- **Which drawings:** each is listed with its prices before and after. Lines, rays, rectangles, trend lines, channels,
  pitchforks and fibs are ticked; text, callouts, arrows, paths, ellipses, brush and highlighter strokes, positions and
  price ranges (they mark something on the old bars) and anything changed since the roll are listed unticked. Vertical
  lines and date ranges have no price and aren't listed, nor are range volume profiles: they are counted again at the
  roll's spread by themselves (above).
- **Keep the old lines:** each moved drawing leaves a copy at the old prices, dotted, thin and locked, labelled with
  the old contract (*range low (12-26)*), in a group of its own, to see which of the two price respects. A drawn
  line's alert moves with the line; the copy has none.
- **Undo:** the same dialog after a move puts the lines back (their prices; a colour changed since stays) and deletes
  the copies. **Don't move** leaves them where they are and stops the card.

The chart's own bars stay unadjusted. The volume profiles and the TPO Profile have **Shift At Roll** (on by default,
in each one's settings): once the roll's spread is known (from TWS, or kept in this dialog with **Move** or **Don't
move**), the old contract's days in them move up by the spread, so last week's TPO days, the roll's week and month
and the profiles before it line up with the new contract's prices ([INDICATORS.md](INDICATORS.md)). Profiles that
began before the old contract was charted (a year's, the yearly open) stay as they traded.

## Bar replay

**⏪ Replay**, then tap the bar to start from, or pick a date and time (the chart's time zone) and press **Go**. Everything after that
bar disappears; **▶** plays (½ to 10 bars a second), **⏭** or **Shift+→** steps one bar, **Space** plays or pauses,
**Jump** picks a new start, **✕** goes back to live.

- Works on every bar type. Changing timeframe or symbol keeps the replay clock: 5m at 10:35 → 1m shows bars up to 10:35.
- Any date with stored data: the server builds the bars around it (about 1,500 back and 1,500 ahead; tick, volume and
  range bars stop sooner at the end of the session) and fetches the next stretch when you play past it.
- What replays: candles, volume, VWAP and bands, anchored VWAP, indicators (one on a higher timeframe too: only that
  timeframe's bars closed by each replayed bar's close), footprint, HTF EMA, Daily SMA x4, If/Then,
  Level Lines, drawings (a range volume profile counts to the replay clock), and the Tatanka studies: AMT Toolkit, TPO, Gap Analysis, SVP, AAVP, PVP and the right-side
  volume profile. Each is built as it stood at the replay bar (nothing after it counts) and moves on as replay plays.
  Before a contract roll the volume profiles and TPO are on the old contract's prices, as the replayed bars are.
  - **AMT Toolkit**: the replaying chart gets its own Toolkit, loaded from the 90 days before the replay start (400
    with Profile Period on Yearly; a few seconds on the first bar and after **Jump**). It never alerts. Where the
    stored minutes are short, its prior week and month and its Daily ATR come from the daily bars before the replay
    clock only, as the live Toolkit's do (Fill From Daily Bars, docs/INDICATORS.md).
  - **Gap Analysis** on a second chart runs from the session before the replay clock's, so the replayed day's gap
    shows even though older bars do not load in replay.
  - **Daily levels** (and the Toolkit's levels): the app keeps each day's levels as they come (levels file, link or
    pasted line; a change during the day is kept too, with when it was first seen), so replay shows the levels that day
    had. Days from before the app kept them, or with none, show "no daily levels kept for that day". The kept levels
    are in your backups.
  - **If/Then**: the plan that stood at the replay clock, the last one saved by then (the app keeps each symbol's newest
    90 versions with when they were saved), and the next one once the clock reaches the time it was saved. With none kept
    from before the clock the chart shows no plan, never today's. The Plan tab's box still holds the plan saved now, and
    says which one the replay shows.
- Alerts keep running on the live market while you replay.
- The **Headlines** list and its marks show only what was out by the replay clock.
- **Practice** in the replay bar: buy and sell on the replay ([Practice trading](#practice-trading)).

## Practice trading

Buying and selling on bar replay, with a stop, a target and results. **These are not real orders**: they never leave this app.
Everything of practice is violet and says PRACTICE.

**Start:** **⏪ Replay**, then **Practice** in the replay bar (before or after you pick a start). The practice bar opens under the chart, the chart gets a violet
edge and the replay bar says **PRACTICE · not real orders**. The time beside it is then the clock your orders are placed at: the end of the
last bar shown. It stays on for the next replay on that device.

- **Random day** (in the row with the date) starts at the regular open of a past day that no replay here has shown. Nothing after the open
  was on the screen, so it is the clean way to practice. **▾** chooses between **Days with levels** (the chart shows that day's own daily
  levels) and **Any day**, and says how many are left. It needs whole stored days older than the last 5 sessions.
- **Resume** (same row): a run you left with a position or orders goes on where it was, also after a restart or on another device.

### The bar

| | |
|---|---|
| **Buy**, **Sell** | at market, in the size beside them. The order fills at the next trade, so press **▶** or **⏭** |
| **Stop**, **Target** | ticked: each new position gets one, this far from its fill, in points or ticks. Beside them: what that risks and makes. |
| **Stop 6896.25 −$400**, **+ Target** | in a position, in their place: this trade's own, and what they lose or make. Press one to change, remove or set it |
| **Break-even** | moves the stop to your average entry, once price is past it |
| **Reverse** | long 2 becomes short 2, also when its stop or target fills first. The new side gets the stop and target set for new positions |
| **Close** | closes the position at market and cancels this symbol's practice orders |
| **Run** | the net and the number of this run's finished trades |
| **Session**, **⚙** | sessions and results; commission, slippage and the fill rules |

Keys, while the bar is open: **Shift+B** buys, **Shift+S** sells, **Shift+X** closes. On a phone the session, the results and the settings are
behind **⋯**. In a low window (a phone on its side, a small chart of a layout) so are the stop, the target, Break-even, Reverse and Jump, to leave
the candles room.

### On the chart

- The position, its stop and target and each order are violet lines with a label. **Drag a label** to move it. Drag **+ Stop** or **+ Target**
  from the position's label to a price to make one. **✕** cancels it (on the position: closes it). A click or tap on a label opens its menu:
  change the price or the size, close half. **▲** or **▼** in a label: its line is above or below the prices in view.
- **Right-click** the chart (or **+** by the price axis; on a phone hold a finger still, then lift it) for a limit or stop order at that price.
- Practice fills are violet triangles with a **P**: ▲ a buy, ▼ a sell. A finished trade is a dotted violet line with its net. Your real fills
  are hidden while Practice is on and come back after.

### How orders fill

The server decides each fill, only from data after the moment you placed the order. The timeframe, the speed and the chart's hours change
nothing.

- **Market:** at the next trade, plus slippage. **Stop:** when price trades there, at that trade plus slippage. A gap past it fills at the
  price after the gap.
- **Limit:** when price trades through it, not when it only touches it (⚙ changes that). At its own price; better only when a new session
  opens past it, or when it was already through the market when you placed it.
- **Costs:** commission on each side and slippage in ticks, set for each symbol in ⚙. The commission starts at your own, from your fills.
- One stop and one target for the whole position. Adding to it keeps them. A limit or stop order the other way, for no more than you hold,
  takes part of it off, and goes when you are flat.
- **Days with only 1-minute bars** (older or backfilled ones): a bar does not say what came first inside the minute. Practice then tries each
  way the minute can have gone and counts the one that is worst for you. Such a trade says *stop assumed* or *order assumed*.
- **The close:** before the bar that ends at the close it asks: hold, or close a minute before. *Always do this* keeps the answer. On a
  regular-hours chart, what you hold goes on through the night and can fill there.
- **A contract roll** closes the position at the last price of the old contract. Where the app only suspects one, the trade says *maybe a roll*.

### Days you have seen before

A trade is worth nothing as practice when the chart has already shown what comes next. The app keeps which stretches of time bar replay has
shown, for each market. A trade placed there is marked **Seen before** (the bar says so before you press Buy) and kept in an account of its
own: never in one number with the others. The same goes for a trade in **today's session**, which the watchlist shows.
An order placed while the market is shut counts for the session it can fill in.

A jump marks only what the chart showed, not the days it passed over. Going back in time closes an open trade at the last price shown, and it
counts (a marked one stays apart).

The app cannot know what you saw live that day, on another platform, on a daily chart, or by scrolling the live chart back. **Random day** has
the same limit.

### Sessions and results

**Session: Practice ▾** in the bar keeps runs apart, such as one for each setup: new, rename, delete (its trades go with it), and **Results**:
net, trades, percent won, average win and loss, profit factor, and every trade with its marks (\*). Under 30 trades it says the numbers can
change a lot. Practice trades are never in your real fills, your day's P&L or your real Journal numbers.

Practice trades are in your backups. Changing a setting changes the next fills, never the old ones.

## Footprint

Studies ▾ → **Footprint**: **Bid × Ask**, **Delta** or **Volume** per price inside each bar, from the stored
trades and their aggressor side (sellers hitting the bid × buyers lifting the ask; a trade without a side takes
the tick rule). Zoom in until bars are about 40px wide to see the numbers; zoomed out it draws candles.

- Each row is shaded by its delta (or volume); the bar's POC is boxed in yellow.
- **Imbalances** are diagonal, as in NinjaTrader's Volumetric bars and TradingView's footprint: the buyers at a price
  against the sellers one row down, and the sellers against the buyers one row up. One counts when the stronger side
  is at least the **Imbalance %** of the weaker one (300 by default: three times) and has at least the **Min.
  difference** more contracts (10 by default, NinjaTrader's "minimum delta for imbalance"). 10 keeps small prints out
  on ES and NQ, where a one-tick row of a 5-minute bar usually trades tens to hundreds of contracts: 15 against 5
  counts, 6 against 2 does not.
- **Against an empty row** (off by default): where the other side traded nothing (or nothing traded at that price
  inside the bar), there is no imbalance, so one contract against an empty row never prints as one. On, it counts
  when the minimum difference is met (NinjaTrader's way).
- **Markers**: in Bid × Ask the imbalanced number is bold in the up or down color. In every mode, also where the
  numbers don't fit, a buy imbalance has a bar of the up color on its cell's right edge and a sell one a bar of the
  down color on the left edge (TradingView's). Zoomed out to candles, from bars about 8px wide, short ticks beside the
  candle mark them: buy on the right, sell on the left.
- **Stacked imbalances**: 3 or more rows in a row with an imbalance on the same side (**Rows in a stack**, 0 for none)
  make a zone, a band of the up (buy) or down (sell) color drawn from its bar to the right until price trades through
  it. **Trades through** means a later bar trades at least one tick past its far side: below the lowest price of a buy
  zone, above the highest price of a sell zone. A bar that only reaches into the zone leaves it on. **Extend zones**
  can also stop them at the first later bar trading at any of their prices (TradingView's "until later prices reach
  them"), or keep them to their own bar. The chart also asks for up to 120 bars before the view, for the zones
  reaching into it.
- With Rows on auto, imbalances and zones are worked out on one-tick rows, so they stay put as the zoom groups the
  cells (a cell of several ticks is marked for the imbalances inside it). With a set row size, on those rows.
- **Bar statistics** rows along the bottom of the chart, as in NinjaTrader: **volume**, **delta**, **delta %**,
  **min delta**, **max delta**, **cumulative delta** and **delta change**; volume, delta and cumulative delta by
  default. Delta is the buys at the ask less the sells at the bid, from the trades with a side (as the Cumulative
  delta indicator's). Min and max delta are the lowest and highest the bar's delta was, trade by trade from its first
  trade; the server works them out from the trades in time order, for the closed bars and the forming one alike.
  Delta change is the bar's delta less the bar before's. Cumulative delta adds the bars' delta from the session's
  first bar: from the 17:00 CT open on an all-hours chart, from the regular-hours open on an RTH chart. Each cell is
  shaded against the largest in view; the numbers show on bars about 24px wide or more. The price scale leaves room
  so the bars stay above the rows.
- Rows are one tick, or grouped automatically so the text fits (or 1, 2, 4, 5, 10 ticks).
- The forming bar refreshes every second while it is in view. Works on every bar type; on an RTH chart only the
  regular hours' trades count.
- **Add alert…** in its Studies panel or its legend menu: an alert when a stack forms, by these same rules, or when price
  comes back to its zone, with no chart open ([order flow alerts](ALERTS.md#order-flow-alerts)).
- Its settings are each tab's: Rows, Imbalance %, POC and Min. difference in its Studies panel, all of them in
  **Settings…** (the Indicators dialog). A tab saved before these came keeps its rows, Imbalance % and POC; the new
  settings start at their defaults.
- Needs stored trades: the live feed (the NinjaTrader add-on sends the aggressor side) and the Databento import have
  them; bars from the 1-minute backfill have none (they draw as candles). Trades without a side (some imported files)
  take the tick rule in the cells; the delta rows and min and max delta leave them out, as the bar's own delta does.
- API: `POST /api/footprint` with `{"symbol": "ES", "starts": […], "end": …, "rth": false, "spec": "1D"}` (ms): the bars
  opening at `starts`, the last one up to `end`; at most 400 bars and 8 days. Each bar has its `rows` ([price / tick,
  bid, ask], low to high) and `dmin` and `dmax`, its min and max delta. With a D chart's `spec` a bar holds its
  trade dates' sessions, as the chart's bars do: a holiday halt's (Thanksgiving's) is in the next day's bar, stamped at
  that one's open, after those trades. Tick, volume, range and Renko bars can open in one millisecond (one print or
  one sweep finishing several), so for them also send `vols` (each bar's volume) and `pre`, the first bar's `pre` from
  the chart's bars: the contracts in its opening millisecond that went to the bars before it (left out, 0 if the bar
  has none).

## Big trades and time & sales

- **Big trades** (Studies ▾): bubbles where large trades printed, at the bar they printed in (on an RTH chart none
  from the hours it leaves out), area by size, in the chart's up color for buys at the ask and down color for sells
  at the bid. Fills at the same millisecond on the same side count as one trade (an order sweeping the book), as ATAS
  and Bookmap count them. The smallest size is per symbol (ES 25, NQ 10, CL 20, GC 10 to start). From stored trades
  over the visible bars (up to 3 days), then live. During replay only those in the bars shown so far show.
  **Add alert…** in its panel or its legend menu: an alert on a trade of a size you pick, which starts far above the
  bubbles' ([order flow alerts](ALERTS.md#order-flow-alerts)).
- **Tape** tab (side panel): time and sales for the symbol on the chart (the active chart in a layout), newest on top,
  grouped the same way, with a smallest-size filter; trades of at least the Big trades size are gold. Scroll down to
  read and new trades come in above without moving the view.
- Both need stored trades: the live feed and the Databento import have them; 1-minute backfill does not.
- API: `GET /api/trades?symbol=ES&start=…&end=…&min=25` (ms; at most 3 days; `newest=true&limit=200` for the latest).

## Your fills and the journal

The NinjaTrader add-on also reads your fills (executions) and positions from every account, read-only: this app
never places orders. Re-copy `ninjatrader/TatankaChartFeed.cs` and press F5 once for this. Fills made while the server
was away arrive on the next connect (each is stored once), and with them the positions as NinjaTrader has them then.
Trades placed in **Jigsaw daytradr** come from the logs it writes ([CONNECTIONS.md](CONNECTIONS.md#jigsaw-daytradr)):
from there on they are fills like any other.

- **On the chart** (Studies ▾ → Your fills, on by default): an arrow just left of the bar it was filled in (on an RTH
  chart none from the hours it leaves out), pointing at the fill price (off the candle, so it shows), in the up color
  for a buy and the down color for a sell, with the quantity; each finished trade a dotted line from its average entry
  to its average exit with its net P&L. Pick one account or all. During replay only those in the bars shown so far
  show.
- **Micros on the full-size chart** (the tick **Micros too** under Your fills, on by default, per device): an MES trade shows
  on the ES chart too, with its symbol once: at its result (`+$127.65 MES`), or at its first arrow while it is open (`+5 MES`);
  the same for MNQ on NQ and every other micro with a full-size contract. A
  micro's fill of another contract month than the chart's bars is not drawn (its price would be some 50 points beside them);
  the menu says how many there are.
- **Journal** tab: see [below](#the-journal). A click on a trade shows it on the chart.
- A trade runs from flat to flat on one account and contract: adding to it and scaling out stay one trade, and a
  reversal closes one and opens the next. P&L uses the contract's point value. A trade still open
  is listed in every range (Today too), however long ago it began. A trade still open when the range starts counts
  its fills back to where NinjaTrader (or Jigsaw's log) last had that account and contract flat, however long ago.
- **A fill the app never got** (a position opened before the add-on was installed, a fill made while NinjaTrader
  was off) is put right by NinjaTrader's own positions, which the add-on sends a second after each change and on
  each connect (add-on 13): where they say otherwise than the fills, the trade open there ends with **exit unseen**
  (no exit price, MAE or MFE; left out of P&L and win rate), and a position held goes on as a trade at NinjaTrader's average price
  (no commission for the fills never seen, no MAE or MFE; hover the row to see why). So it never skews the trades
  after it. Fills from an add-on before 13 (no positions) count back to where the fills were flat, up to a week; one
  open longer is read from a week back.
- API: `GET /api/fills?start=…&end=…&symbol=ES&account=…`, `GET /api/journal?start=…&end=…` (trades, stats and
  `open_since`, the oldest open trade's entry; `excursions=false` leaves out MAE and MFE, `flat=true` reads every
  position as flat at `start`, `source=practice` gives the practice trades instead). A trade's `from_position` is true when it began at one of NinjaTrader's positions,
  `unseen_exit` when a fill the app never got ended it. After a new fill for its symbol the chart asks only from where
  every position was flat before it. `start` and `end` are epoch milliseconds from 0 to 4102444800000 (the year
  2100); others get a 422. `on=ES` with `symbol=MES`: what is of another contract month than the ES chart's bars has `off`.

### The journal

The **Journal** tab has the summary, the equity curve, a bar per day, trades at levels in short, and your trades. **Full
journal ⤢** opens everything over the whole window: trades at levels, the breakdowns and the list as a table. Every number
is after commissions, and every average stands beside its count. When NinjaTrader sends fills with no commission (no
commission template on the account), Commission says so and those results are before it.

- **Live | Practice**: your real trades, or those made in bar replay. Never in one number. Each keeps its own period on the
  device. Practice is counted by when you practiced it, not by the date replayed: its curve runs in that order and is dated
  by it, and the line under the curve gives both dates. Practice on days the chart had already shown you (accounts ending in
  "(seen)") stays out until you tick it.
- **Period**: Today, This week, This month, 7, 30, 90 days, 1 year, All, or your own dates. Live goes by trade date (17:00 CT
  starts the next) and by when a trade closed. Today on a weekend or a holiday is the last session. In a period that is over,
  a trade not closed by its end reads **open then**, with its own tags and note.
- **Accounts**: tick the ones to count. The choice is saved on the server, one for Live and one for Practice, so every
  device has it. The line under it says which accounts are together, or what is left out (above three, how many; their names
  are in the menu).
- **Filters**: the symbol, side and tag menus, a click on any row of a breakdown, or a click on a day's bar. Each shows as a
  chip; two of one kind mean either, two kinds mean both. They apply to everything on the page. The card you clicked keeps
  its other rows, so a second one can be added.
- **Save CSV**: every trade of the filters, with its level, tags and note.

**The numbers.** A scratch (out at the entry, less than half a cent either way) is neither a win nor a loss, but counts in the
win rate's total. The average is also the expectancy. **Max drawdown** is the most given back from a high over closed trades;
money given back while a trade was still open is not in it (its MAE shows that). **Losing run**: the most losing entries in a
row. One decision copied over several accounts within 5 seconds is one **entry**: the money of all of them counts, but it is
one decision, for the losing run and for how much an average can be trusted.

- Under 30 entries a group is marked **few** and its bar is pale: too few to trust. When it has 30 trades or more, its
  entries stand under them (45 trades on two accounts can be 29 decisions).
- From 30 entries on 5 days or more, the average has a **95% interval** (the thin line on the bar). It is worked out by
  leaving out one day at a time, so ten scalps of one good morning do not make it look surer. When it leaves out 0, the
  average is likely not luck. With this many groups some still will be.
- **Averages: a trade | a contract** divides each trade by the contracts it closed. Net, drawdown and the curve stay the same.

**Trades at levels.** Each trade's first fill is compared with the daily levels the app had at that moment, never with ones
that came later:

- **At the touch**: entered within 3% of the average day's range of a level (about 2.4 points on ES when a day is 80).
- **After the reaction**: the level was touched in the last 15 minutes, and the trade goes away from it, within 10%.
- **Not at a level**: neither. **No levels known**: a group of its own with the reason, never counted as "not at a level".

**Fade** or **with the break** goes by the side price came from before the touch. **On
a prior-day level**: the level is within 2% of the prior day's high, low, close, POC, VAH or VAL (its regular hours). The
average day's range is that of the last 14 full sessions. All four numbers are in ⚙ (Journal settings).
The app keeps each day's levels from the day this was installed, so older trades show as "no levels known".

**A trade's sheet** (✎, or a click on its row in the full journal; a tap on a phone): its picture on 1-minute bars with the
level, entry, exit, and the best and worst price while it was on; the level in words; **tags** and a **note**. A tag saves
when you tap it, the note a second after you stop typing. ← and → go to the next trade in the list, so a day is tagged with
one tap a trade. A trade its new tag takes out of the filter keeps its place, so → still goes to the next one. The quick tags
are yours to change in ⚙; renaming one changes it on every trade, and one typed with other capitals is the same tag. Tags and
notes stay with a trade when it is worked out again from its fills, and they are in the backups. One whose trade is gone is
listed under the trades.

**Show on chart** goes there and draws that trade: rings at entry and exit, and the level it was taken at (the daily levels
on the chart are today's on every day). While it is on the screen another timeframe keeps it there. In the tab a click on a
trade's row does the same: a second click goes back to it when it is off the screen, and takes the drawing off when it is on
it. ↩ in the legend goes back to the same place in the journal, ✕ or Esc takes the drawing off. In a replay nothing at or
after its clock is drawn.

- API: `GET /api/journal/report?source=live|practice&range=30&view=full&only=tod:0900` (every number, the groups and the
  trades; `only` takes `dim:id`, repeated), `GET /api/journal/bars` (a trade's picture), `PUT` and `DELETE /api/journal/note`,
  `GET` and `PUT /api/journal/settings`, `POST /api/journal/tags/rename`.
