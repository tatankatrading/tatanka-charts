# Alerts and Discord

Price, level, If/Then plan, drawing, indicator, order flow and news alerts, and where they go: app notifications, Discord, ntfy.
Data from Interactive Brokers goes only to your own devices and the Discord channels you mark private: an alert on it
goes to your app notifications and your private Discord channels, never ntfy
([below](#interactive-brokers-data-your-devices-and-your-private-discord-channels)).

## Alerts

All alerts are evaluated on the server on every tick, so they fire with no chart open. Setting one works as on
TradingView:

On a stock's, an index's, an economic series' or a formula's chart (`AAPL`, `VIX`, `FRED:DGS10`, `VIXM/VIXY`) only
price alerts can be set (the dialog offers Price alone; the watchlist's **Create alert…** too), and on SPX and NDX the
ES (NQ) levels on them (below): they run on the
symbol's quotes, as the watchlist shows them, so as often as its feed quotes it (IBKR or Alpaca live, Yahoo every
15 s and delayed, FRED and EIA every 15 minutes). A formula's is worked out from its parts' last quotes (a live
future's from its last trade) each time one moves. The symbol is quoted while its alert is on, listed or not.
Level, study, If/Then, indicator, order flow and drawn-line alerts need a live future's trades.

Each value is checked when it arrives. A FRED or EIA value is dated by its observation, often days or weeks before it
is published: its alert fires, expires and is stamped at the time the value came in. A new, edited or restarted alert
(**Restart** after it fired Only once, or after a pause) is checked at once on the value shown now, so **Greater than**
or **Less than** already true fires then, not at the next value that differs (weeks away for a monthly series). An
alert turned back on, or set again, starts afresh: a cross while it was off never fires it. A cross while the server
was restarting does fire on the first value after, as for a future, unless the symbol or formula has a future only
quoted (on a list, not charted): its contract may have rolled meanwhile, so its first value after is only where the
alert looks from.

A future's roll crosses nothing. For a future only quoted, NinjaTrader says when its quote rolls (by NinjaTrader's roll
dates). Add-on 22 also names the contract it quotes each time it connects, so a roll while NinjaTrader was closed
counts too, and it sends none of the old contract's prices after the roll. Yahoo and IBKR never say when their quote of
a future rolls, so an alert on one only they quote can fire on the jump. A formula with a rolled future waits for the
new contract's first trade (a quote-only one's first price), so no other part's move is set against the old
contract's last price.

A stock whose ticker is also a future's root (MetLife's MET, Micro Ether's MET) is the future's once that future runs
live here, and the stock is quoted no more. Its alert, alone or in a formula, is then paused with a notice, and can't
be turned back on: set it again on the future, or delete it. A future added while the server runs pauses it at once.
One added while it was off (an Instruments change that needs a restart, a restored backup, an update) pauses it at
the next start, and the notice comes as the server starts.

- **Quick alert**: right-click the chart (or hover it and click the **+** just left of the price axis) and pick
  **Add alert at …**: price crossing that level, once. `+ Alert` in the header then a tap (Esc or a right-click
  backs out), or Alt+click, does the same. Phone: hold a finger on the chart until the crosshair shows, lift it, then tap the **+** (it stays 3 s; the crosshair
  ends when the finger lifts, so a drag after it always moves the chart).
  - **The +'s price** shows on the price axis right beside it, in a tag like the crosshair's. It is the price the
    menu's alert and horizontal line use. It stays as long as the + does: on the chart, on the +, just past it on
    the axis, for a moment after the pointer leaves the chart, for 3 s after a finger lifts, and while the menu is
    open. The menu opens beside the + and its price, not over them, and scrolls in a small layout chart.
  - If the price scale moves (a new high, a wheel on the axis) while the pointer is on the chart, the + or its
    price, the + stays under the pointer and shows the price now on that row. With the menu open, or in the moment
    after the pointer or finger leaves, the + keeps its price and moves with it.
  - With a magnet crosshair, the crosshair's line snaps to a bar's open, high, low or close and keeps its own price
    there, so two prices can show: the line's and the +'s. When the line is on the +'s row, only the +'s shows.
- **Create alert…** (same menu, **Alt+A**, or **+ Create alert** in the Alerts tab) opens the dialog:
  - **Condition**: Price, Session VWAP, RTH VWAP, Weekly VWAP, Monthly VWAP, Quarterly VWAP, Yearly VWAP, POC, VAH,
    VAL, Daily levels, Opening range and session levels (below), If/Then bands (your If/Then plan, below), order
    flow (the **Order flow** group: [below](#order-flow-alerts)), or an indicator (the **Indicators** groups below
    them). Not an anchored VWAP: it is worked out in the
    browser on the chart's own bars (a price alert at its level does).
  - For price: Crossing, Crossing up, Crossing down, Greater than, Less than (fires while price is past it),
    Entering channel, Exiting channel (two prices). Inside channel and Outside channel are for indicators (below).
  - For a VWAP: the line or one of its bands, as the chart's VWAP of that period has them: its multipliers (1.5σ,
    2.5σ...) and its kind, standard deviations or percent of the VWAP (+0.5%). **Add alert…** in a VWAP's legend menu
    (right-click, or a long press on a phone) starts from that VWAP. With none of that period on the chart: ±1, 2 and
    3 standard deviations. The level is the server's, from every trade, the same line the chart draws; a weekly (or
    monthly...) VWAP starts over at the period's first trade, which never counts as a touch. For POC/VAH/VAL: the ETH or RTH profile, developing or previous (this
    app's own 70% session profiles, not the Tatanka Session Volume Profile).
    Studies and daily levels fire on a touch within *Touch within* ticks, then re-arm once price has moved **Re-arm
    after** ticks (8 unless you change it) beyond that band. The levels are the ones the chart draws, kept running on
    the server. New daily levels (pasted again, or a new levels file or link) leave each level still at its price as
    it was, even renamed (R1 is R2 once a level is added below it). So one that just fired stays quiet until price has
    moved that far beyond it. A new or moved level starts from the next trade, so one that lands on price never fires
    for that.
  - **Indicator alerts**, as TradingView's: any indicator with a line (EMA, SMA, RSI, MACD, Stochastics, Bollinger
    Bands, CCI, ADX and the rest), with its own settings and the line to watch (MACD or its signal line, a band). It
    runs on its own timeframe, 1m to 1D, 1W or 1M, or any of whole minutes or hours up to a day or N days (a 7m, 45m, 3h
    or 2D chart's or copy's own), whatever the chart shows (on regular hours when the chart is set to RTH). A new one
    starts from the chart's copy of that indicator (its periods; **Add alert…** in an indicator's legend row or pane
    menu: that copy), else from its defaults, on the chart's timeframe. On a chart whose bars the alerts can't run on
    (tick, volume, range, Renko, seconds, 2 weeks or 3 months and the like) it takes the nearest shorter time bars and
    says so under the indicator: "This chart has 2000-tick bars. Indicator alerts run on time bars of whole minutes or
    hours up to a day, days, 1 week and 1 month, so this one watches 5-minute bars, not the chart's." From a copy on a
    higher timeframe (an RSI on 1h on a 2-minute chart, or one typed in: 45m, 3h, 2D) it watches that timeframe: on
    **Bar close** with Wait for timeframe closes on (it checks as each hour closes, when the chart's line steps), on
    **Intrabar** with it off (each trade with the forming hour's value, as the chart's line moves; on a 5m copy over a
    2-minute chart that is the chart's value at every bar's close, as the chart builds that forming bar from the
    1-minute bars), and says so under the indicator. A copy on 1W or 1M watches the weekly or monthly bars themselves
    (as a 1W or 1M chart has them: Monday to Friday weeks, calendar months, a holiday halt's session in the next day's),
    so it fires on the copy's values: on Bar close as each week's (month's) last trading day closes, when the chart's
    line steps, on Intrabar with each trade and the forming week's value. Channels from such a copy are on its timeframe
    too. It is compared with the price, a value, or another of its lines: an oscillator starts at its overbought level
    (RSI 70), MACD and Stochastics at their signal line, the rest at the price; picking another line of it sets the
    start that goes with that one (**ADR used**: 100 percent). The price, an EMA and an SMA are offered only for a line that is
    a price itself. **Check**: **Bar close** (when each bar
    closes; TradingView's Once Per Bar Close) or **Intrabar** (the first trade that meets it; Once Per Bar). The server
    uses the chart's formulas (NinjaTrader's), so an alert fires on the value the chart shows, with no chart open.
  - **Channels**, as TradingView's: **Entering channel**, **Exiting channel**, **Inside channel**, **Outside
    channel**. Pick one and the dialog shows what it watches (the price, or a line of the indicator) before it, and an
    **Upper bound** and a **Lower bound** under it, each a line of the indicator or a value you type. A band
    indicator starts with the price between the copy's upper and lower lines (Bollinger Bands, Keltner Channels,
    Donchian Channels, the regression channel; Ichimoku's cloud, Span A and Span B; Pivots R1 and S1, Camarilla R3 and
    S3). An oscillator starts with its line between its highest and lowest levels, as the copy draws them (RSI 70 and
    30, Stochastics and MFI 80 and 20), else values to type.
    - **Entering channel**: inside now, and outside at the previous bar's close. **Exiting channel**: the other way
      round. On **Bar close** that is the bar that just closed against the one before; on **Intrabar** a trade in the
      forming bar against the last bar's close, so a dip in and out of the channel within one bar fires once.
    - **Inside channel** and **Outside channel**: each bar it holds (once a bar, as Greater than).
    - A value on a bound is inside, as for a price alert's channel. The channel is between the two bounds whichever
      is higher, so Ichimoku's cloud works when its spans swap places. TradingView's help says Entering and Exiting
      look at the previous bar and Inside and Outside do not; it does not say where a bound belongs.
    - The price never leaves a Donchian channel: its lines take in each bar's own high and low. On the price,
      Entering and Exiting never fire there and Inside fires every bar (the dialog says so).
    - The notification says what happened, with the numbers in the decimals the chart writes them:
      `ES entered the Bollinger(20,2) 5m channel at 7210.25 (7198.50 to 7230.00)`,
      `ES RSI(14,3) is outside the 15m channel at 71.20 (30.00 to 70.00)`,
      `GC is inside the Ichimoku(9,26,52,26) 1h cloud at 4012.3 (4001.2 to 4020.0)`. The Alerts tab reads
      *ES price Entering channel Bollinger(20,2) Lower to Upper on 5m bar close* and *ES RSI(14,3) Outside channel
      30 to 70 on 5m*.
  - **Trigger**: how often it fires.
    - **Only once**: it stops after firing (a Daily levels or If/Then alert stops after its first level or row).
    - **Every time**: price alerts at most once a minute (moved or restarted, one starts afresh: its next cross
      fires), indicator alerts at most once a bar, levels, studies and If/Then rows each time price touches again
      after it has re-armed.
    - **Once a minute** (not offered for a price alert, whose Every time is just that), **Once every 5 / 15 / 30
      min**, **Once an hour**, or **Once every … min** and type the minutes (1 to 1440): at most once in that many
      minutes. A price alert (or a drawn line) waits that long from its last alert instead of a minute; a cross
      meanwhile is dropped, not sent later (**Greater than** or **Less than** still true then fires again). Moving it
      (dragging its line, a new price or condition, moving the drawn line) or restarting it starts it afresh: no
      wait from an alert sent before. An indicator alert stays once a bar, and at most once in that many minutes. A
      Daily levels, study or If/Then alert waits **per level or row**: after S2 fires it stays quiet for those
      minutes **and** until price has re-armed it (moved **Re-arm after** ticks away), while R1, S1 and the plan's
      other rows still fire as usual. A touch during the wait sends nothing; once the wait is over, price still
      sitting on a level that re-armed meanwhile fires on its next trade there, and one that has left it fires on the
      next touch. A zone fires on price coming into it: one held back by its wait fires on the next entry after the
      wait, never on price that has stayed inside. A level is known by its price, so the wait holds when new levels
      rename it or a levels poll drops it for a moment, and two names at one price (P and S1 both 27425) are one
      level: one alert, where Every time sends one for each name. A row is known by its LO and HI, so its wait holds
      through a new paste. Editing the alert (its levels, rows or Touch within) keeps their waits; **Restart** (or
      saving a stopped or paused one) starts it afresh with none. Waits survive a restart and an update (kept with
      the alerts in the database), as does a price, line or indicator alert's last fire. A contract roll clears the
      symbol's waits: the new contract at a number the old one touched is another place (50 points away on ES).
    - **Re-arm after** (Daily levels, studies, If/Then, when it repeats): how far price must move away, in ticks
      (a whole number, 1 to 2000), before a level or row can fire again. 8 ticks is 2.00 points on ES and NQ alike,
      which on NQ is a small move: raise it there if quick swings through a level send a burst. Changing it, or the
      Trigger, keeps the alert as it is: a level that just fired stays quiet. Save checks the fields it shows (Touch
      within 0 to 200, Re-arm after, the minutes) and says what is wrong; one it has hidden is not checked.
  - **Expiration**: **Open-ended** (the default: it stays armed until you delete it) or **Until…** a date and time
    (the chart's time zone) when it switches itself off, within a minute, with no trade or new value needed.
    **Message** is added to the notification.
- **On the chart**: each active price alert is a dashed line with a 🔔 label and an axis tag (a channel shows both
  edges, shaded). Drag a line to move the alert (it re-arms); click it to edit. Indicator alerts, channels too, draw
  nothing: the indicator's own lines are the ones they watch.
- **Sound** (bottom of the Alerts tab, this device): a chime here when an alert fires: two notes for price alerts
  and drawn lines, three rising for levels, studies, If/Then plans, indicators, order flow, AMT, the TPO prior POC and gaps, four
  for news warnings.
  Volume slider; **Test** plays each in turn. Browsers allow sound only after you have clicked or tapped the page once.
- **The Alerts tab** lists every alert: active ones first, with the condition, trigger (*Only once*, *Every time*,
  *Once every 5 min*, *Once a bar* for an indicator or a bar's order flow), how far it re-arms (*re-arms 8 ticks away*), expiry, message and
  state (Active, Paused, Triggered, Expired). Click a row to edit it (saving restarts a stopped alert), Pause/Restart,
  right-click (long-press) for Edit, Pause and Delete, **Delete stopped** to clear out the ones that are done.
  **CSV…** beside it saves every fired alert the app keeps (the newest 10,000, not only the ones under *Recent*), or
  this list, as a file ([Save data](CHARTS.md#save-data-csv)). An order
  flow alert has a third line, what it is doing now, and the box at the foot of the tab, **Mark order flow alerts on the
  chart**, shows or hides their tags (this device).
- **If/Then plan** (Condition → **If/Then bands**, or **Create alert** under the block on the Plan tab): alerts on the
  If/Then block you pasted for the symbol, so your plan's levels reach you with no chart open. **Create alert** saves
  a paste you have not saved yet first, so the dialog lists the rows in the box. Each row decides by itself:
  - A **line** fires when price touches it, within **Touch within** ticks (0: the price itself). A row is a line when
    LO and HI are the same, or when one end is open: `0` for LO puts the line at HI (`D|0|7385|...` is a line at
    7385), `9999999` for HI puts it at LO (`U|7450|9999999|...` is a line at 7450).
  - A **zone** (LO and HI both set, LO below HI) fires when price comes into it from outside. Touching an edge counts.
    It fires once each time price comes in, not on every trade inside. Touch within does not widen a zone.
  - A row with no bottom and no top (`0` and `9999999`) never fires.

  After it fires, a line or zone stays quiet until price has been **Re-arm after** ticks (8 unless you change it)
  beyond it (beyond its Touch within for a line, outside a zone), so chop narrower than that sends one alert. A swing
  that wide re-arms it: on NQ 8 ticks is 2 points, so quick 2-point swings through a level send an alert each. Raise
  **Re-arm after**, or pick **Once every … min** (each row then waits by itself). Overlapping zones each fire on
  their own, and a zone whose edge sits next to a Daily levels alert's level fires as well as that level.
  **Every time** is the default; **Only once** stops the whole alert after the first row fires.

  **Rows**: **All rows** follows whatever the plan holds. Or untick it and pick rows: each shows its price or zone and
  its text, marked line or zone. A picked row is known by its LO and HI, so it keeps alerting after you paste a new
  plan that still has that row (its text can change). A row whose prices changed is a new row. In the Alerts tab it
  reads *ES If/Then plan: all rows*, or the rows picked.

  The alert always reads the plan saved now. Paste a new one (or change the block in If/Then Settings) and it follows
  at once. A row that is still in the plan (the same LO and HI; its text can change) carries on as it was: one that
  just fired stays quiet until price has been Re-arm after ticks beyond it (and its wait, with Once every … min), so
  saving the plan again never sends a second alert.
  A new row never fires just because its level landed on or across price: it starts from where price is now, as after
  a restart or a roll. Clear the block (Save it empty) and nothing fires; the alert stays, ready for the next plan. You
  can set the alert before any plan is pasted.

  The notification reads `ES touched 7450.00: Accepts above 7450 → continuation` for a line and
  `ES entered 7395.00–7405.00: Pivot ~7400` for a zone: prices as the chart writes them (32nds on Treasuries), the
  row's text on one line (`\n` and line breaks become ` / `, cut at 140 characters), then your **Message** and the
  last price, as other alerts.

  Each symbol has its own plan: an alert on MES reads the block pasted for MES, not ES's.
- **Opening range and session levels** (Condition → **Opening range and session levels**, or **Add alert…** in the
  study's legend row): one of its lines, as the chart's copy has them: an opening range window's high, low, mid or an
  extension ("OR 15 high", "OR 30 Globex +1x", or by its name, "Overnight high"), or a session level (session high, low, open or mid, RTH open, prior
  high, low or close, prior week or month high or low). It fires on a touch within **Touch within** ticks and re-arms
  after **Re-arm after** ticks, as the VWAP alerts. The server works the line out from its own 1-minute bars of the
  chart's hours (an RTH chart's: the regular hours, "(RTH)" in its name), the chart's rules exactly
  ([INDICATORS.md](INDICATORS.md#opening-range-and-session-levels)), so it fires at the line on the chart with no chart
  open. An opening range's line starts when its window is over and ends at its session's close; the session high and
  low move with price, so a run through the high fires there, and a retest after re-arming fires again. The message
  reads `ES touched OR 15 high 6812.25`.
- **ES levels on SPX** (on an SPX chart, Condition → **ES levels on SPX**, or **Add alert…** in the study's legend row;
  NQ levels on NDX on an NDX chart): SPX touching or crossing one of the lines the study draws (each ES level minus the
  day's basis), on SPX's quotes as an SPX price alert, with no chart open. Worked out on the server as the chart draws
  them, including the switch at 08:31 CT from the provisional lines (left out when **Before 08:31 CT: the provisional
  lines** is unticked) to the open's. Touch within and Re-arm after in ES ticks (0.25 points), as a Daily levels
  alert's; a line that moves never fires for landing on price. `SPX touched S2 6015.75 (ES 6035.00, basis 19.25)`
  ([INDICATORS.md](INDICATORS.md#es-levels-on-spx)).
- **Drawn lines**: lines, rays and trend lines carry their own alert (see [Drawings](CHARTS.md#drawings)), with its
  trigger next to its direction: once, every time, or every 1 to 1440 minutes (changed on a line that fired, it
  restarts the alert, as Save does here). Edit those on the line;
  deleting one here switches it off on the line. A trend line's level is where the line is drawn at that moment on
  the chart its alert was switched on from (shown as *now …*): on a minute or hour chart it moves on only while the
  market trades, as their bars do; on a W chart by the clock; on an M chart in its month bars; on a log scale in log
  price.
- **Indicators** (Condition → any indicator in Studies ▾ except delta, cumulative delta, Accumulation/Distribution and COT),
  as TradingView's: one of its lines on a timeframe you pick (1m to 1D, 1W or 1M, or the chart's or the copy's own of whole minutes, hours or
  days, with its own settings: Bollinger's period and deviations and its upper,
  middle or lower band, ADX's +DI, a pivot's R1, ...) **crossing**, **crossing up**, **crossing down**, **greater
  than** or **less than** the price, a value (RSI 70, ADX 25) or another line (another of its own, as MACD against
  its signal, %K against %D, +DI against -DI; or an EMA or SMA of any length); or the price or one of its lines
  **entering**, **exiting**, **inside** or **outside** a channel between two of its lines or values (above). **Check** on **bar close** (TradingView's Once Per Bar Close) or **intrabar** (the first
  trade that meets it, Once Per Bar). NinjaTrader 8's formulas, the same as the chart's, on bars the server builds
  from history, so it fires with no chart open. Every time = once a bar; Once every … min = once a bar, and at most
  once in that many minutes. After a restart, a gap fill or turning it on, an alert first works its line out over
  the timeframe's last 3000 bars, never firing on that first look; on long
  settings (Regression 1000, Ichimoku 500) that takes a second or two in a worker process, and the alert checks from
  then on, a bar that closed meanwhile too (intrabar: one of the same session, not the last one's at the next open).
  - **A level that jumps is not a cross.** A swing high becomes final when price is already under it, and the pivots are
    other prices from a day's first trade on. Price went through nothing, so no crossing, entering or exiting fires on the
    bar where the level changed place, unless price itself went through it: for Swings and ZigZag the level that bar traded
    under (the new one counts from the next bar on), for Pivots and Camarilla the new day's. An average that moves
    through price fires as before.
  - **ADR levels** start over each day (week, month). On **Intrabar**, where a new one starts, a cross is from one trade to
    the next within the day, the first one from the day's open. A line crossed while the app was off, or while a gap in the
    history was filled, alerts on the next trades, still once a day; for an alert made or turned on during that day (week,
    month) only a line crossed after that. On **Bar close** it looks once, as the day closes: did the day end past the
    line, from its open. For the day's run being used up: **ADR used**, crossing up, 100, which is how the dialog starts
    it.
  - **Squeeze fired**: pick the line **Squeeze**; the dialog starts it at crossing down 0.5 (it is 1 while the squeeze is on
    and 0 while it is off). `ES 5m: Squeeze(20) fired, the squeeze is off`.
  - **BandWidth against its own Highest or Lowest** is measured against the bars before the one it is on: crossing down Lowest
    is a new low, the tightest of that many bars. (The lines on the chart take in the bar itself, so nothing is ever past them.)
  - **OBV** is a running total from the first bar loaded, and the alert's first bar is another than the chart's: a value read
    off the chart does not fit. Accumulation/Distribution, the same kind of total, has no alerts.
  - **Structure broken**: price crossing up Swing high, or crossing down Swing low; or price exiting the channel between
    them.
- **Order flow** (Condition → **Order flow**, or **Add alert…** in the Footprint and Big trades panels, their legend menus
  and the Cumulative delta pane's): a big trade, a stacked imbalance, price back in a stacked zone, a bar's delta,
  cumulative delta, a delta divergence, or the volume for the time of day. [Their own section](#order-flow-alerts) has the
  rules.
- **While history is still coming**: when a symbol's stored data stops 2 minutes or more short of its live trades
  (NinjaTrader just started, an instrument just put back on Connections > Instruments), its study, indicator, order flow, AMT, TPO
  prior POC and gap alerts send nothing until that stretch is filled (any part of it asked again as 1-minute bars too), as their
  lines would be worked out from bars days old; then they load again with it and alert as usual, a new gap seen
  meanwhile too if its first minute is under 6 minutes old (with its fill if it filled meanwhile; when the stretch's
  history failed, only if the stretch has no regular-hours minute, overnight or over a weekend, as the gap is measured
  from the last RTH close before it). A shorter stretch (the add-on reconnecting after a server restart) holds
  nothing back.

Delivery, set under **Connections > Alerts and Discord** (or in `.env`):

- **App notifications**: the installed app on each iPhone, Android phone or PC that turned them on (see [Phone and
  PC app](PHONE.md)). The server encrypts each alert for the device; Apple's, Google's or Microsoft's push service only
  carries it. No other app or account.
- **Discord** (`CHART_DISCORD_WEBHOOK`): a **private** channel's webhook. Its card's tick **Private channel: only you
  can see it** is on: alerts on Interactive Brokers data come here too ([below](#interactive-brokers-data-your-devices-and-your-private-discord-channels)).
  Untick it if anyone else can read the channel. Another Discord channel (**+ Another Discord channel**) has the same
  tick, off until you tick it.
- **ntfy** (`CHART_NTFY_URL`): phone push through the ntfy app. Subscribe to a long random topic and put
  `https://ntfy.sh/<topic>` here. Alert text (symbol, level, price) passes through ntfy.sh; self-host ntfy if that
  matters.
- **Heartbeat** (`CHART_HEARTBEAT_URL`): optional dead-man's switch (e.g. a healthchecks.io check). Pinged every 30 s
  while all symbols are ticking, so you hear about it if the PC, power or internet dies.
- **Discord: chart posts** (`CHART_DISCORD_CHARTS_WEBHOOK`): where **Post to Discord** sends chart pictures.
  Its own webhook, separate from the alert channel; mentions in a caption never ping anyone. **Check all** shows its
  state without posting in the channel; **Test** posts one line there. Its tick **Private channel: only you can see it** is off until you tick it:
  only then may a chart of Interactive Brokers data be posted there.

Alerts that come together (the open: gaps, AMT and level alerts within a second) go to each channel one at a time,
waiting when Discord or ntfy says to slow down, and are tried again if it fails for a moment, so each one arrives.

Each one's **Test** button sends a test message (`POST /api/notify-test` sends one to all). The server also alerts when a symbol stops ticking for
`CHART_STALE_AFTER_S` during Globex hours, and again when it recovers. Weekends, the daily break and exchange
holidays (below) never count as stale, and the heartbeat keeps pinging through them. On the screen
[the dot and the strip](CONNECTIONS.md#the-dot) say it much sooner, within seconds.

### Word alerts on headlines

**Calendar > Headlines > ⚙ > Word alerts > Send an alert for my words** (off at first): a new
[headline](WATCHLIST.md#symbol-search-and-free-data) with one of your words in its title shows in the app with the news
chime, is listed in Alerts > Recent, and goes to your **app notifications**. **Also to the Discord channels I mark
private** sends it there too; that box is off until you tick it. It goes nowhere else: never to ntfy, and never to a
Discord channel others can read. The line under the settings says where an alert would go now.

- **My words**, in the same dialog, is the list. Untick a word's **alert** box to have it marked in the list only. Whole
  words, capitals or not: `tariff` also finds tariffs. A short word in capitals (`US`, `AI`) is found only in capitals.
  `Nvidia + export` needs both, `infl*` finds words that begin so. A comma parts two words, so `tariff, OPEC` adds both.
- **Between** two times (06:00 to 16:00 CT at first), over midnight too.
- At most one message a minute and 12 an hour: headlines that come together share one. A headline more than 15 minutes old
  is never sent, nor the first read of a source you just added, nor a correction of one already seen. So a source read
  only every 30 or 60 minutes misses most of its alerts; its row in the settings says so.
- **Never show headlines with** (such as `price target`) leaves those out of the alerts as well as the list.

### Order flow alerts

Condition → **Order flow**: seven conditions on the trades themselves. The server watches every trade, with no chart
open, by the same rules the chart draws by: an alert fires on the bars and trades the Footprint, Big trades, Cumulative
delta and Rel. volume show. They need a live future's trades (the live feed; the stored trades and bars for the look
back).

| Condition | Fires on |
|---|---|
| **Big trade** | one trade of at least so many contracts. Fills in the same millisecond on the same side are one trade, as the chart's bubbles. **Any** side includes trades with no side (the grey bubbles) |
| **Stacked imbalance** | a bar that closed with 3 or more imbalanced rows in a row, by the footprint's rules (rows, %, difference, rows in a row, against an empty row). One alert a bar, naming every stack in it |
| **Price back in a stacked zone** | price coming back to a stack of this session or the one before that is still open |
| **Delta of a bar** | a bar whose buys less sells reach a number of contracts, or a percent of its volume (with at least so much volume) |
| **Cumulative delta** | the session's running delta crossing, above or below a value, or its own average (SMA or EMA of this session's closes) |
| **Delta divergence** | price at a new session high while cumulative delta is not at one, or a new low while it is not |
| **Volume for the time of day** | a bar with so many times the usual volume of the same bar of the day: the average of the last 10 days, as the Rel. volume indicator |

The dialog starts from what is on the chart: its timeframe, its hours, the footprint's own imbalance settings. **As this
chart's footprint.** says they are the same; if not, it says what differs and **Use them** takes the chart's.

- **Bars**: 5 seconds to 4 hours, and tick, volume, range and Renko bars (10 ticks or contracts and up, 2 for range and
  Renko). Volume for the time of day: 1 minute to 4 hours. On a chart it can't run on (a D chart) it takes 5 minutes and
  says so.
- **How often it would come** is said under the number, before you create it. A big trade starts at the size about 10
  trades reached in the last full session (*10 that size in Monday's session.*): the bubbles' own size (ES 25) comes
  hundreds of times a day. A delta starts at what 1 regular-hours bar in 10 of the chart reached (*About 8 a day in
  regular hours, 1 outside them, on this chart's bars.*). On another symbol or timeframe than the chart's the delta's box
  is empty: no number is guessed.
- **Try it on recent trades** runs exactly this alert, with its trigger, over the session before and this one so far, and
  says how often it would have fired. On a chart of that symbol the newest 300 are marked, outlined, until you press ✕ on
  the pill at the chart's bottom left (in a layout, on the chart you clicked last). Nothing is sent.
- **Near**: any price, a **daily level** or a **price**, within so many ticks (0: at it). For a big trade the trade's price
  counts, for the bar conditions whether the bar traded that close. The levels are the symbol's as they are at that moment;
  with none it stays silent and says so. Not for cumulative delta or a zone.
- **Hours**: **All hours**; **Tell me 08:30-15:00 only** (the all-hours chart's bars, sums and zones, told in regular hours
  only); or **08:30-15:00 bars** (an RTH chart's bars: sums, highs and zones start at the RTH open). A big trade has the
  first two. The hours are the instrument's own (CL 08:00-13:30).
- **Check** (delta, cumulative delta, volume): **Bar close**, or **Intrabar**: the first trade that meets it, once a bar. A
  stack and a divergence are checked when the bar is over only: a row can stop being an imbalance until then.
- **Trigger**: a big trade starts at **Once every 5 min**, the others at **Every time**. Every time is once a bar for the bar
  conditions; for a big trade each one, those within 3 seconds of a message gathered in one that counts them; for a zone each
  return, again once price has been **Re-arm after** ticks beyond it. With a wait each zone waits by itself. On bars that can
  last under a minute (seconds, tick, volume, range, Renko) every time is at most once a minute, a zone alert's zones together:
  Discord takes 30 messages a minute, and a bar every few seconds would hold up your other alerts.

**The rules in detail**

- A bar is judged when the next one opens, or 5 seconds after its end when no trade comes (the 16:00 close, a quiet market),
  by the feed's own time. So a NinjaTrader PC whose clock runs a few seconds behind loses no trade of the bar. A late trade
  still counts, and the bar is looked at once more unless it was told. A bar is told once and not corrected after.
- **A stack** is one of the footprint's: see [Footprint](CHARTS.md#footprint). A trade with no side takes the tick rule there,
  as in the chart's cells; from 10% of the bar's volume the message says how much. Delta, cumulative delta and divergence
  never count a trade with no side.
- **A zone ends** when a later bar trades through it (past its far side), or, with **When touched**, at the first touch, which
  is then its one alert. A trade that jumps over a zone is said as *traded through*. A zone price opens the session inside
  of counts as a return; one jumped over at the open does not.
- **Cumulative delta** starts at 0 at 17:00 CT (at the RTH open on RTH bars) and its average needs its number of bars of the
  session first. A new session crosses nothing.
- **Divergence**: a new session high whose bar closes with cumulative delta at or under its highest close so far, the last
  high at least 3 bars back (so one push is not told bar after bar; 1 tells each). A low the other way round. A high that
  only equals the last is none.
- Cumulative delta and divergence wait for the next session when more than 25% of this one's volume has no side (a night
  filled in from 1-minute history), and say so in the list.
- **A contract roll** clears the zones and their waits, the roll's own bar is never told, and divergence is off until the next
  session.
- After a restart, a gap fill or an edit an alert works out where it stands from the stored trades first and sends nothing
  from before. A bar that closed while the server restarted is still told when that is under 30 seconds ago. One that closed
  before you made the alert, saved an edit of it or turned it back on is not. More than 30 seconds late is not sent: the list
  counts those for an hour (*4 not sent: they came over 30 s late*).
- At most 12 on one symbol and 40 in all, on or off.

**On the chart** each one sent is a tag at its bar, on any timeframe: **B** big trade, **S** stack, **Z** back in a zone,
**Δ** delta, **C** cumulative delta, **D** divergence, **V** volume; under the bar in the up color for buys, over it in the
down color for sells, or in grey for neither. Several of one kind are one tag that counts them (*S×3*), and zoomed out the
bars whose tags would lie on each other share one. A big trade and a return to a zone also have a small arrow beside the bar
at their price (not when a side of one bar has more than 5). Hover a tag or an arrow (tap it on a phone) for the words of
every alert it stands for; the time in front is the chart's time zone's, the bar an alert names is by its time in Chicago. In
bar replay those after the replay's clock do not show. Deleting an alert or changing what it does takes its tags off the
chart; the messages stay in the log.

The zones an alert watches are faint dashed bands behind the candles, from their bar to the right edge, unless the chart's
own footprint draws the same ones. Their timeframe and ⏰ are named when there is room after the last bar.

**In the Alerts tab** the third line says what it is doing now: *now +420 (6%)*, *3 zones open: buy 6900.25–6900.75
(09:35), ...*, *6,120 now, usual 7,600 (10 days)*, or why it is silent: *loading…*, *waiting for the gap fill*, *no daily
levels now*, *quiet outside 08:30–15:00*, *3 of the 5 days it needs are stored*, *this feed's trades carry no side*.

The notifications read `ES big buy: 142 at 6912.25, 3 fills, 2 ticks from R1 6912.75`, `ES 5m bar 10:35: stacked buys
6900.25–6900.75 (3 rows)`, `ES back in the 5m buy stack 6900.25–6900.75 of 09:35`, `ES 5m bar 10:35: delta +1,420 (23% of
6,180)`, `ES 5m: cumulative delta +2,105 crossed above 2,000`, `ES 5m bar 10:35: new session high 6925.50, cumulative delta
+3,210 under its high of +5,480`, `ES 5m bar 10:35: volume 18,240, 2.4x the usual 7,600 (10 days)`. A bar is named by the
time it opened, CT.

API: `POST /api/alerts` with `{"symbol": "ES", "kind": "flow", "flow": {"type": "big", "min": 140, "side": "any"}, "repeat":
true, "every_min": 5}`. The types and their fields (what is left out starts as in the dialog, a big trade's `min`, a delta's
`n` and the bars' `spec` must be there):

| `type` | Fields |
|---|---|
| `big` | `min` 1 to 100,000, `side` any, buy, sell |
| `stack` | `spec`, `side`, `rows` 1, 2, 4, 5, 10, `ratio` 101 to 2000, `min_diff` 0 to 100,000, `empty`, `stack` 2 to 10 |
| `zone` | a stack's, `extend` through or touch; `rearm_ticks` 1 to 2000 beside `flow` |
| `delta` | `spec`, `unit` contracts or pct, `op` either, up, down, `n`, `min_vol` (pct), `on` close or bar |
| `cvd` | `spec`, `direction` cross, above, below, gt, lt, `against` `{"value": 2000}` or `{"avg": "sma", "len": 20}`, `on` |
| `div` | `spec`, `side` any, high, low, `back` 1 to 100 |
| `vol` | `spec`, `mult` 1.1 to 50, `days` 3 to 60, `on` |

Any but `cvd` and `zone` takes `near`: `{"levels": "all", "ticks": 4}` (or a list of level names) or `{"price": 6912.25,
"ticks": 4}`. `rth: true` is the RTH chart's bars, `tell: "rth"` told in regular hours only. `GET
/api/flow/hits?symbol=ES&start=…&end=…&limit=500` has those sent (the newest 20,000 are kept), `GET /api/flow/status` what
each is doing and the zones watched, `GET /api/flow/sizes?symbol=ES` the largest trades of the last full session, and `POST
/api/flow/check` with the alert's body is Try it.

### Interactive Brokers data: your devices and your private Discord channels

Interactive Brokers licenses its market data for your own use. So nothing worked out from it goes where other people
read it or where a server reads the text: never ntfy (its server reads every message), never a Discord channel others
can see. It goes to:

- your **app notifications**: each goes only to your own devices, encrypted for each one, and the push services pass
  it on without reading it;
- your **private Discord channels**: a channel only you can see. The alert channel (Connections > Discord) is one by
  its definition: its tick **Private channel: only you can see it** is on until you untick it. Another Discord alert
  channel counts once you tick it on its card (off until you do).


An alert is Interactive Brokers data when what fired it, or any number in its text, came from IBKR, as the app
records each value's source:

- **A future whose trades come from the Interactive Brokers futures feed** (Connections > Futures feed,
  [FEEDS.md](FEEDS.md#interactive-brokers-futures)): every alert on it, of every kind (price, drawn line, Daily
  levels, VWAP and profile levels, If/Then, indicator and channel alerts, order flow, AMT, the TPO prior POC, gaps).
- **A quote from IBKR**: a stock's, an index's or a formula's price alert checked on IBKR's quote (a formula's: any
  part's). The watchlist takes NinjaTrader's quote of a future first, then IBKR's, then Yahoo's, so a future only
  quoted (on a list, not charted) falls back to IBKR's while NinjaTrader is down: its alert is IBKR's then, and back
  on NinjaTrader's it goes everywhere again.
- **A price set on IBKR's data**: a price alert set or moved on a chart whose bars come from IBKR, or that draws
  volume profiles from IBKR's history (**Add alert at…** on a profile's POC, a drag on such a chart), or on a stock
  whose quote was IBKR's then. Its price may be one IBKR's data showed, so the alert stays IBKR's for good (an edit of
  it too), whichever feed quotes it later. The price an order flow alert is asked for **Near** counts as one. The Alerts
  tab says *app notifications and private Discord only (set on
  Interactive Brokers data)* beside it. A stock whose IBKR history is only stored here does not make its alerts
  IBKR's.
- **ES levels on SPX** lines worked out from IBKR's SPX bars (the basis), or checked on IBKR's SPX quote.

Such an alert:

- goes to your **app notifications and your private Discord channels only**: never to ntfy or another Discord
  channel, whatever channels are set. It shows and sounds on screen as any alert.
- says where it went under it in the Alerts tab's log: *Sent to your app notifications and your private Discord
  channel: Interactive Brokers data stays off ntfy and public channels.* (or *Sent to your app notifications: ...*,
  *Sent to your private Discord channel: ...*). One that did not take it is named: *Sent to your app notifications;
  your private Discord channel did not take it.*
- with neither set up (no device with app notifications, no private channel), sends nothing at all, and the log
  says why: *Nothing left this PC: Interactive Brokers data goes only to your app notifications and the Discord
  channels you mark private, and neither is set up (Connections > App notifications, or Private channel on a Discord
  channel). It stays off ntfy and public channels.* It never falls back to ntfy or another channel.

Every other alert (NinjaTrader's trades, Alpaca's, Coinbase's or Yahoo's quotes, FRED and EIA values, the calendar's
warnings) goes to every channel as before; a word alert on headlines keeps to its own rule ([above](#word-alerts-on-headlines)). The server log has a line for each IBKR alert with what made it IBKR's ("ZIM's quote came
from Interactive Brokers").

## Chart pictures to Discord

The camera button (or the chart's right-click menu) has **Post to Discord…**: the chart picture with a caption, to
the channel set in Connections > **Discord: chart posts** (with two or more, one menu item each). The picture is Save
picture's: the price pane's study names (top left on the screen) are left out of it. See
[Charts](CHARTS.md) and [Connections](CONNECTIONS.md).

On a chart of **Interactive Brokers data** it posts only to the chart-post channels you ticked **Private channel:
only you can see it** (Connections > Discord: chart posts): the menu names each one (**Post to <name>…**), with
*Interactive Brokers data on this chart: only to the channels you marked private.* under them. With none ticked it is
off (greyed), with the reason under it: *Off on this chart: Interactive Brokers data goes only to the Discord channels
you mark private (Connections > Discord: chart posts, Private channel), and none is.* That is a chart whose bars come
from IBKR (a stock, an index, a formula with such a part), one drawing volume profiles from IBKR's history, a future
whose trades come from the Interactive Brokers futures feed, or a chart with a compared line of any of these. The
server refuses such a post to another channel too. **Save picture** still works: the file stays on this device. So does
**Save data (CSV)**, with no Share… button.
Charts from NinjaTrader's feed, Alpaca or Yahoo post to any channel as before.
