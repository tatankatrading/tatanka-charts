# Connections, instruments, backups

Every feed, key and alert channel, the chart instruments, branding and backups: the dot at the top right.

## Connections

The **dot** at the top right ([what it says](#the-dot)) opens **Connections**: every data feed, data key and
alert channel, with its state (green working, yellow waiting, red failing, grey off) and a **Test** button that
tries what you typed before you save it. **Save** applies at once: that feed restarts, the others keep running.

**More feeds** (other brokers, data vendors, a program of your own): [FEEDS.md](FEEDS.md). Interactive
Brokers futures, Databento and "Your own program (TCP lines)" are under the **+** of Futures feed; each supplies the
instruments in its **Futures** field, NinjaTrader the rest. Anyone can add a feed as a small Python file in `feeds/`.

It is one list per kind: **Futures feed**, **Quotes**, **Data**, **Alerts and Discord**, **App**. Each folds open or
shut (tap its name; it stays as you left it); folded, it shows what is on. The main connections are always listed;
the **+** on a list adds the others (ntfy, Heartbeat) and **more than one** Discord alert channel, Discord chart-post
channel or ntfy topic, each with its own name. Every alert goes to every alert channel. With two or more chart-post
channels, Post to Discord asks which (one menu item each). **Delete** removes an added channel; **Remove from list**
clears and turns off one that isn't a main connection. A feed added with **+** stays on its list, on or off, until
**Remove from list** deletes its settings.

| Connection | What it gives | Account |
|---|---|---|
| NinjaTrader | live futures trades, gap fill, futures quotes, fills and positions | your NinjaTrader; the add-on's token here |
| Interactive Brokers | watchlist quotes and charts (history, real time) of stocks, ETFs, indices, FX, crypto, other futures; first for charts, Yahoo behind it; the history a stock's volume profiles are built from (below) | IB Gateway or TWS, API on (read-only), from Docker its address under Trusted IPs ([FEEDS.md](FEEDS.md)); IBKR market data subscriptions |
| Alpaca | real-time US stock and ETF quotes (IEX; SIP with a paid plan), and news [headlines](WATCHLIST.md#symbol-search-and-free-data) | free at alpaca.markets: API key ID and secret |
| Coinbase | real-time crypto quotes | none |
| Yahoo Finance | backup quotes for everything; charts of symbols no other feed has | none |
| FRED | economic series; with a key the search finds all of them | key optional (free) |
| EIA | weekly petroleum and natural gas data | free key from eia.gov/opendata |
| Jigsaw daytradr | your trades placed in Jigsaw daytradr, in the Journal and on the chart ([below](#jigsaw-daytradr)) | none: it reads the log Jigsaw writes on the same PC |
| App notifications, Discord, ntfy, Heartbeat | alert delivery (see [Alerts](ALERTS.md)); an alert on Interactive Brokers data goes to the app notifications and the Discord channels you mark private only | |

**Data from Interactive Brokers goes only to your own devices and the Discord channels you mark private.** Whatever
comes from the Interactive Brokers quotes connection or the Interactive Brokers futures feed (a quote, a chart's bars,
a stock's volume profiles, a future's trades) never goes to ntfy or to a Discord channel others can see. Each Discord
card (Discord, another Discord channel, Discord: chart posts) has a tick **Private channel: only you can see it**: on
for the alert channel (a private channel by its definition) until you untick it, off for every other until you tick
it.
An alert on Interactive Brokers data goes to your app notifications and your private Discord channels, and its log says where it went (or why nothing left
the PC, with neither set up); **Post to Discord** on a chart of it lists only the chart-post channels ticked private
([ALERTS.md](ALERTS.md#interactive-brokers-data-your-devices-and-your-private-discord-channels)). The other feeds' alerts and charts go
everywhere as before.

### Interactive Brokers: history for a stock's volume profiles

A stock or ETF charted from IBKR can carry the Tatanka volume profiles (AAVP, PVP, SVP: [INDICATORS.md](INDICATORS.md)).
They are built on the server from stored bars, so the app fetches that stock's history from IBKR, on the IBKR quotes
connection (its client ID, 31 by default), and keeps it in `chart.db`:

- **Only when a profile is on it**: on the chart open now, or one that asked before (kept wanted for 30 days, so it
  goes on loading with the chart closed and after a restart). Never for the symbols of the watchlists.
- **How far**: as far as the profiles on it read (PVP's Profiles to keep periods, AAVP's anchor, SVP's Sessions to
  retain, and a week more), in tiers: 1-minute bars for the last `IBKR_MINUTES_DAYS` (365), 30-minute bars for the
  three years before, daily bars further back, at most `IBKR_HISTORY_YEARS` (20; 0 turns it off). A Weekly PVP keeping
  20 takes 21 weeks of minutes; a Yearly PVP keeping 10 takes 10 years.
- **Requests**: a week of 1-minute bars, a month of 30-minute bars or up to ten years of daily bars each, one at a time,
  in the background: the newest week of minutes first, then the daily bars, then the minutes and the 30-minute bars
  by turns, each newest first. IBKR's historical data limits are kept (no more than 60 requests in any 10 minutes,
  none identical within 15 seconds, fewer than 6 of one contract within 2 seconds): the charts' own IBKR requests on
  the same connection are counted and never held, and the history leaves them room (its own under 50 less the
  charts' rate in any 10 minutes, at least 9 seconds apart). After a "pacing violation" it waits 10 minutes.
- **How long**: 21 weeks of minutes about 3 minutes, a year about 8, ten years about 14, beside a D chart. Beside an
  IBKR 1-minute chart, which polls 40 times in 10 minutes, it takes its turn: a year then takes about 50 minutes.
  After that it is at once, and kept current: while the chart is open, the minutes since the newest stored one are
  asked again every 2 minutes during the stock's trading hours (03:00-19:00 CT on NYSE's days).
- **Stored**: the minutes in `bars_1m` under the chart's symbol, as a future's (no up and down split: IBKR's bars have
  none), the 30-minute and daily bars in `bars_coarse`, and what was asked for, by tier, in `bars_source` (source
  `ibkr`); never over a futures feed's minutes, never for an instrument. A stock whose ticker becomes a future's root
  (added on Instruments) has its IBKR bars removed. Market data: in no backup, removed by `wipe_market_data`.
- **Needs**: the stock's market data subscription at IBKR. Without it IBKR refuses, and the profile's notice says so.

Nothing is sent anywhere new: the bars stay in `chart.db` on this PC and are drawn on this app's charts. A price alert
set at one of their prices ("Add alert at…" on a profile's POC) goes to your app notifications and your private
Discord channels only, never ntfy, and **Post to Discord** on a chart drawing such a profile goes to a chart-post channel
you ticked private only ([ALERTS.md](ALERTS.md#interactive-brokers-data-your-devices-and-your-private-discord-channels)).

**Branding** (App, above Updates) sets the app's name (header, sign-in, browser tab, Discord chart posts: "<name> Charts")
and its logo (a PNG, JPEG or WebP up to 200 KB; about 28 px high in the header; chart pictures carry it too), and
whether chart pictures say "Powered by Tatanka Charts" (on by default). Tatanka's by default; **Defaults** puts those
back. It applies on every device at once and is in the backups.

**Check all** (top of Connections) tries every connection in use at once (alert channels get a test message) and
**Copy report** copies the result, with no keys or URLs in it. The same from the PC, also with the login on:

```
docker compose exec chart python -m chartsrv.check
```

Values saved here win over `.env`; **Use .env** forgets the saved one, **Clear** turns a key or URL off whatever
`.env` says. Keys, tokens and URLs are kept in the server's database (`chart.db`), never shown again (the NinjaTrader
token only goes into the add-on downloaded from its card, or the `tatanka_token.txt` you write on the NinjaTrader PC:
[NINJATRADER.md](NINJATRADER.md)) and never logged. The trade feed stays the simulator when
`.env` says `CHART_FEED=sim`, so invented and real trades never mix. The NinjaTrader port (`CHART_NT_PORT`, 8801) is set in `.env`
and `docker-compose.yml` (Docker publishes it: change both). Read-only everywhere: the app never sends an order to any of them.

### Jigsaw daytradr

Jigsaw daytradr writes every order and position change to a text file a day: `Ex 2026_12_22.csv` in `Jigsaw
Trading\TradeLogs` in your Documents. The server reads those files (never more: it does not talk to Jigsaw and can place,
change or cancel no order) and puts your fills in the [Journal](CHARTS.md#the-journal) and on the chart, beside
NinjaTrader's. In Docker it sees your Documents through `DOCUMENTS_DIR` in `.env`, read-only ([DATA.md](DATA.md)).

**The first time.** When the folder is there the server finds it within a minute, reads every file, and the Journal tab says
`Jigsaw trades found`. **Nothing counts until you choose.** The card (Connections, **Data**) lists every account of the
logs with what its last day came to, so you can hold it against your statement. Those whose name says simulated (sim, demo,
paper, practice, playback, replay) start unticked. **Use these** puts the ticked ones in the Journal and on the chart, with
all their history. An account that turns up later asks too, and counts only once you say so.

**From then on** the server looks for new lines every 2 seconds, so a fill shows within about 3. Each account's row has its
fills, its dates and its last day: contracts closed, gross, costs, net. Unticking one takes its trades out at once and
deletes nothing. The switch **On** at the top does the same for all of it.

**What it says when something is wrong.** One amber line in the Journal tab, with a button to the card:

- **The log can't be read** (the folder is gone, the file is locked) for a minute: what was read before stays, and it is
  tried again every half minute. Nothing is lost: the file is read on from where it was.
- **Lines not understood**: never guessed at, so a trade may be missing. **Show** lists them with the reason and the line
  itself. **Seen** takes the count back to 0; the lines stay unread. In the same list: a line that closes a position bought
  at another price than your fills say (`it says this position was bought at 7000, the lines before it say 6959`). An exit
  and a new entry of the same size are missing before it, and the P&L of that trade is not right.
- **A future it does not know** (`EP is`): choose which one it is. Its trades are left out until then.
- **Trades some hours off**: the PC's clock is not the one set. The card says by how much, with a button to put it right
  (**Use New York**). Then every log is read again, and checked again.
- **Fills that are in two accounts**: see below.

**Prices before Nov 16, 2026.** Until then Jigsaw did not write what a market or a stop order was filled at:

- **The order's limit in its place** (Nov 2026). Such an order goes to the exchange with a limit, 5 points past the price on
  ES and MES, 15 on NQ and MNQ, and the log had that. The app takes it off again; a stop counts at its stop price (the real
  one may be a tick or two worse). The account's row says how many prices were worked out. On another future the distance is
  not known, and it is as in the next line.
- **No price at all** (2024 and 2025). No P&L can be made of that, so the account counts from the day after its last such
  fill, and its row says so. One with nothing after it is left out whole.

From the first market order with a price of its own on, the log's prices are taken as they are.

**Positions put right.** A fill made while Jigsaw was closed (a stop at the exchange) is not in its log. The next position
line shows it: the trade open there ends as **exit unseen** (out of P&L and win rate), and a position held goes on at the
log's average price, so the trades after it are right. A position from before the logs begin is known the same way: the
trade that closes it has the log's average as its entry, and the Journal says "before" at its time. The card counts these
and lists them under **Show**.

**One account in two programs.** When you trade one account in Jigsaw and NinjaTrader reports it too, a fill both have counts
once (NinjaTrader's is kept), and one that only Jigsaw has is added to it. The app knows them by the name: `1234567` in
`1234567@Broker`. When the names do not say so but nearly all fills are in both, the card asks: **One account** or **Two
accounts** (trades copied from one to the other are two). Under Settings you can set it yourself. Tags, notes and the
accounts chosen in the Journal go along, whichever of the two names they were given under.

**Settings** on the card:

- **Fills a day**: a bar for each of the last 30 trading days, a dot for a day without a log.
- **Folder**: inside your Documents. Another Jigsaw's logs copied there work too.
- **PC's clock**: the log has times without a time zone; this is the PC's. Chicago at the start. Set wrong, every trade is
  hours off: the card checks your last 50 fills against the chart's prices at their minute, and says by how many hours and
  which clock fits.
- **Costs for one contract**, in and out, all fees: the log has none. The dim ones are starting values, not your broker's.
  A changed one holds for all trades at once.
- **Read all again** reads every file from its beginning. Tags and notes stay. A day whose file is gone keeps its trades;
  the card says how many days that is, and **Take out** removes them (after another folder was set by mistake).

The rules were written from one trader's logs. If yours has lines not understood, or trades that do not match your
statement, this prints what the format looks like in your files, with no account, price or order id in it, so it can be
passed on (it writes nothing):

```
docker compose exec chart python -m chartsrv.jigsaw check
```

Nothing of it runs or shows on the simulator (`CHART_FEED=sim`).

## The dot

The dot at the top right says whether trades are arriving for the chart you look at (in a layout: for the worst of its
charts). Hover it for the words; click or tap it for Connections, where the same words stand first.

| Dot | Means |
|---|---|
| green, full | trades arriving |
| green ring | a stock, an index or a formula: its prices come late or now and then; or trades arrive but alerts on them do not fire (a clock is wrong, below); or the light itself is not working |
| amber diamond | no trades for longer than is normal for this market at this hour, or they come late, or NinjaTrader is back and no trade has come yet |
| red square | NinjaTrader is gone or sends no prices, or the server does not answer |
| grey ring | the market is closed, usually has no trades at this hour, or it is not known yet |
| gold ring | bar replay |

**While no trades arrive** for a future's chart, its last price is grey: the tag on the price axis, the countdown under
it, the price at the top and the NinjaTrader rows of the watchlist. A strip at the top right of the chart says since
when and why: "ES stopped 09:41:07 CT, 0:38 ago · NinjaTrader sends no prices" (a phone shows the first part; tap the
strip for the rest). **✕** puts it away until trades arrive again; the dot and the grey price stay. On a phone the
**Chart** button at the bottom carries the amber or red mark while another page is open. A market that is only quiet is
never said to have stopped: "CL: no trades for 2:05 · other markets are trading". Before the first trade of a session it
counts from the open: "CL: no trades since 17:00 CT (1:10)".

**Prices now** in Connections lists each future: its last trade and after how long it turns amber. While the server
does not answer it says "not known" and shows only each last trade before that, and the dots of the lists below are
grey. Two settings under it, for every device: **Strip on the chart when prices stop**, and **Amber after** (the usual
quiet spell, 2 times or 4 times the usual).

How long is too long:

- Each market has its own limit for each half hour, learned from the trades stored here: twice the silence that 90% of
  its last 20 sessions stayed within.
- It is never under 15 seconds in regular hours, 70 seconds at other hours, and never over 15 minutes. On a holiday's
  short session it is 4 times longer.
- Until a half hour is known from 5 sessions: 30 seconds in regular hours, 3 minutes at other hours. A market added by
  opening it (RTY, ZN) has no limit until then and only turns grey.
- It learns only while CME is shut, from 35 minutes after the close. Hours when the PC was off are left out.
- A lost feed does not wait for the limit: red usually comes 5 to 15 seconds after NinjaTrader's prices or its add-on
  are gone, and about 8 seconds after the server stops answering. On a weak line a chart that is loading is not taken
  for a lost server: the page hears each part of it come in.
- A source of quotes (Coinbase, Yahoo) is named only when it fails by its own word for 10 seconds, or has sent nothing
  for 6 minutes where it is asked every few minutes.

**"Alerts on trades do not fire: the server's clock is 14 s ahead of NinjaTrader's PC"**, first in Connections and in
the dot's words: with the server's clock 10 seconds or more ahead, no alert on trades fires. Set the clocks right;
with Docker Desktop, restarting it does.

The dot and the strip only show. A message to your phone or Discord is the stale-feed alert's job
([ALERTS.md](ALERTS.md), `CHART_STALE_AFTER_S`).

## Instruments

**You rarely need this list.** With NinjaTrader as the feed, opening any future from `config/futures.json` (search
"RTY", type it on the chart, or click RTY1! in a watchlist) adds it by itself: live at once, no restart, NinjaTrader
sends its trades and its last 90 days as 1-minute bars, and it stays on the list. Only the futures you open are
stored, so the database doesn't grow with markets you never look at.

**Connections > App > Instruments** lists the futures charted from the server's own trades: symbol (the root as
NinjaTrader names it: RTY, YM, SI, ZN), name, tick size, point value, regular hours (CT; for RTH VWAP, profiles and
the RTH view; empty for none), holiday group and where the simulator starts it. **+ Instrument** opens a list of
CME futures with their specs filled in (`config/futures.json`: equity index, energy, metals, interest rates,
currencies, crypto): search by symbol or name ("russell", "yen", "10-year") and tap one; **Other…** types one in. **Edit** opens one, **×** takes it off
the list (its stored data and alerts stay, and the alerts run again once it is back), **Save** checks and keeps the list on the server and applies it: a future added is live at once; a change or a
removal restarts the server in place and every open page comes back by itself in a few seconds. NinjaTrader sends a
new one's trades, and its last 90 days as 1-minute bars. **File's list** goes back to `config/instruments.json`.
Every instrument runs on CME Globex hours (17:00-16:00 CT); products with other hours (grains) are not supported.

Rollover: nothing to edit. Each future's **Contract** (Edit) says how the NinjaTrader add-on rolls it:

- **By volume** (the default): the add-on also watches the next contract's day volume, and in the 16:00-17:00 CT
  break (or a weekend) after a session in which the next contract traded more, it switches, so the whole next session
  is on the new contract. If the volumes never come, it rolls two days after NinjaTrader's roll date. It never goes
  back to an older contract unless the server says so (below). After NinjaTrader restarts it carries on from the
  contract the server charted last, and sends no trades until the server has said which one that is, so a restart
  never charts the other contract.

  How the volumes are compared (add-on 24): each contract's day count as NinjaTrader had it while CME was open (the
  most heard that day; one heard in the break or a weekend counts for no day), the session just ended's of both,
  decided from 16:05 to 16:55 and never within 2 minutes of the contract's last trade, so a PC clock a few minutes off
  still decides in the break. Add-on 23 compared the contract on's count, started again as the next session opened
  (heard before 17:00 on a PC clock behind the exchange's), with the next one's whole day, and rolled ES, RTY and GC a
  week early on Dec 3 2026. Then the server checks it before the roll goes: the next contract's count must also be
  over this server's own count of the session's stored volume (every trade of the contract on is stored here), and,
  when TWS is connected (Connections > IBKR), over TWS's count from its daily bars of both contracts. NinjaScript
  Output says `ES 03-27 traded … on 12-08, ES 12-26 …: the server checks it before ES rolls`, and the Contract roll
  message says what checked it. When TWS is not connected (or can't say) the roll goes on the other checks, and is
  checked with TWS once it can (for 10 days, or 5 tries while connected: a holiday's date has no daily bar). If TWS
  then says the contract before traded more: within the first session after the roll the future goes back to it, and
  a "Contract roll undone" message gives the `fix_roll` command for the prices stored meanwhile (below); later (the
  volumes may have crossed since) it stays, and a "Contract roll was early" message says so. TWS's numbers never go
  into those messages, only whether it agreed. TWS checks the futures it has an exchange for (CME, CBOT, NYMEX, COMEX:
  not the crypto ones). An add-on that has heard from no server since NinjaTrader started (the server away) makes no
  roll by volume till one says it checks them; the two days after NinjaTrader's roll date still apply.
- **NinjaTrader's roll dates**: the front month by NinjaTrader's own rollover table (Tools > Instruments > ES >
  Contract months), switching in the break before each roll date.
- **A fixed month** (MM-YY, e.g. `03-27`): that contract until you change it.

A change applies at once (no restart). The list shows the contract each one is on now. The watchlist follows it:
a future charted here (`ES1!`, or `ES` in a list) is quoted on the contract the chart is on, from NinjaTrader, IBKR
and Yahoo alike, and at a roll its row switches to the new contract at the same moment, with no change worked out
across the two (WATCHLIST.md, "Futures: which contract is quoted"); the details panel's Contract line names it. The
months in the add-on's `Contracts` list are only a starting point; any month NinjaTrader knows will do. A roll sends a "Contract roll"
message to Discord/phone, and `/api/health` shows the contract each symbol is on. Bars before a roll are not adjusted, so the chart steps by
the spread between the contracts at the roll (as NinjaTrader's unadjusted merge does). That step crosses no line or
level for the alerts: price, level, study, If/Then and indicator alerts start again from the new contract's first
trade, the AMT Toolkit's alerts 15 minutes after the roll, and a gap from the old contract's RTH close to the new
one's open is not alerted (nor its fill), though Gap Analysis still draws it.

**A wrong roll.** Add-on 23's roll by volume could move a future a contract on at the 17:00 open about a week before the
volumes crossed (seen on ES, RTY, GC and BTC at the open of Dec 3, 2026), so its chart steps up by the spread. Add-on 24
and later have the server check a roll first. Set each one back first (Edit > Contract: **NinjaTrader's roll dates**, or the month it should be on), which records the roll back. Then
`chartsrv.fix_roll` deletes what was stored from the wrong contract between the two rolls, and the gap fill asks
NinjaTrader for that time again from the right one (as for any hole, so within the last 6 days: for an older stretch set
the contract back all the same, and what was stored of it stays). Docker, from the Tatanka
Charts folder:

    docker compose stop chart
    docker compose run --rm chart python -m chartsrv.fix_roll ES RTY GC          # each one's jumps at its session opens
    docker compose run --rm chart python -m chartsrv.fix_roll ES RTY GC --from "2026-12-03 17:00"         # what would go
    docker compose run --rm chart python -m chartsrv.fix_roll ES RTY GC --from "2026-12-03 17:00" --yes   # backs up, deletes
    docker compose up -d

`--from` is the open where the wrong contract began (CT); the stretch ends at each one's last roll, the roll back
(`--to` to give another end). It prints the trades and 1-minute bars before and after, and the backup's name.

Each trade once: the add-on has a market-data subscription of its own per contract, as NinjaTrader's add-on framework
has it (an earlier version listened on the instrument's shared one, and a day forwarded that way came out at twice
NinjaTrader's volume). Once 5,000 contracts have traded after it starts, NinjaScript Output says
`NQ volume check OK: sent …, NinjaTrader counted …`; if the two ever disagree it says so instead
(`trades are not reaching the server one for one`), every 30 minutes while they do. A NinjaTrader started mid-session
sends its last trades again as a one-time catch-up that its gap fill's history also holds. The server keeps those
once only when they carry NinjaTrader's own time (add-on 23 and later, when that mark reaches the server; since
add-on 25 also a catch-up queued while the server was away, and since add-on 26 also when that queue was half full:
NinjaTrader runs it once compiled, F5, [NINJATRADER.md](NINJATRADER.md#updating-the-add-on)), on the conditions in
[NINJATRADER.md](NINJATRADER.md#the-ninjatrader-feed) (a run of 50 or more matching, with 5 or more different prints,
in the first 30 s, each copy's time agreeing with the mark, never a run's outermost 8); since server 25 that includes
a marked catch-up repeating trades the server stored before the gap (the server restarted while NinjaTrader ran on:
they were stored twice that way before). Since server 26 every marked trade is also
stored as a catch-up row (a tag in a small table of its own beside the trades, which stay as they were), so what the
live check leaves twice of a marked catch-up (a run's outermost 8, a run too short, a quiet market's) is told from
real trades later: `fix_catchup` takes those copies out exactly (below). An unmarked catch-up (add-on 22 or older, or
one add-on 23 or 24 queued while the server was away) stays twice, as before: in a busy market nothing tells its
trades from real ones printing the same thing milliseconds apart. A history that comes as 1-minute bars (a stretch
over 3 days, no tick history, or its trades failing) has no trades to compare: the catch-up counts twice in those
minutes' volume. The volume check still counts the catch-up (NinjaTrader's count it starts from holds it already), so
after a mid-session start that warning comes with add-on 23 and later too, every 30 minutes until the day's later trades bring the two within 25%: it does not mean
the server stored those trades twice (`/api/health` shows how many it kept once, `copies` under `gap_fill`).

A catch-up stored twice (a NinjaTrader started mid-session with add-on 22 or older, any unmarked one, or the copies
the live check left of a marked one) is looked for by `update.cmd` (and `update.sh`) on each update, since its last look (the first time, the last 90 days): it
lists what it finds and, once the new server runs, asks before fixing it (the server stops for a few minutes
meanwhile). Either answer, or nothing found, moves the last look to now. The update that brings this in still runs
the old update script, so the first look is on the next `update.cmd` (run it twice to look at once). To fix them
yourself (or look further back),
stop the server first. The first `fix_catchup` lists each one it finds (when, how many trades and contracts) and
changes nothing; with `--yes` it backs up chart.db (it checks there is room for the copy first), then fixes. It looks
at the last 30 days; `--days N` for more:
```
docker compose stop chart
docker compose run --rm chart python -m chartsrv.fix_catchup
docker compose run --rm chart python -m chartsrv.fix_catchup --yes
docker compose up -d
```
Where the catch-up's trades were stored as catch-up rows (server 26, with add-on 23 or later: from the update on,
nothing stored before it is tagged), it takes out those tagged rows only, each against the trade it copies: a trade of
the same price and size at the very millisecond of NinjaTrader's own time it carried, in the gap fill's history
(NinjaTrader's clock both), one for one, the history's row staying at the exchange's time with the live trade's
buy/sell side. That history row is one written with no buy/sell side after the catch-up's connection began and before
that connection's first live trade (where the gap fill's history stops: with the PC's clock behind NinjaTrader's, a
live trade can sit at a mark's millisecond, and is never taken for one), or one already kept for another catch-up's
copy of the same trade. No run is needed and none of its ends is left (the tag says it is a copy). No untagged row of
a catch-up that had tagged rows is ever taken out, on this look or any later one (the server keeps which catch-ups had
tags, also once their tagged rows are gone): in a thin market a sweep of one-lots right after the catch-up stays
whole, however many. A millisecond holding 5 one-lots in the history and 3 tagged copies of them loses the 3 copies
(the 5 stay); one with 3 in the history and 5 copies loses 3 (5 rows stay, as the catch-up had, on every later look
too). A tagged row with no such history row stays: its trade may have no other row (a history that missed it, failed,
or came as 1-minute bars, or that stopped before it at its connection's first live trade), or its earlier copy was
stored live before the gap, at the PC's time (the server restarted while NinjaTrader ran on). Copies of trades stored
live before the gap are kept once only by the live check's runs, as they come: where the live check did not run, and
at a run's ends, they stay twice, also where those earlier rows have no buy/sell side and the rule below would have
taken some (on such restarts more copies stay twice than with the rule below; after a NinjaTrader start, far fewer). A
catch-up whose lines came partly tagged (add-on 25's queue half full, part of it sent before the server's version
line came): only its tagged rows go; its untagged lines stay twice, every one, on every look, where the rule below
might have taken some (nothing tells them from the real trades of the same burst: add-on 26 sends none untagged). A tag counts only while the trade it was stored with is there: whatever deletes a trade
(retention, `fix_roll`, `fix_catchup`, the weekend clean-up, a server before 26 too) takes its tag with it, and backups
leave the tags out (they belong to this database's trades). Rolling back to a server before 26 is safe for the trades
it stores: it ignores the tags, and those trades are untagged when 26 is back. It keeps no record of the history rows
its own removals kept (its live check, its `fix_catchup`): back on 26, in a millisecond whose history has fewer rows
than the catch-up's copies, copies with no buy/sell side, a copy can then be paired with a history row that already
stood for another of them. And its backups carry the tag tables, which its restore puts back as they were then: a
catch-up tagged since that backup and fully settled before the restore is then no longer known to have had tags, and
a later look takes its untagged lines by the rule below. One case remains in which a tagged row can go though it is
its trade's only row: the history misses that trade but holds another of the same price and size in the same
millisecond, which the catch-up did not send.

Everything untagged (stored before server 26, or from add-on 22 or older) keeps the rule before, exactly. It compares,
as before, the catch-up (the burst of live trades sent right after a gap fill) with the gap fill
history's trades before it (its rows with no buy/sell side), and only removes a live trade inside a run of 50 or more
matching the history one for one (with 5 or more different prints). Since server 25 it takes fewer, never more, over
any number of NinjaTrader starts (every pair the rule before found keeps its rows out of the next catch-up's look, as
before): not a run's outermost 8 at either end, not across a pause of over 20 ms between the burst's lines, nor near
where two runs line up the trades differently (there a run can have reached real trades whose prints happen to
match: a busy market's next trades, or a real trade among the catch-up's). A run that reaches more than 8 real trades
whose prints match (one order sweeping one-lots right after the catch-up, in a thin market) still takes those past
the 8, as before, in untagged data only. The history's copy stays, at the exchange's time, with
the live trade's aggressor side, and every minute either was in is built again. Where it can't tell, it leaves a
trade twice: a catch-up whose history came as 1-minute bars, one that came with no aggressor side when the history
was written first, the first live trade after a gap fill, a run's ends, and a catch-up of trades stored live before
the gap (the server restarted while NinjaTrader ran on) unless those rows came with no side (an untagged catch-up's
only: a tagged one's copies of them stay twice, above). Rarely, as before but
less often, it can still take a real trade inside such a run whose print equals the copy it lines up with (one sent
among the catch-up's lines, or where the history misses a copy, in a market printing the same thing again and again):
nothing stored tells those apart. The dry run's contracts for a day should come close to the excess NinjaScript
Output's volume check showed for it.

Without Docker, from `server`: `python -m chartsrv.fix_catchup [--yes] [--days N]`. The backup is `chart.db.bak-<date>`
next to chart.db (in Docker, inside its data volume: `docker compose run --rm chart rm /data/chart.db.bak-...` once
the charts look right).

NinjaTrader must be running and connected to its data feed. Market Replay (Playback) and the Simulated
Data Feed are never forwarded: while either is connected, nothing is sent (disconnect the Simulated Data Feed
when you connect the live one). While the server is down the add-on buffers up to 200k trades and sends them on
reconnect; those older trades are charted but never fire alerts (a new gap among them is sent with the next live
trade, if its first minute is under 6 minutes old). If NinjaTrader stops sending, [the dot](#the-dot) says so within
seconds and the stale-feed alert fires after `CHART_STALE_AFTER_S`.

Compiled here against stand-ins for NinjaTrader's classes, not NinjaTrader itself: if F5 shows errors, open an issue
with a screenshot of them.

## Backups

Every day the server writes a backup of what you made (alerts and their history, the newest 10,000 fired, drawings,
watchlists, workspaces, indicator and chart settings, Connections with their keys, notification devices, fills and
positions (Jigsaw's too), trade tags and notes, each day's daily levels kept for replay) to the backups folder on the PC (`BACKUP_DIR` in `.env`), and keeps the newest 30 (about 50 KB each). Market data (ticks, 1m bars)
is left out: it is large and comes back from NinjaTrader's gap fill or a Databento import. So are news headlines, which are read again (their settings and your words are kept). **Connections > Backups**
shows them, **Back up now**, and **Download** (with Login on) to keep one elsewhere. The backups hold your keys: keep the folder
private, out of git and out of shared drives.

**Keep each trade** (1, 2, 3, 5 or 10 years, or always; 5 by default): each day in CME's 16:00 CT break the server
removes older trades a slice at a time, folds the database's write-ahead log back in and refreshes its statistics.
1-minute bars are always kept, so candle charts reach back as far as ever; tick, footprint and tape detail goes for
the older days. The file doesn't shrink: the freed space is reused, so it stops growing. Trades imported from
Databento files can be imported again from those files.

The card also shows the database's size and the free space where it lives. Under 5 GB free it turns red and an alert
goes out once a day on every channel, before new trades stop being saved. In Docker that is Docker's own disk; Docker
Desktop's disk sits on the PC's C: drive, so keep an eye on that too.

Restore one (the server stopped, since it holds these in memory):

```
docker compose stop chart
docker compose run --rm chart python -m chartsrv.backup restore tatanka-20261018-040000.db --yes
docker compose start chart
```

What it replaces is saved first as a `-before-restore` backup. The market data stays, and so do the settings about
it: whether the simulator was left, the setup guide, the contracts and their rolls. One exception: a backup from an
install off the simulator (it had left it, or ran NinjaTrader from `.env`), restored onto one still on it (a new PC's
fresh install), leaves the simulator at the next start, as **Leave the simulator** does, so the restored alerts never
fire at its invented prices. The prices it made up for the stock and formula alerts go with the restore.

The login stays too when this install has had one: its password (or none, if the login was turned off since, as when
you forgot it), signed-in devices and app-notification devices are left as they are. So a device signed out since the
backup stays signed out, and app notifications removed since stay removed. An install that never had a password (a new
PC's fresh install) takes the backup's password, with its signed-in and notification devices.

`docker compose exec chart python -m chartsrv.backup full tatanka-full.db` copies the whole database, market data too,
into the backups folder (a name alone goes there; it can be large).

## Updates

**Connections > App > Updates** checks every 6 hours whether the repository's `main` branch has commits this
server wasn't built from, and lists what changed (each commit's first line). Taking it is still `update.cmd` on the
PC: the server can't rebuild itself.

- It knows its own version because `update.cmd` (and `update.sh`) pass the commit to the build. A server built with a
  plain `docker compose up -d --build` says its version is unknown until the next `update.cmd`.
- **Repository**: `owner/name` on GitHub (`CHART_UPDATE_REPO` in `.env` sets the default).
- **GitHub token**: only for a private repository. github.com > Settings > Developer settings > Fine-grained tokens >
  Generate new token: Repository access "Only select repositories" (this one), Permissions > Contents: Read-only.
  Paste it here; it stays on the server. **Test** checks now, and a newer version it finds shows on open pages at once.

Open pages show a small card, **Update available**: how many changes, the newest ones, and what to do: run
`update.cmd` on the PC that runs Tatanka Charts (Mac or Linux: `./update.sh`); it says at the end if NinjaTrader needs
anything. It isn't a dialog you must answer: the chart keeps working around it.

- **Where**: at the bottom of the side panel, beside the chart, with the newest five changes. With the panel hidden, or
  on a window 760 px wide or less, it sits over the chart at the bottom right (on a phone, from 16 px in on the left to
  the price axis) and lists three (on a phone two), each cut to a line; the rest are counted. On a window under 520 px
  tall, or a phone under 360 px wide, it gives the count alone.
- Over the chart it stops short of the chart's price axis, so the prices, the live price and its bar countdown are
  never under it. It moves as the axis does: wider prices (NQ's 25000.00 against ES's 6896.25), another symbol or
  timeframe, log or %, the window resized or the phone turned, the panel shown or hidden. In a layout with the panel
  hidden it stays inside the chart it sits over (normally the bottom right one), short of that chart's axis, so the
  charts beside it are clear too; where that chart is too narrow for the titles (three charts across on a window under
  about 1000 px), it gives the count alone.
- **Later** hides it on this device for 24 hours; a newer version brings it back at once. **Esc** does the same while
  the card has the keyboard focus.
- **Got it** hides it on this device until there is a newer version.
- **Alt+U** (Option+U on a Mac) takes the keyboard focus to the card, from the chart or a chart of a layout; a screen
  reader hears that when the card shows.
- **All changes** opens Connections at App > Updates, which lists up to ten.
- With several charts open in a layout, the page shows one card, not one per chart.
- A browser that keeps no site data (private mode, storage full) still closes it with Later or Got it, until the page
  is opened again.
