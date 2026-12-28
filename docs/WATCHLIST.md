# Watchlists and symbols

Watchlists, symbol search, and the free data sets (FRED, EIA, COT, the economic calendar).

## Watchlist

Works like TradingView's. The first run loads a starter list (config/watchlists.json). After that the lists live in
the database and every open app sees edits at once. Two devices editing at the same moment both keep their
edits: each save of the lists has a version, and a save made on an older one (the other device saved first) is merged
into the newer lists and saved again. Where both changed the same thing (a list's name, a symbol's flag) the later
save's stands; a list deleted on one device and edited on the other stays; in a list both changed, the later save's
order, with the symbols the other added or removed, each in its own section.

- **Click** a symbol to chart it: the live futures (blue: ES, NQ, CL, GC, MES, MNQ) from NinjaTrader, anything else
  from free data (see "Symbol search and free data"). **↑ / ↓** walk the list and switch the chart; **Del** removes;
  letters still open the quick symbol switch.
- **+** searches the symbol database: type a ticker or a name (`apple`, `crude`, `10-year`), filter by type
  (Futures, Stocks, ETFs, Indices, Forex, Crypto, Economy), click a result or press Enter for the highlighted one. It
  goes below the selected symbol. Several at once with commas (`AAPL, ZN1!, EURUSD`) adds them as typed. TradingView
  names work: `ES1!` is ES's front month, `CME_MINI:ES1!` too, and formulas like `AAPL+MSFT`, `SKEW/VIX` or
  `FRED:DGS10-FRED:DGS2` are computed from their parts. A future and the stock whose ticker is its root are two
  symbols, each with its own quote, chart and details: `ZS1!` soybeans and `ZS` Zscaler, `ZM1!` soybean meal and `ZM`
  Zoom, `HE1!` lean hogs and `HE` Hawaiian Electric. A future charted live here owns its root alone, as the chart does: `ES`
  and `CL` are the E-mini and crude while those run. A root no stock has for a ticker (`6E`, `SR3`, `ZB`, `YM`: none in
  the stock listings the symbol search holds) is written `6E1!`, typed or in an older list, and its chart has the
  drawings of both names, live or on free data (those drawn on an older list's bare `6E` show on `6E1!`); a formula
  saved before that would be longer than 120 characters written so keeps its roots as they are.
- **Live or not**, the mark after each symbol: a green dot live (NinjaTrader, IBKR, Alpaca's IEX, Coinbase), **D**
  delayed (IBKR delayed data, or a Yahoo price minutes old: its futures and indexes run 10-15 min behind), a half moon
  for a market that is shut (its last trade over an hour old), **E** end-of-day data (FRED, EIA), **S** simulated.
  Hover it, or select the symbol, for the source and how old the price is. A **dim** row of NinjaTrader's: its prices
  have stopped, and the number is the last one that came ([the dot](CONNECTIONS.md#the-dot)).
- **Sections**: click a header to fold it; **⋯** on it to rename, add a symbol there, or remove it. **⋯** at the top
  adds a section.
- **Reorder**: drag a symbol or a whole section (mouse). Phone: **⋯ > Edit list**, then drag by **⋮⋮**. **Remove**: right-click a symbol (long-press on a phone), or Del on the selected one.
- **Sort**: click a header: Last, Chg, Chg%, or on its second line Vol, Ext and Ext% while they are on (again to
  reverse, a third time for the list's own order). Sorting is within each section; a symbol with nothing to sort by
  (Ext in the session, a future; Vol of an index or a formula) stays at the bottom. On a phone: **⋯ > Sort by**
  (Symbol, Last, Change %, and Volume and Ext hours % while they are on).
- **Right-click** a symbol: open chart, alert, color flag, add a section above, copy, remove.
- **Flags**: a color marks the symbol in every list. The five dots by the list name are the flagged lists, as on
  TradingView: click one for that color's symbols from all your lists (a quick list of what you're watching today),
  again to go back. Remove there takes the flag off; **Make a copy** (list menu) turns it into a list of its own.
- **Lists**: click the list name to switch, create, rename, copy, delete, **import a TradingView export** (in
  TradingView: the watchlist's **⋯ > Export list**, a .txt) or export one back.
- **Details** (bottom): price, change, previous close (a future's settlement, with when it was set), volume, quote time; today's range with the price on it and the
  open (after a holiday halt, a future's day has the halt's session in it, as its 1D bar does); for a US stock or
  ETF outside regular hours, **At close** with its close and **After hours** or **Pre-market** with the price, the move
  and its time (below); the 52-week range;
  performance over 1W, 1M, 3M, YTD and 1Y (Yahoo's daily bars); for a future its **Contract** line (below); for a
  stock its next earnings; the flag.
  Opening, alerts and removing are a click, a right-click and Del away. Click its header to fold it.
- Prices flash green or red as they tick, at most about once a second each: on a symbol that ticks several times a
  second the flash fades between them (the price and the change follow every tick).
- **Columns**: four, always at their full size: Symbol, Last, Chg and Chg%. **⋯** shows or hides Chg and Chg%, and
  **Volume**, **Ext hours change** and **Ext hours %**, which are a second, smaller line of each row, as on a phone:
  the volume under Last (dim), the pre-market or after-hours move under Chg and Chg%, with **pre** or **post** before
  it, green or red as the change is. The header gets the same second line (Vol, Ext, Ext%), to sort by them. A row
  with nothing for that line keeps one line: a future, or a stock in the regular session, with Volume off. On a phone
  the volume is on a third line under the name (**vol 19.76M**), beside the pre/post move. Kept per device (and in its
  workspace) like the rest; a choice saved by an older version loads as it was. Drag the panel's edge to make it
  wider.
- API: `GET /api/watchlists` gives `{lists, flags, names, version}` (each save's version is higher, across restarts
  and restores too); `PUT /api/watchlists` takes the whole document and `base`, the version it was edited on: a save
  since (another device's) makes it a 409, nothing saved: read the lists again and make the edit there. Without
  `base`, last write wins (as before versions). Every open app hears each save, its version with it.

### Pre-market and after hours (US stocks and ETFs)

As on TradingView, a US stock's or ETF's main numbers are its **regular session's** (08:30 to 15:00 CT, to 12:00 CT
on a half day), and a move before or after it is shown on its own:

- **Last**: in the session, the last price. Outside it, the **close** of the last regular session ("At close").
- **Chg** and **Chg%**: the regular session's change. In the session, from the previous close to the last price.
  After the close (after hours, overnight, a weekend or a holiday), that close against the close before it: the
  day's move, which no longer changes. In the pre-market (from 03:00 CT), still the last session's change, as
  TradingView shows it: the pre-market move is Ext's (below). (Before this, outside the session these mixed the
  session and the after-hours move together.)
- **Ext** (**Ext hours change** in **⋯**, under Chg): the move of the last trade since the close, in price, with its
  sign: `post -31.01`. **post** is after the close (after hours, and on until the next pre-market); **pre** is the
  pre-market of the next trading day, from 03:00 CT, measured from that same close.
- **Ext%** (**Ext hours %** in **⋯**, under Chg%): the same move in %: `post -9.24%`.
- Both are **off** until ticked in **⋯**. Both are **empty** during the regular session, when no trade has come since
  the close, and for anything that is not a US stock or ETF (futures, indices, currencies, crypto, formulas, FRED).
  Hover a cell for the whole line: `After hours 304.45 -31.01 -9.24% (17:41 CT)`.
- **Sorting** by Ext% on an earnings night puts the biggest after-hours moves at the top of each section.
- **Details** shows the same: At close 335.46 -1.20 -0.36%, then After hours 304.45 -31.01 -9.24% and the time of
  that trade (CT). Its **Prev close** is the close the change is from (in the pre-market, the one before the last
  session's).
- On a **phone** the move is a third line under the change and change %, only when there is one (the volume beside
  it, under the name, when Volume is ticked).
- The **top row** over the chart shows both for a stock outside regular hours ([CHARTS.md](CHARTS.md)).

Where the close comes from: IBKR (its last trade at or before the close, while connected then; else its daily bars of
regular hours only), Alpaca (its daily bar, which by Alpaca's word holds the regular session only; the app checks that
as it runs) or Yahoo (its regular close, and its
5-minute bars with the pre- and post-market for the trades after it). A server started after the close has it at once
from those. Until the close is known (normally seconds), a quote is shown as before. The trading days are NYSE's:
the app's holiday calendar (config/holidays.json) closes it on the US holidays and makes the day after Thanksgiving,
Christmas Eve and the day before Independence Day half days. Yahoo's after-hours time is to the 5 minutes when no
trade came in the last ones. Price alerts and the chart's last bar (with ETH) still follow every trade, extended ones
too.

### Futures: which contract is quoted

**A future charted here** (Connections > App > Instruments: ES, NQ, CL, GC, MES, MNQ and any you added) is quoted on
the contract the chart is on, from every source, so its row and its details always match the chart: the contract its
**Contract** setting gives (by volume, NinjaTrader's roll dates, or a fixed month). In a
roll week IBKR's and Yahoo's own front month can be the next contract already, on ES some 60 points higher: the row shows
the charted contract's price, change and settlement, never the next one's.

- **NinjaTrader** quotes the contract it forwards for the chart. A chart future another feed supplies (a feed plugin
  such as the IBKR futures one) is quoted by the add-on on its own roll dates: its quotes show only while that is the
  month the chart is on (and its settlement is not taken for the chart's contract while it is another month's).
- **IBKR** asks for the chart's contract itself (ES 12-26, not its front month), and when the chart rolls it drops
  that line and asks for the new contract at once, on the same connection. Connected again after a roll made while
  it was away, it asks for the new one.
- **Yahoo** is asked for that contract's own ticker (`ESZ26.CME`, `CLF27.NYM`, `GCG27.CMX`, `ZNH27.CBT`), not `ES=F`,
  Yahoo's own front month, which does not say which month it is (in a roll week it can have the next
  contract's price under the old one's name).
- **Any other source** (a quotes feed plugin) shows only when it names the month its quote is of (FEEDS.md).
- A quote of another month, or of a month its source does not name, is left out: never shown as the chart's, nor
  holding the row from a source that has the right one.

**When the chart rolls** (its Contract roll), the row switches at the same moment: the old contract's price goes
(the row shows no price, and Details says "No quote of ES 03-27 yet") until a source quotes the new one, usually
within a second (IBKR, or NinjaTrader once the new contract trades) or at the next Yahoo round. A change is never worked out across two contracts: right
after a roll NinjaTrader's quote still carries the old contract's last price until the new one trades, and the old
contract's prior close until it has the new one's; neither is used. The new contract's change is from its own
settlement once known, else its own previous close. The chart's header change (from the same quote) follows too.

Before the chart has named its contract (a new install whose feed has not connected yet) there is nothing to tell
months by: every source's quote shows as before, its Contract line naming the month the source quoted.

**A future that is not charted here** (`ZN1!`, `SR31!` in a list) is quoted as before: each source's own front month
(NinjaTrader's roll dates, IBKR's front month, Yahoo's `=F`).

**The Contract line** in Details names the contract the price shown is of:

- `ES 12-26 · the chart's contract, rolls by volume` (or `on NinjaTrader's dates`, `fixed: 03-27`): a future charted
  here, quoted on the chart's contract.
- `ES 03-27 · the chart's contract, rolls by volume · no quote of it now (left out, another month: NinjaTrader's ES
  12-26)`: no source has a quote of the chart's contract right now; the sources quoting another month of it are
  named, and their prices are not shown.
- `ZN 03-27 · NinjaTrader's front month (its roll dates)`, `ZN 06-27 · IBKR's front month`: a future that is not
  charted here, the month the source quoted. `Yahoo's front month (it does not say which month)`: Yahoo's `=F`.

Quotes, best source first (Details shows which one a quote came from):

1. **NinjaTrader** for futures: the add-on quotes the front month of every `XX1!` in your lists, if your NinjaTrader
   data connection carries it (CME, CBOT, NYMEX, COMEX; not Eurex/ICE/HKEX/OSE). Re-copy `TatankaChartFeed.cs`
   and press F5 once for this. Its quotes stop when a future's market data does (a minute with none, the data
   connection lost, Market Replay or the Simulated Data Feed connected; add-on 17): IBKR or Yahoo takes over. A
   future it quotes moves to the next contract on NinjaTrader's roll dates, and the add-on tells the server, which
   then drops the old contract's settlement and starts that future's alerts afresh. Add-on 22 also names the contract
   each time it connects (a roll while NinjaTrader was closed counts too), and sends none of the old contract's prices
   after the roll. A future charted here is quoted on the contract it forwards, the chart's (above).
2. **IBKR** (Connections, or `CHART_QUOTES_FEED=ibkr,yahoo`; TWS or IB Gateway running): stocks, ETFs, FX, US indices,
   crypto, futures (a future charted here on the chart's contract, any other on IBKR's front month, each quote
   naming its month); also the charts' history (below). A future only as `XX1!`: `BZ1!` is never quoted as Kanzhun's
   stock `BZ`, nor `BZ` as the future. **Alpaca** (free account; Connections): US stocks and ETFs in real time from IEX. **Coinbase** (no
   account; Connections): crypto in real time; its change is from the day's open at 00:00 UTC, as TradingView counts a
   crypto day. When two of these have a symbol, the one quoting it keeps it while it quotes; IBKR's delayed data comes
   after Alpaca's and Coinbase's. IBKR's data goes only to your own devices and the Discord channels you mark private: an
   alert checked on an IBKR quote (a future's too, while IBKR fills in for NinjaTrader) goes to your app notifications
   and your private Discord channels only, never ntfy ([ALERTS.md](ALERTS.md#interactive-brokers-data-your-devices-and-your-private-discord-channels)).
3. **Yahoo Finance**, the backup and the default until IBKR is set up (`CHART_QUOTES_FEED=yahoo`, no account): stocks,
   ETFs, indices (SPX = ^GSPC, DXY = DX-Y.NYB, KOSPI = ^KS11, ...), yields (US10Y = ^TNX), FX (EURUSD=X), crypto
   (BTC-USD) and US futures (ES=F; a future charted here as the chart's contract, ESZ26.CME). Its quotes can lag
   10-20 minutes, so it only fills a symbol that NinjaTrader or IBKR has not quoted in the last 2 minutes. A future you chart never stays behind its own trades: when neither quotes it but its trades arrive, its row shows the last trade, live, with its change as before. Every 15 s (`CHART_YAHOO_POLL_S`). Its previous close is the close of the
   trading day before the latest price's (worked out from its daily bars; a future's trading day is CME's, so from
   the 17:00 CT open its change is from the day that just closed, not the one before). Futures with no Yahoo twin (FDAX, NCF) show
   **—**, FTUK1! the FTSE 100 index and HSI1! the Hang Seng index; `config/yahoo.json` maps any symbol to a Yahoo ticker
   you choose (a future as `FDAX1!`, or by its root, `FDAX`, as before). Yahoo's free endpoints are unofficial and
   can change; `/api/health` shows its last error.

**A stock's, ETF's or index's change is from its previous close**, the quoting source's, for the quote's trading day:
a US stock's runs from midnight New York (its pre-market, session and after-hours are one day), so yesterday's
reference is never carried into today's. Outside the regular session a US stock's or ETF's Chg and Chg% are its last
session's (Pre-market and after hours, above). IBKR sends no previous close for some tickers (a price and no Chg); such a
quote takes the one another source gave for that day (Yahoo or Alpaca before IBKR took the symbol over), else the
server asks Yahoo's daily bars for it (the close before the quote's day), once per symbol a day, up to 20 symbols a
request, in the background, whether or not Yahoo's quotes are on; the price stays the source's. A currency pair or
crypto (days from the 17:00 New York roll and 00:00 UTC) takes one another source gave that day, and is not asked.
`/api/health` shows `close_fill` (asked, filled, errors).
**A future's change is from its latest settlement**, as its exchange sets it, counted from the market's next open
(CME's 17:00 CT Globex open; Friday's from Sunday's), as TradingView: after the 15:00 settlement ES still shows the
day's change until 17:00, then the new session's. CBOT grains count theirs from their 19:00 CT evening open instead.
Each market's settlement window is in `config/settlements.json`, in the exchange's own time (E-mini S&P: the
volume-weighted average of the trades from 14:59:30 to 15:00:00 CT, to the tick). A future charted here (its trades
stored) gets it worked out from its own trades the exchange's way a minute after the window (again when a gap fill
brings more of them); one only quoted gets the settlement its exchange published, through NinjaTrader (add-on 9). The
day's may not be published yet in the 30 minutes after its window: after a day missed (the PC off, NinjaTrader's data
connection down), the one NinjaTrader holds as it comes back in that time is taken as the day before's, and the next
change as the day's (add-on 22 tells the one it held from a change it heard live). On a
CME holiday: none on a halt or closed day; on an early-close day (the day after Thanksgiving, Christmas Eve) at the
time CME sets (12:00 CT for equity index, Treasuries, FX and grains; energy and metals as usual the day after
Thanksgiving, earlier on Christmas Eve). Without one, or with one older than the settlement before the latest (no
trades stored in the window, no word from NinjaTrader), the source's previous close. After a contract roll the old
contract's no longer counts: the new one's from NinjaTrader, else the new contract's previous close from its source,
until the new contract's own trades settle a window. A micro charted here takes its E-mini's while both are on the same contract
month; each rolls by its own volume, so between the two rolls the micro has its own. A micro only quoted (MCL, QM or
MGC in a watchlist) follows NinjaTrader's roll dates, so while its E-mini is charted it may be on another month: it
has its own, the settlement NinjaTrader publishes for it. With both only quoted, the micro takes its E-mini's.

| Markets | Settlement window |
|---|---|
| ES, NQ, RTY, YM, EMD, NKD, NIY (micros take their E-mini's) | 14:59:30-15:00:00 CT |
| ZT, ZF, ZN, TN, ZB, UB; 6E, 6J, 6B, 6A, 6C, 6S, 6M, 6N, M6E | 13:59:30-14:00:00 CT |
| SR3, ZQ | 13:59-14:00 CT |
| BTC, ETH (MBT, MET take theirs) | 14:59-15:00 CT |
| ZC, ZS, ZW, ZL, ZM, KE, ZO, ZR (counted from their 19:00 CT evening open) | 13:14-13:15 CT |
| LE, HE, GF (counted from their 08:30 CT open) | 12:59:30-13:00:00 CT |
| CL, NG, RB, HO, BZ (MCL and QM take CL's, QG takes NG's) | 14:28-14:30 ET |
| GC 13:29-13:30, SI 13:24-13:25, PL 13:03-13:05, HG 12:59-13:00, PA 12:58-13:00 (MGC, SIL, MHG take GC's, SI's, HG's) | ET |
| FDAX | 17:29-17:30 Frankfurt |
| FTUK (ICE FTSE 100), NCF (ICE Newcastle coal) | 16:28-16:30, 16:05-16:15 London |

4. **FRED** and **EIA** series (`FRED:DGS10`, `EIA:PET.WCESTUS1.W`): the latest value and its change from the one
   before, with the date it is for. They publish at most daily (EIA weekly); the app asks again every few hours.

## Symbol search and free data

The **symbol button** (top left), or typing on the chart, opens the symbol search; the watchlist's **+** uses the same.

It searches a database the server keeps:

- **Every US-listed stock and ETF**, from Nasdaq Trader's symbol directory, refreshed daily (about 10,000).
- **Futures** roots (`ES1!` … `ZN1!`, `6E1!`, `KC1!`), **indices** (`SPX`, `VIX`, `DXY`, `US10Y`, `DE40`),
  **forex** pairs, **crypto** (built in, plus Coinbase's list daily) and about 90 popular **FRED** series.
- **The feeds you connect** add theirs, daily and at once when the connection is saved: Alpaca's full asset list
  (with its keys, OTC stocks too), Finnhub's US symbol list, your own `DATA:` series, and any feed plugin that lists
  symbols. A feed turned off takes its symbols with it.
- A search that finds little asks **Yahoo Finance** (international stocks, funds, more indices) and keeps what it
  finds, so the database grows as you use it. With a free **FRED API key** (`FRED_API_KEY` in `.env`; get one at
  fred.stlouisfed.org > My Account > API Keys) the search finds all 800,000+ FRED series the same way.

**Connections > Data > Symbol list** shows how many of each type it holds and every source with its count and
when it was last updated; **Update now** asks them all again.

More free data, no account:

- **Economic calendar** (the **Calendar** tab): this week's and next week's releases (CPI, payrolls, FOMC, PMIs,
  claims, …) with impact, forecast, previous and actual, from ForexFactory's weekly feed. Filter by impact and
  currency. **Warn me** sends a warning to your alert channels a few minutes before the events you pick (by default
  high-impact USD). **Studies > Economic events** marks them on the chart as dashed lines.
- **Major earnings** (same tab, blue dots): the next two weeks' reports from Nasdaq's public earnings calendar,
  read every 6 hours. Shown: companies at or over a market cap (**Earnings ≥ $200B** by default; 5 to 10,000) plus
  any tickers you type in the box next to it (e.g. `PLTR HOOD`). Each row: **BMO** (before the open) or **AMC**
  (after the close), ticker, company, EPS estimate, market cap, fiscal quarter. Shown with USD or All. Nasdaq gives
  no exact time, so the chart's line sits at 06:00 CT for BMO and 15:05 CT for AMC (reports at the same time share
  one line). If Nasdaq turns the server away, even for some of the days, the tab says so and keeps the last list.
  The **Earnings** button next to High / Medium / Low shows or hides them (list and chart, per device).
- **Headlines** (the **Calendar** tab, **Headlines** at its top): news headlines, newest first, each with its time, its
  source and the tickers it is tagged with. A title opens the article in a new tab; a ticker puts it on the chart.
  - **Sources**: Alpaca's news (Benzinga; most of the headlines, free with its keys in **Connections > Quotes > Alpaca**)
    and the US agencies' own feeds: Federal Reserve press releases and speeches, BLS, BEA and EIA; also EIA's Today in
    Energy, Treasury auction results and SEC press releases, off until you tick them. ⚙ lists them, with when each was
    last read or why it was not. No web page is read or searched, only feeds made for programs, every minute (Alpaca) to every hour.
  - **Your own feed**: ⚙ > **Your feeds** takes the address of any RSS or Atom feed. It is read once before it is kept, so
    a wrong address says so at once. Addresses on your own network are refused. Removing it takes its headlines out, but
    not those another source carried too.
  - **What you see**: the first button, named after the chart's symbol, keeps the headlines about it (on at first, and it
    follows the chart). **My words** keeps those with one of your words, which are marked in gold in every title. Then the
    source, and the search box: `fed cut` finds both words, `"rate cut"` the phrase, `-waller` leaves one out.
  - **About this chart**: official releases for its market, a word in the title (for ES: Fed, CPI, tariff, S&P 500 and so
    on), its own ticker (SPY for ES), or its biggest companies. ⚙ shows the words, to change as you like, and how many
    headlines the last 24 hours had with and without the biggest companies. A symbol with no words, such as corn, shows all,
    and a line says so.
  - **Times** are the chart's time zone. `~9:15`: the source gives no time, and that is when this app first saw it. `day`:
    the source gives only the date.
  - A **gold bar** at a row's left: it came in since you last looked at the list on this device. New ones appear at the top
    by themselves; scrolled down, the list stays where it is and a button says how many are new. The line at the bottom
    says when the sources were last read, how many do not answer, or that reading is off.
  - Headlines are kept 7 days (3 to 30 in ⚙) and are not in backups. The same story from two sources is one row.
  - In bar replay the list shows only what was out by the replay clock, and says which time that is.
  - Also: [marks on the chart](CHARTS.md#studies) and [word alerts](ALERTS.md#word-alerts-on-headlines), both off at first.
  - `docker compose exec chart python -m chartsrv.headlines check` reads every source once and prints what it found, with
    no key or address in it. It changes nothing.
- **Commitments of Traders** (Indicators > **COT**): the CFTC's weekly net positions of commercials, large
  speculators and small traders, in a pane under the chart, for ES, NQ, RTY, YM, CL, NG, GC, SI, HG, the Treasury
  futures, currency futures and grains (none on a stock's chart: `ZS` is Zscaler's, `ZS1!` soybeans'). Each week
  appears at its Friday 3:30 pm ET release, never before.
  `config/cot.json` adds a market (`{"codes": {"ROOT": "<CFTC code>"}}`).
- **EIA** energy data (`EIA:PET.WCESTUS1.W` crude stocks, Cushing, gasoline, distillates, production, refinery runs,
  natural gas storage; search "EIA"): watchlist values and weekly charts. Needs EIA's free key (Connections > EIA).

**Formula charts**: type a formula in the symbol search and press Enter, or click one in the watchlist:
`VIXM/VIXY`, `VIX9D/VIX`, `ES1!/NQ1!`, `(GC1!/SI1!)*100`, `AAPL+MSFT`, `FRED:DGS10-FRED:DGS2` (the watchlist's
formulas: + - * / and parentheses over symbols and numbers, up to 10 symbols). The server works it out bar by bar from
each symbol's bars at the chart's timeframe: a future charted live here from its own chart (the stored trades), any
other symbol as its free-data chart gets it. The first symbol's bars set the times; another's value at each is its
bar opening then, or its last close before (a stock's 09:30 hour against a future's 09:00, a holiday one side has).
High and low are each bar's open and close (the symbols' highs don't come at the same moment), as TradingView draws a
spread; no volume. Indicators, drawings and Compare work on it as on any chart; the last bar moves with the symbols'
quotes between refreshes (as the watchlist works the formula out), and the legend says **formula**. Time bars only (a
formula with a FRED or EIA series: days and longer). Price alerts work on formula and stock charts, on their quotes
(ALERTS.md); level, study, If/Then, indicator and drawn-line alerts run on the live futures.

Each free-data chart runs on its own exchange's clock: US stocks on New York's (regular hours 09:30-16:00 ET),
crypto on UTC around the clock, currencies on the 17:00 New York roll, other markets on their exchange's zone (from
Yahoo). Session breaks fall where that market's day starts (crypto at 00:00 UTC, not 17:00 CT), and **Exchange** in
the clock's time zone menu means that exchange. On a stock chart the **ETH/RTH** chip works as on the futures: ETH adds
the pre- and post-market (4:00-20:00 ET; Alpaca and Yahoo), RTH shows regular hours only.

Charts for symbols with no live feed here come from the best source that has them, and the legend says which. Every one
takes any minute or hour timeframe up to 24h (1m, 3m, 7m, 2h, 4h, …) and N days, weeks or months (2D, 2W, 3M), built
from the source's nearest shorter bars: minutes and hours counted from the regular open (9:30 ET for a US stock or
index, a stock's from 4:00 with ETH), or where the market's day starts (17:00 New York for FX, 00:00 UTC for crypto,
17:00 CT for futures), as on TradingView; crypto's N days are calendar days, as it trades every day. While a chart is
open its symbol is quoted like a listed one (no need to add it to a list), so the last bar follows the live price
between polls (not the simulator's invented one, which stays in the watchlist); with RTH on, a stock's pre- and
post-market trades stay off its bars. An indicator's **Timeframe** works on these charts too (an RSI of AAPL's 1-hour
bars on its 5-minute chart, a FRED series' 1W on its daily chart): that timeframe's bars come as its own chart gets
them, from the same source, closing on the exchange's clock
([INDICATORS.md](INDICATORS.md#higher-timeframe-timeframe-and-wait-for-timeframe-closes)). The legend lists the
indicators on the price pane, as on a future's chart.

1. **IBKR** (TWS or IB Gateway connected; Connections > Interactive Brokers): stocks, ETFs, US indices (SPX, VIX,
   NDX, RUT), FX, crypto, and futures not charted live here (as `ZN1!`). Its history and real-time quotes need the
   symbol's market data subscription at IBKR (US stocks and ETFs: the US securities bundle; SPX, VIX and the
   yields US05Y, US10Y, US30Y, from Cboe's FVX, TNX, TYX: Cboe Streaming Market Indexes; Cboe's are ten times the
   yield, TNX 42.5 for 4.25%, so IBKR's quotes and bars of them, and of IRX, are divided by 10: in percent, as
   Yahoo's ^TNX); without one it says nothing and the next source charts it, IBKR asked again 10 minutes later.
   A chart asks IBKR for about 2000 of its bars, which it sends in seconds (a 1h chart: about 7 months back; a stock's
   4h with ETH, from hourly bars from 4:00: about 6); a longer span (a year of hourly bars) can take TWS over 25 s.
   IBKR is waited for 10 s at most: when its history doesn't come, the next source charts it and that chart's
   requests go there for 5 minutes, then IBKR is asked again.
   Legend: **IBKR real time** (**IBKR delayed** with `IBKR_MARKET_DATA_TYPE=3`). New bars every 15 s.
   **Post to Discord** of an IBKR chart goes to a chart-post channel you ticked private only, and a price alert set on
   it goes to your app notifications and your private Discord channels only
   ([ALERTS.md](ALERTS.md#interactive-brokers-data-your-devices-and-your-private-discord-channels)).
2. **Alpaca** (US stocks and ETFs, intraday, its free keys set; Connections > Alpaca): history is the consolidated
   tape (every exchange's trades and volume) up to 15 minutes ago, which the free plan allows; the last 15 minutes
   are IEX's trades, live, so their volume is a small slice. With Alpaca's paid plan (Data: SIP) all of it is the
   consolidated tape. Legend: **real time**. Up to 6.5h bars; longer ones and daily bars come from the next source.
3. **Yahoo Finance**, the backup: stocks, ETFs, indices, forex, crypto and other futures, delayed (15-20 min for
   most). It keeps 1-minute bars 7 days, 2- to 30-minute bars 60 days and hourly bars 2 years, so a 3m chart (from
   1m) reaches back 7 days, a 10m one (from 5m) 60 days, a 2h one (from 1h) 2 years. A US stock's 1h and longer hours
   with ETH come from 30 minutes (its hourly bars with the pre-market don't meet 4:00), so 60 days. New bars every
   30 s (2 min on daily bars). Legend: **delayed**. A future's daily bars are its trade dates, as the live futures'
   (17:00 to 16:00 CT): read after the 17:00 CT open, Yahoo's answer ends with the evening session as a row stamped
   with its last trade's time, which still has the day just closed's date in New York; that row is the next trade
   date's bar, so the day that closed keeps its own close, high and low (it used to take the evening's). For
   developers: `feeds/yahoo.py` `daily_date` dates each row (`trade_date`: CME's trade date of a moment), for
   `ext.parse_yahoo_chart` (charts, the details panel, a new future's older days) and the quotes' previous close.
- **While a chart loads** (a tab, a symbol from the watchlist or the search, a layout's chart, and on a free-data
  chart another timeframe or ETH/RTH too) the bars it showed before go at once: the legend and the chart say
  **Loading…** and the header shows no price, never the last symbol's bars or price under the new name. Each source is
  waited for a limited time (IBKR 10 s, Alpaca 15 s, Yahoo 20 s), so an answer comes within 60 s even when one
  hangs. With none, the chart says why, source by source ("No QQQ bars from IBKR (no answer in 10 s), Alpaca (no
  bars) or Yahoo: …"); a timeout, a source that didn't answer (Yahoo or FRED down, no internet) or a server error is
  asked again 15 s later. A poll answered by another source (IBKR too slow, or back) loads that source's bars in
  full, and the legend names it.
- **FRED series** (`FRED:DGS10`, `FRED:CPIAUCSL`, `FRED:UNRATE`, `FRED:T10Y2Y`, `FRED:WALCL`, …): a line, in 1D, 1W
  and 1M, from FRED's public CSV; no key needed. Kept in the database, asked again every few hours.
- Your own indicators (EMA, RSI, MACD, …), drawings and chart settings work on them. The Tatanka studies, VWAP,
  profiles, footprint, big trades, fills and replay need this app's own futures trades, so they stay on the live
  futures charts. Price alerts work here, on the symbol's quotes (ALERTS.md); level, study, If/Then, indicator and
  drawn-line alerts need a live future's trades.

`CHART_SYMBOLS_ONLINE=0` keeps the server from reaching Nasdaq Trader, Coinbase and Yahoo's search (the built-in
symbols still search). `/api/symbols/status` shows how many symbols of each kind it has and when it last refreshed.
