// TatankaChartFeed: NinjaTrader 8 add-on that forwards live trades to the Tatanka Charts server.
// The futures feed for Tatanka Charts. Read-only: it subscribes to market data, reads your fills
// (executions) and positions (for the chart markers and the journal) and writes lines to a local TCP socket. It places
// no orders and changes nothing in any account.
//
// Install: copy this file to  Documents\NinjaTrader 8\bin\Custom\AddOns\
//          then New > NinjaScript Editor > press F5 to compile. It starts on compile and with NinjaTrader.
// Status lines appear in New > NinjaScript Output. Market Replay and Simulated Data Feed data are skipped.
//
// Wire format, one line per message, "\n" terminated, invariant culture:
//   HELLO|<token>|<version>                 first line after connecting; the server says when the add-on is older than it
//   C|<sym>|<contract>                       the contract now forwarded for <sym> ("ES 03-27"): on connect and on a roll
//   C|<sym>|<contract>|quote                 the contract a watchlist future's Q lines are from: when first quoted, on
//                                            connect and at a roll (22+; before, at a roll only). One other than before is
//                                            a roll (the settlements known are the old one's), and no Q line after it
//                                            carries the old one's numbers
//   T|<sym>|<utc epoch ms>|<price>|<size>|<side>[|<own ms>]   side +1 at/above ask, -1 at/below bid, 0 between. own ms
//                                            (23+, only to a server that sent V|23 or later on this connection):
//                                            NinjaTrader's own time for the trade, on a trade older than the second the
//                                            symbol's history request stops at (firstLive), which that history holds
//                                            too: NinjaTrader starting mid-session raises a one-time catch-up of recent
//                                            trades, and the server keeps those once (a server before 23 takes a T
//                                            line of 6 fields only and would drop the line)
//   Q|<sym>|<last>|<prior session close>|<day volume>   once a second per symbol, for the watchlist, while its
//                                            market data comes (none after 60 s without, nor while NinjaTrader's
//                                            live data is down or Playback or the Simulated Data Feed is connected)
//   S|<sym>|<settlement>[|held]             the settlement its exchange published (NinjaTrader's Settlement), on a change
//                                            and on each connect: the watchlist's change is from it. held: the one
//                                            NinjaTrader held, maybe since a day missed (its first after subscribing or
//                                            after NinjaTrader's data connection was down), or one sent over 30 minutes
//                                            after it was heard (queued while the server was away, or sent again on a
//                                            connect); without: a change it heard live in the last 30 minutes, the
//                                            latest publication
//   H|<utc epoch ms>                         heartbeat every 5 s
//   U|<root>|<contract on>|<its volume>|<next contract>|<its volume>|<yyyy-MM-dd>   (24+, to a server of 24+) a chart
//                                            future rolling by volume whose next contract traded more on that trade date,
//                                            once per break: the server checks it and answers with K if it agrees
//   X|<sym>|<utc epoch ms>|<price>|<size>    a trade from NinjaTrader's history (gap fill, no side)
//   Y|<sym>|<bar open utc ms>|<o>|<h>|<l>|<c>|<volume>   a 1-minute bar from history (no tick history)
//   Z|<sym>|<ticks|minutes|error|none>|<count>|<note>     history for <sym> is done
//   E|<account>|<root>|<contract>|<utc epoch ms>|<price>|<qty>|<side>|<point value>|<commission>|<execution id>|<order id>|<name>
//                                            one of your fills, side +1 bought, -1 sold; every account's, as they happen,
//                                            and the session's again on each connect (the server stores each id once)
//   P|<account>|<root>|<contract>|<utc epoch ms>|<position>|<average price>|<point value>
//                                            one of your positions as NinjaTrader has it, + long, - short, 0 flat: a
//                                            second after its last change (at most 5 s after its first, once 0.2 s pass
//                                            with no change; 10 s if changes never stop), and every open one on each
//                                            connect. Its time is now on the clock of the account's own fills (measured
//                                            on its live fills, less 2.25 s, the longest a read waits; until its first,
//                                            the PC's or NinjaTrader's market data time, whichever is earlier), never
//                                            before a fill sent for it
//   P|<account>|<utc epoch ms>               on each connect, after the account's open positions (at the same time):
//                                            its other contracts are flat. With these the journal puts right a fill the
//                                            server never got (a position opened before the add-on was installed)
// From the server: GAP|<sym>|<from utc ms>|<to utc ms>[|live|minutes|older], sent on connect where its stored data stops short (and
// for holes inside it, one at a time per symbol); the add-on fetches that stretch from NinjaTrader (trades, else
// 1-minute bars) and sends it back, once NinjaTrader's data connection is up (at NinjaTrader's start the add-on is
// running before it). live: up to the add-on's first live trade then. minutes: 1-minute bars, for a stretch the
// trades didn't cover (the provider keeps no tick history that far back). With no trades (or an error), a stretch is
// asked again as 1-minute bars only if a whole minute fits in it (23+): the server keeps whole minutes inside it, so
// none of a shorter one could be stored; it is answered as the trades were. An error NinjaTrader gives is asked again
// twice (23+), no answer (or an error while its data connection is down) ten times, 30 s apart. A stretch across
// contract rolls comes from each contract in turn, switching at NinjaTrader's roll dates, from the one the server
// charted last (R line) to the one forwarded now. older (20+): history from before anything the server has stored
// (charts scrolled back, the last year filled in the background), as 1-minute bars, each contract's by NinjaTrader's
// roll dates however old, none for a time before the first roll date NinjaTrader knows; answered with Y lines and Z as
// the others.
// BYE|<reason>: the server has another NinjaTrader's add-on connected (two NinjaTrader instances): this one hangs up,
// drops what it queued meanwhile (the other sent those trades) and tries again in 30 s; once let in, the gap fill
// covers the stretch from where the other stopped.
// V|<version>: the server's version of this wire format (its add-on version, 23+): from 23 it takes a T line's 7th field.
// On connecting, the add-on (25+) sends what it queued while the server was away once this line comes (3 s at most: a
// server before 23 sends none; at once if the queue is half full), so a catch-up raised meanwhile keeps its own time
// (before, the queue went out first, every T line of it without its 7th field, and the server stored that catch-up
// twice). A queue half full goes before the line comes: from add-on 26 a marked trade in it (a catch-up's) waits for
// the line there, the lines after it with it, in order, until the line comes, 3 s from connecting have passed (a server
// before 23: then it goes without its 7th field, as before) or the queue is three quarters full (nothing is dropped
// for the wait); a connection the server closes meanwhile gets nothing more written into it, and the held trade goes
// first on the next. Its Q lines start once the queue has gone.
// W|<root>,<root>,...: the futures in the app's watchlists ("ZN,SR3,NG"); the add-on quotes each one's front month
// (Q lines only, no trades) and follows its rolls. Roots NinjaTrader does not know are skipped.
// R|<root>|<volume|dates|MM-yy>|<contract charted last>: how a chart future rolls (Connections > Instruments). volume
// (the default): to the next contract in the 16:00-17:00 CT break (or a weekend) after a session in which the next one
// traded more, or two days after NinjaTrader's roll date if the volumes never came; never back to an older contract
// unless the server says so (K). The volumes are each contract's day count as NinjaTrader had it while CME was open,
// compared from 16:05 to 16:55 and not within 2 minutes of the contract's last trade (add-on 24: 23 compared counts
// heard as the next session opened, on a PC clock behind the exchange's, and rolled ES a week early). A server of 24+
// is asked first (U line).
// K|<root>|<contract>: (server 24+) a chart future to this contract now: the roll by volume it confirmed, or the
// contract before when it found a roll wrong afterwards (TWS's volumes). Its C line goes as for any roll.
// dates: NinjaTrader's own roll dates. MM-yy: that month, until changed in the app. Until a chart future's first R
// line, its trades and its C line are held back (it may be on the wrong contract); with a server that sends no R
// lines, they go 10 s after connecting. A market the server's I line leaves out (a built-in one, or one taken off
// Instruments while NinjaTrader runs) is quoted only, its rolls sent as C|..|quote.
#region Using declarations
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using NinjaTrader.Cbi;
using NinjaTrader.Data;
#endregion

namespace NinjaTrader.NinjaScript.AddOns
{
	public class TatankaChartFeed : AddOnBase
	{
		// One contract per market, NinjaTrader naming ("ES 12-26" = December 2026). Any month NinjaTrader knows will do:
		// the add-on starts on the front month by NinjaTrader's rollover table (Tools > Instruments > the symbol > Contract
		// months), then rolls as the server says (R lines: by volume unless set otherwise), so no edits on rollover.
		private static readonly string[] Contracts = { "ES 12-26", "NQ 12-26", "CL 12-26", "GC 12-26", "MES 12-26", "MNQ 12-26" };
		private const string Host     = "127.0.0.1";
		private const int    Port     = 8801;
		private const string Token    = "";       // leave empty and use TokenFile below (a token put here the old way still works)
		// The server's token (CHART_NT_TOKEN, or Token on Connections > NinjaTrader), when it sets one: the first line of
		// this file in NinjaTrader's user folder (Documents\NinjaTrader 8), read at each connection, so the token is never
		// in this source or a copy of it (git, a download, update.cmd's) and a new one needs no F5. No file, or an empty
		// one: Token above (empty: no token, as before).
		private const string TokenFile = "tatanka_token.txt";
		private static string TokenDir;   // where TokenFile is: NinjaTrader's user folder; a test's own
		private const int    MaxQueue = 200000;   // lines buffered while the server is down; the oldest are dropped
		private const long   TickHistoryMaxMs = 3L * 86400000;   // longer gaps come as 1-minute bars
		private const int    Version  = 27;       // raised with each change; the server's ADDON_VERSION
		private const int    ConfirmsFrom = 24;   // a server this new confirms a roll by volume (U, then its K line)
		private const long   QuietMs = 120000;    // no roll decided within this of the contract's last live trade
		private const int    MarksFrom = 23;      // a server whose V line says this or later takes a T line's 7th field
		private const long   QuoteLiveMs = 60000;   // a symbol's Q lines stop once its market data is silent this long
		private const long   ReplayMs = 20 * 60000; // a trade older than this when it comes is NinjaTrader's replay of its last
		private const long   StaleMs  = 2 * 60000;  // ...or than this by the market's own clock (Clock), once it is known
		private const int    ReplayRun = 3;         // ...unless more come in a row, each within ReplayRunMs of the one before:
		private const long   ReplayRunMs = 5000;    // then it is the PC's clock that is off (replays come one a reconnect)
		private const int    HistoryRetries = 10;                // no answer: 30 s apart, while NinjaTrader's connection comes up
		private const int    HistoryErrorRetries = 2;            // an error NinjaTrader gives with its data connection up
		// How long history waits (ms): between tries, for NinjaTrader's answer, and its data connection's checks. Fields,
		// not constants, only so the tests can make them short.
		private static int   HistoryRetryMs = 30000, HistoryWaitMs = 5 * 60000, DataWaitMs = 5000;
		// On connecting, how long what was queued meanwhile waits for the server's V line (ms): a server before 23 sends none.
		private static int   VersionWaitMs = 3000;
		private const long   HeldMs = 5 * 60000;    // its settlement on subscribing, or with its data back, comes within this
		private const long   SettleLiveMs = 30 * 60000;   // the server's publish grace: a change heard live this recently
		                                                  // is today's to it; one sent later than this goes held

		private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
		private static readonly TimeZoneInfo Central = FindCentral();
		private readonly List<Feed> feeds = new List<Feed>();
		private readonly List<BarsRequest> requests = new List<BarsRequest>();
		private System.Threading.Timer rollTimer;
		private readonly ConcurrentDictionary<string, double> lastPrice = new ConcurrentDictionary<string, double>();
		// By root, the contract a watchlist future's Q lines are from (Quoting); also the lock its numbers change under.
		private readonly Dictionary<string, Instrument> quoting = new Dictionary<string, Instrument>();
		private readonly ConcurrentDictionary<string, double> priorClose = new ConcurrentDictionary<string, double>();
		private readonly ConcurrentDictionary<string, long> dayVolume = new ConcurrentDictionary<string, long>();
		private readonly ConcurrentDictionary<string, long> heardAt = new ConcurrentDictionary<string, long>();   // PC ms of its last market data
		private readonly ConcurrentDictionary<string, int> replays = new ConcurrentDictionary<string, int>();   // trades left out as replays, in a row
		private readonly ConcurrentDictionary<string, long> replayAt = new ConcurrentDictionary<string, long>();   // PC ms of the last that looked old
		// By contract ("ES 12-26"), the newest own time (UTC ms) of the trades NinjaTrader gave for it: its replay of the
		// last trade is never newer, while live trades keep moving on.
		private readonly ConcurrentDictionary<string, long> newestAt = new ConcurrentDictionary<string, long>();
		// By contract ("ES 12-26"), its day volume as NinjaTrader counted it while CME was open: the most heard on each trade
		// date (Count). Rolling by volume compares the session just ended's of the contract on and the next.
		private sealed class DayCount { public DateTime Date; public long Volume; }
		private readonly ConcurrentDictionary<string, DayCount> sessionVolume = new ConcurrentDictionary<string, DayCount>();
		private readonly ConcurrentDictionary<string, long> liveTradeAt = new ConcurrentDictionary<string, long>();   // by root: PC ms of its last live trade
		private readonly ConcurrentDictionary<string, DateTime> askedOn = new ConcurrentDictionary<string, DateTime>();   // by root: the trade date its U line asked about
		private readonly ConcurrentDictionary<string, double> settlement = new ConcurrentDictionary<string, double>();
		// By symbol, until when (PC ms) its next settlement is the one NinjaTrader held, not a change heard live: set as
		// it subscribes, and while NinjaTrader's data connection is down (its settlement then may be a day or more old).
		private readonly ConcurrentDictionary<string, long> settleHeld = new ConcurrentDictionary<string, long>();
		// By symbol, when (PC ms) the settlement kept was heard and whether NinjaTrader held it: sent again on a connect
		// unmarked only if heard live within SettleLiveMs, else held (a day-old one sent unmarked would be today's).
		private readonly ConcurrentDictionary<string, KeyValuePair<long, bool>> settleSeen = new ConcurrentDictionary<string, KeyValuePair<long, bool>>();
		private readonly ConcurrentDictionary<string, VolumeCheck> volumeChecks = new ConcurrentDictionary<string, VolumeCheck>();
		// Chart futures whose contract the server hasn't settled yet (its R line): no trades, no C line until it has.
		private readonly ConcurrentDictionary<string, bool> held = new ConcurrentDictionary<string, bool>();
		private volatile bool heardR;   // an R line on this connection: the server says how each one rolls
		private volatile int connection;   // counts connections to the server: history asked on an older one is dropped
		private volatile int serverVersion;   // what this connection's server said in its V line (0: none, a server before 23)
		private volatile bool resendQueued;   // a connect's fills and positions queued, not sent yet: not queued again
		// A marked trade (a catch-up's) taken from the queue before the server's V line came: it waits for the line, the
		// queue behind it, and goes first on the next connection if this one ends meanwhile (cleared only once it went
		// out, flushed, on a connection the server had not closed). The send loop's alone.
		private string heldLine;
		private volatile int readEnded = -1;   // the connection whose reader saw it end (the server closed it, or it broke)
		private string readError;   // the last failure taking one of the server's lines, said once
		// The last V line heard from any server, kept over reconnects: whether a roll by volume is asked about (24+, U) or
		// made on the add-on's own counts (23). 0: none heard yet (NinjaTrader started with the server away, or one
		// before 23), when none is made by volume (the late rule still rolls). A server of 24 sends V before its R lines.
		private volatile int knownVersion;
		private volatile bool turnedAway;  // the server said BYE: another add-on has it
		// Per symbol, NinjaTrader's time (whole seconds) of the first trade queued since the last connection ended: a
		// GAP's open end stops there, on the same clock as the history (the server's cut is when trades arrive).
		private readonly ConcurrentDictionary<string, long> firstLive = new ConcurrentDictionary<string, long>();
		// By market, its trades' time less the PC's as they come (ms): the freshest over each minute, of the trades newer
		// than any before on their contract (a replay repeats the last one, so never moves it; one late only ever looks
		// older). Its own: one on delayed data (an exchange not subscribed to) runs behind the rest.
		private sealed class Clock { public long Offset, Max = long.MinValue, Until; public bool Known; }
		private readonly ConcurrentDictionary<string, Clock> clocks = new ConcurrentDictionary<string, Clock>();
		private HashSet<string> chartRoots = new HashSet<string>();   // the server's last I list (under `feeds`)
		private MarketDataEventArgs lastTrade;   // the same event delivered twice is sent once
		private readonly HashSet<string> unknownRoots = new HashSet<string>();   // reported once each
		private readonly List<Account> watchedAccounts = new List<Account>();   // their fills and positions go to the journal
		// By account, the latest time (UTC ms, NinjaTrader's clock) its E and P lines carried (sentAt) and its last
		// connect's (snapAt); by account and contract ("Sim101|ES 12-26"), the latest its E and P lines carried, and the
		// positions changed since their last P line.
		private readonly ConcurrentDictionary<string, long> sentAt = new ConcurrentDictionary<string, long>();
		private readonly ConcurrentDictionary<string, long> snapAt = new ConcurrentDictionary<string, long>();
		private readonly ConcurrentDictionary<string, long> sentAtC = new ConcurrentDictionary<string, long>();
		private readonly ConcurrentDictionary<string, Changed> changed = new ConcurrentDictionary<string, Changed>();
		private long clockOffset;   // NinjaTrader's market data time less the PC's (ms), from a live trade once a minute
		// By account, its fills' time less the PC's as they come (ms), from its last live fill: the clock its P lines carry.
		// The simulator stamps fills with the PC's clock, a broker with its own: neither need be the market data's.
		private readonly ConcurrentDictionary<string, long> fillOffset = new ConcurrentDictionary<string, long>();
		private long nextClock;
		private BlockingCollection<string> queue;
		private CancellationTokenSource cts;
		private string tokenSaid;   // where the last connection's token came from (ReadToken), said again when it changes
		private Thread sender;
		private long dropped;

		protected override void OnStateChange()
		{
			if (State == State.SetDefaults)
			{
				Name        = "TatankaChartFeed";
				Description = "Forwards live trades to the Tatanka Charts server. Read-only.";
			}
			else if (State == State.Active)
			{
				if (TokenDir == null) TokenDir = NtUserDir();
				queue  = new BlockingCollection<string>(new ConcurrentQueue<string>(), MaxQueue);
				cts    = new CancellationTokenSource();
				sender = new Thread(SendLoop) { IsBackground = true, Name = "TatankaChartFeed" };
				sender.Start();

				lock (feeds)
				{
					foreach (string name in Contracts)
					{
						Instrument seed = Instrument.GetInstrument(name);
						if (seed == null)
						{
							Print("TatankaChartFeed: instrument not found: " + name);
							continue;
						}
						Feed f = new Feed { Master = seed.MasterInstrument };
						feeds.Add(f);
						held[f.Master.Name] = true;
						Forward(f, FrontMonth(f.Master) ?? seed);
					}
				}
				WatchAccounts();
				rollTimer = new System.Threading.Timer(CheckRolls, null, 60000, 60000);   // roll and data check once a minute
			}
			else if (State == State.Terminated)
			{
				if (rollTimer != null) rollTimer.Dispose();
				lock (feeds)
				{
					foreach (Feed f in feeds)
					{
						Instrument i = f.Current;
						MarketData md = f.Data;
						EventHandler<MarketDataEventArgs> h = Handler(f);
						if (i != null && md != null) i.Dispatcher.InvokeAsync(() => md.Update -= h);
						f.Data = null;
						WatchNext(f, null);
					}
					feeds.Clear();
					held.Clear();
				}
				lock (requests)
				{
					foreach (BarsRequest r in requests) r.Dispose();
					requests.Clear();
				}
				lock (watchedAccounts)
				{
					foreach (Account a in watchedAccounts)
					{
						a.ExecutionUpdate -= OnExecutionUpdate;
						a.PositionUpdate -= OnPositionUpdate;
					}
					watchedAccounts.Clear();
				}
				if (cts != null) cts.Cancel();
				if (queue != null) queue.CompleteAdding();
			}
		}

		private sealed class Feed
		{
			public MasterInstrument Master;
			public Instrument Current;
			public MarketData Data;  // this add-on's own subscription to Current
			public bool QuoteOnly;   // a watchlist future: quotes, no trades, a C line only on a roll
			public string Mode = "volume";   // how it rolls (the server's R line): volume, dates, or a month "03-27"
			public Instrument Next;          // by volume: the contract after Current, watched for its day's volume
			public Instrument Charted;       // the contract the server charted last (R line): where its stored data stops
			public MarketData NextData;
		}

		// One of your positions that changed (a fill, or NinjaTrader's position update): its P line is due.
		private sealed class Changed
		{
			public Account Account;
			public Instrument Instrument;
			public DateTime First, At;   // its first change and its last: the P line goes a second after the last
		}

		// NinjaTrader's count of a market's contracts today against what this add-on sent since its first reading.
		private sealed class VolumeCheck
		{
			public long Base = -1, Sent;
			public bool Reported;
			public DateTime NextWarning;
		}

		private EventHandler<MarketDataEventArgs> Handler(Feed f)
		{
			return f.QuoteOnly ? (EventHandler<MarketDataEventArgs>)OnQuoteData : OnMarketData;
		}

		private static TimeZoneInfo FindCentral()
		{
			foreach (string id in new[] { "Central Standard Time", "America/Chicago" })
			{
				try { return TimeZoneInfo.FindSystemTimeZoneById(id); }
				catch (Exception) { }
			}
			return TimeZoneInfo.CreateCustomTimeZone("CT", TimeSpan.FromHours(-6), "CT", "CT");   // never: Windows has it
		}

		// NinjaTrader's front month for the next trade date: the contract whose roll date is the latest on or before it.
		// The trade date turns at the 16:00 CT close, so a roll lands in the break before the session it belongs to.
		private static Instrument FrontMonth(MasterInstrument master)
		{
			DateTime rolled;
			return FrontMonth(master, out rolled);
		}

		private static Instrument FrontMonth(MasterInstrument master, out DateTime rolled)
		{
			DateTime ct = TimeZoneInfo.ConvertTimeFromUtc(DateTime.UtcNow, Central);
			DateTime tradeDate = ct.TimeOfDay >= TimeSpan.FromHours(16) ? ct.Date.AddDays(1) : ct.Date;
			DateTime month = DateTime.MinValue;
			rolled = DateTime.MinValue;
			foreach (Rollover r in master.RolloverCollection)
			{
				if (r.Date.Date <= tradeDate && r.Date >= rolled)
				{
					rolled = r.Date;
					month = r.ContractMonth;
				}
			}
			return month == DateTime.MinValue ? null : Instrument.GetInstrument(master.Name + " " + month.ToString("MM-yy", Inv));
		}

		// Moves a market's subscription to `instrument` and tells the server. Call with `feeds` locked.
		// The subscription is a MarketData of this add-on's own, as NinjaTrader's add-on framework has it. (A day forwarded
		// while it listened on the instrument's shared MarketData came out at twice NinjaTrader's own volume.)
		private void Forward(Feed f, Instrument instrument)
		{
			Instrument old = f.Current;
			MarketData oldData = f.Data;
			settleHeld[f.Master.Name] = NowMs() + HeldMs;   // its first settlement is NinjaTrader's on subscribing
			f.Current = instrument;
			f.Data = null;
			if (f.QuoteOnly) Quoting(f.Master.Name, instrument);   // before the new subscription's first data
			EventHandler<MarketDataEventArgs> h = Handler(f);
			if (old != null && oldData != null) old.Dispatcher.InvokeAsync(() => oldData.Update -= h);
			instrument.Dispatcher.InvokeAsync(() =>
			{
				lock (feeds)
				{
					if (f.Current != instrument || f.Data != null || !feeds.Contains(f)) return;   // rolled or removed meanwhile
					f.Data = new MarketData(instrument);
					f.Data.Update += h;
				}
			});
			if (f.QuoteOnly)
			{
				if (old != null) Print("TatankaChartFeed: watchlist quote rolled " + old.FullName + " to " + instrument.FullName);
				return;
			}
			if (!held.ContainsKey(f.Master.Name)) Enqueue("C|" + f.Master.Name + "|" + instrument.FullName);
			Print("TatankaChartFeed: " + (old == null ? "forwarding " : "rolled " + old.FullName + " to ") + instrument.FullName);
		}

		// A watchlist future's Q lines are `instrument`'s from now (Forward), and the server is told (it sets the contract
		// against the one it has, so a roll while it or NinjaTrader was off counts too). The numbers kept so far go: at a
		// roll the old contract's, which its subscription may still deliver until its handler is gone (OnQuoteData leaves
		// those out). No Q line after the C line carries the old contract's price.
		private void Quoting(string root, Instrument instrument)
		{
			lock (quoting)
			{
				quoting[root] = instrument;
				double d;
				long v;
				lastPrice.TryRemove(root, out d);
				priorClose.TryRemove(root, out d);
				dayVolume.TryRemove(root, out v);
				settlement.TryRemove(root, out d);
				Enqueue("C|" + root + "|" + instrument.FullName + "|quote");
			}
		}

		// On connecting: each watchlist future's C|ROOT|contract|quote, so the server sees a roll made while it was away
		// (or before NinjaTrader started). Not one whose own is still queued: those come in order, the old before the new.
		private List<string> QuoteContracts()
		{
			List<string> lines = new List<string>();
			lock (feeds)   // (Forward queues them with it locked)
			{
				HashSet<string> queued = new HashSet<string>();
				foreach (string line in queue)
				{
					string[] p = line.Split('|');
					if (p.Length == 4 && p[0] == "C" && p[3] == "quote") queued.Add(p[1]);
				}
				foreach (Feed f in feeds)
					if (f.QuoteOnly && f.Current != null && !queued.Contains(f.Master.Name))
						lines.Add("C|" + f.Master.Name + "|" + f.Current.FullName + "|quote");
			}
			return lines;
		}

		// The server has settled a chart future's contract (or sends no R lines): its trades go from now on, and the
		// contract it is on. Call with `feeds` locked.
		private void Release(Feed f)
		{
			bool was;
			if (f.QuoteOnly || f.Current == null || !held.TryRemove(f.Master.Name, out was)) return;
			Enqueue("C|" + f.Master.Name + "|" + f.Current.FullName);
		}

		private static int Months(Instrument i)
		{
			return i.Expiry.Year * 12 + i.Expiry.Month;
		}

		private static bool IsMonth(string mode)
		{
			return mode != null && mode.Length == 5 && mode[2] == '-' && char.IsDigit(mode[0]) && char.IsDigit(mode[1])
				&& char.IsDigit(mode[3]) && char.IsDigit(mode[4]);
		}

		// CME Globex shut: the 16:00-17:00 CT break, or the weekend (Friday 16:00 to Sunday 17:00).
		private static bool Shut(DateTime ct)
		{
			TimeSpan t = ct.TimeOfDay;
			switch (ct.DayOfWeek)
			{
				case DayOfWeek.Saturday: return true;
				case DayOfWeek.Sunday: return t < TimeSpan.FromHours(17);
				case DayOfWeek.Friday: return t >= TimeSpan.FromHours(16);
				default: return t >= TimeSpan.FromHours(16) && t < TimeSpan.FromHours(17);
			}
		}

		// The contract after `current` in NinjaTrader's list of contract months, or null.
		private static Instrument NextContract(MasterInstrument master, Instrument current)
		{
			int cur = Months(current), best = int.MaxValue;
			DateTime month = DateTime.MinValue;
			foreach (Rollover r in master.RolloverCollection)
			{
				int m = r.ContractMonth.Year * 12 + r.ContractMonth.Month;
				if (m > cur && m < best)
				{
					best = m;
					month = r.ContractMonth;
				}
			}
			return month == DateTime.MinValue ? null : Instrument.GetInstrument(master.Name + " " + month.ToString("MM-yy", Inv));
		}

		// The contract a market should be on now, by its mode. By volume it only moves forward, one contract at a time,
		// only while CME is shut (Deciding): two days after NinjaTrader's roll date if the volumes never crossed; once
		// the next contract traded more in the session just ended (Count's of both), a server of 24+ is asked (U line)
		// and rolls it if it agrees (its K line); with a server of 23 it rolls on these counts, and with none heard from
		// yet (knownVersion) not by volume. Call with `feeds` locked.
		private Instrument Target(Feed f, DateTime ct)
		{
			DateTime rollDate;
			Instrument byDates = FrontMonth(f.Master, out rollDate);
			if (f.QuoteOnly || f.Mode == "dates" || f.Current == null) return byDates;
			if (IsMonth(f.Mode))
			{
				Instrument pinned = Instrument.GetInstrument(f.Master.Name + " " + f.Mode);
				if (pinned != null) return pinned;   // until changed in the app; a month NinjaTrader doesn't list: by volume
			}
			Instrument next = NextContract(f.Master, f.Current);
			WatchNext(f, next);
			long last;
			if (next == null || !Deciding(ct) || (liveTradeAt.TryGetValue(f.Master.Name, out last) && NowMs() - last < QuietMs))
				return f.Current;   // (a trade of it this recently: CME is open, whatever the PC's clock says)
			DateTime tradeDate = TradeDate(ct), ended = Ended(ct);
			if (byDates != null && Months(byDates) > Months(f.Current) && tradeDate > rollDate.Date.AddDays(2)) return next;
			DayCount cur, nxt;
			if (!sessionVolume.TryGetValue(f.Current.FullName, out cur) || !sessionVolume.TryGetValue(next.FullName, out nxt)
				|| cur.Date != ended || nxt.Date != ended || nxt.Volume <= cur.Volume)
				return f.Current;
			string said = string.Format(Inv, "{0} traded {1:N0} on {2:MM-dd}, {3} {4:N0}", next.FullName, nxt.Volume, ended,
				f.Current.FullName, cur.Volume);
			if (knownVersion < ConfirmsFrom)
			{
				if (knownVersion == 0) return f.Current;   // no server heard from yet: none by volume until one says
				Print("TatankaChartFeed: " + f.Master.Name + " rolls by volume: " + said);   // a server of 23: on these counts
				return next;
			}
			DateTime was;
			if (!askedOn.TryGetValue(f.Master.Name, out was) || was != ended)
			{
				askedOn[f.Master.Name] = ended;
				Enqueue(string.Format(Inv, "U|{0}|{1}|{2}|{3}|{4}|{5:yyyy-MM-dd}", f.Master.Name, f.Current.FullName, cur.Volume,
					next.FullName, nxt.Volume, ended));
				Print("TatankaChartFeed: " + said + ": the server checks it before " + f.Master.Name + " rolls");
			}
			return f.Current;
		}

		// A contract's day volume (NinjaTrader's DailyVolume, live data) at `ct`: counted for its trade date while CME is
		// open, the most heard that day. One heard in the break or a weekend is left out: NinjaTrader starts a contract's
		// count again at its first trade of the next day, and a PC clock behind the exchange's hears that before 17:00
		// (Dec 3 2026: the contract on, counted again from the open, was compared with the next one's count from the
		// day before, and ES, RTY and GC rolled a week early).
		private void Count(Instrument i, long volume, DateTime ct)
		{
			if (i == null || volume <= 0 || Shut(ct)) return;
			DateTime day = TradeDate(ct);
			sessionVolume.AddOrUpdate(i.FullName, k => new DayCount { Date = day, Volume = volume },
				(k, d) => d.Date != day || volume > d.Volume ? new DayCount { Date = day, Volume = volume } : d);
		}

		// The trade date a time belongs to: from the 17:00 CT open, the next day's (the 16:00-17:00 break too).
		private static DateTime TradeDate(DateTime ct)
		{
			return ct.TimeOfDay >= TimeSpan.FromHours(16) ? ct.Date.AddDays(1) : ct.Date;
		}

		// In the break or a weekend, the trade date of the session that ended before it.
		private static DateTime Ended(DateTime ct)
		{
			if (ct.DayOfWeek == DayOfWeek.Saturday) return ct.Date.AddDays(-1);
			if (ct.DayOfWeek == DayOfWeek.Sunday) return ct.Date.AddDays(-2);
			return ct.Date;   // the 16:00-17:00 break (Friday's from 16:00)
		}

		// When a roll by volume is decided: CME shut from 5 minutes before to 5 minutes after (16:05-16:55 on a weekday),
		// so a PC clock a few minutes off still decides in the break.
		private static bool Deciding(DateTime ct)
		{
			return Shut(ct.AddMinutes(-5)) && Shut(ct.AddMinutes(5));
		}

		// The server's K line (24+): a chart future to this contract now, a roll by volume it confirmed or one it found
		// wrong afterwards (the contract before). Its C line goes as for any roll.
		private void Switch(string root, string contract)
		{
			Instrument i = Instrument.GetInstrument(contract);
			if (i == null || i.MasterInstrument == null || i.MasterInstrument.Name != root) return;
			lock (feeds)
				foreach (Feed f in feeds)
					if (!f.QuoteOnly && f.Master.Name == root && f.Current != null && f.Current.FullName != i.FullName)
					{
						Print("TatankaChartFeed: the server rolls " + root + " to " + i.FullName);
						Forward(f, i);
					}
		}

		// By volume: watch `next`'s day volume (instead of whatever was watched before; null: none). Call with `feeds` locked.
		private void WatchNext(Feed f, Instrument next)
		{
			if (f.Next == next || (f.Next != null && next != null && f.Next.FullName == next.FullName)) return;
			Instrument old = f.Next;
			MarketData oldData = f.NextData;
			f.Next = next;
			f.NextData = null;
			if (old != null && oldData != null) old.Dispatcher.InvokeAsync(() => oldData.Update -= OnNextData);
			if (next == null) return;
			next.Dispatcher.InvokeAsync(() =>
			{
				lock (feeds)
				{
					if (f.Next != next || f.NextData != null || !feeds.Contains(f)) return;   // changed or removed meanwhile
					f.NextData = new MarketData(next);
					f.NextData.Update += OnNextData;
				}
			});
		}

		// The next contract's day volume (instrument thread), for rolling by volume; never Market Replay's.
		private void OnNextData(object source, MarketDataEventArgs e)
		{
			if (e.MarketDataType == MarketDataType.DailyVolume && IsLiveData())
				Count(e.Instrument, (long)e.Volume, TimeZoneInfo.ConvertTimeFromUtc(DateTime.UtcNow, Central));
		}

		// The server's choice for a chart future (R line): volume, dates or a month; and the contract it charted last, so
		// rolling by volume never steps back to an older one after NinjaTrader restarts.
		private void SetMode(string root, string mode, string last)
		{
			if (mode != "volume" && mode != "dates" && !IsMonth(mode)) return;
			lock (feeds)
			{
				foreach (Feed f in feeds)
				{
					if (f.QuoteOnly || f.Master.Name != root || f.Current == null) continue;
					f.Mode = mode;
					Instrument had = last.Length > 0 ? Instrument.GetInstrument(last) : null;
					f.Charted = had != null && had.MasterInstrument.Name == root ? had : null;
					DateTime ct = TimeZoneInfo.ConvertTimeFromUtc(DateTime.UtcNow, Central), rollDate;
					Instrument byDates = FrontMonth(f.Master, out rollDate);
					DateTime tradeDate = ct.TimeOfDay >= TimeSpan.FromHours(16) ? ct.Date.AddDays(1) : ct.Date;
					// By volume it carries on from the contract the server charted last: newer than NinjaTrader's dates
					// front (it rolled first), or, just after a start, older (the volumes haven't crossed yet) until
					// the volume rule would have left it anyway, two days after NinjaTrader's roll date, so never an
					// expired one (Expiry carries the contract month, not its last day).
					if (mode == "volume" && had != null && had.MasterInstrument.Name == root && had.FullName != f.Current.FullName
						&& (Months(had) > Months(f.Current) || (held.ContainsKey(root) && Months(had) >= ct.Year * 12 + ct.Month
							&& (byDates == null || Months(byDates) <= Months(had) || tradeDate <= rollDate.Date.AddDays(2)))))
						Forward(f, had);
					Instrument want = Target(f, ct);
					if (want != null && want.FullName != f.Current.FullName) Forward(f, want);
					Release(f);
				}
				heardR = true;
			}
		}

		// Once a minute, on a timer thread.
		private void CheckRolls(object state)
		{
			try { WatchAccounts(); }
			catch (Exception ex) { Print("TatankaChartFeed: account check failed: " + ex.Message); }
			try { CheckData(); }
			catch (Exception ex) { Print("TatankaChartFeed: data connection check failed: " + ex.Message); }
			try
			{
				DateTime ct = TimeZoneInfo.ConvertTimeFromUtc(DateTime.UtcNow, Central);
				lock (feeds)
				{
					foreach (Feed f in feeds)
					{
						Instrument want = Target(f, ct);
						if (want != null && f.Current != null && want.FullName != f.Current.FullName) Forward(f, want);
					}
				}
			}
			catch (Exception ex)
			{
				Print("TatankaChartFeed: rollover check failed: " + ex.Message);
			}
		}

		// NinjaTrader's data connection down (or Market Replay, the Simulated Data Feed): each market's next settlement
		// once it is back is the one NinjaTrader holds then, maybe from before a day missed meanwhile (the add-on may stay
		// connected to the server all along). The roll timer's, once a minute: after a shorter outage, what NinjaTrader
		// holds is still the latest publication.
		private void CheckData()
		{
			if (DataConnected()) return;
			long until = NowMs() + HeldMs;
			lock (feeds)
				foreach (Feed f in feeds) settleHeld[f.Master.Name] = until;
		}

		// The server's requests: GAP lines, read on their own thread until the connection closes.
		private void ReadLoop(NetworkStream stream, int gen)
		{
			try
			{
				using (StreamReader r = new StreamReader(stream, new UTF8Encoding(false), false, 4096, true))
				{
					string line;
					while ((line = r.ReadLine()) != null)
					{
						string[] p = line.Split('|');
						if ((p.Length == 4 || p.Length == 5) && p[0] == "GAP")
						{
							string sym = p[1];
							long from = long.Parse(p[2], Inv), to = long.Parse(p[3], Inv);
							bool live = p.Length == 5 && p[4] == "live", older = p.Length == 5 && p[4] == "older";
							bool minutes = older || (p.Length == 5 && p[4] == "minutes");
							new Thread(() => History(sym, from, to, live, !minutes, gen, older)) { IsBackground = true, Name = "TatankaChartFeed history" }.Start();
						}
						else if (p.Length == 2 && p[0] == "I")
							SetCharts(p[1].Split(new[] { ',' }, StringSplitOptions.RemoveEmptyEntries));
						else if (p.Length == 2 && p[0] == "W")
							SetWatch(p[1].Split(new[] { ',' }, StringSplitOptions.RemoveEmptyEntries));
						else if (p.Length >= 3 && p[0] == "R")
							SetMode(p[1], p[2], p.Length > 3 ? p[3] : "");
						else if (p.Length >= 2 && p[0] == "V")
						{
							int v;
							if (gen == connection && int.TryParse(p[1], NumberStyles.Integer, Inv, out v)) serverVersion = knownVersion = v;
						}
						else if (p.Length == 3 && p[0] == "K")
							Switch(p[1], p[2]);
						else if (p.Length >= 2 && p[0] == "BYE")
						{
							turnedAway = true;   // the send loop hangs up
							Print("TatankaChartFeed: " + p[1] + "; trying again in 30 s");
						}
					}
				}
				readEnded = gen;   // the server closed it: the send loop writes nothing more into it, and connects again
			}
			catch (IOException) { readEnded = gen; }   // it broke (or this end closed it): the same
			catch (ObjectDisposedException) { readEnded = gen; }
			catch (Exception ex)   // one of its lines failed in the add-on: as before 26, this connection goes on with no more
			{                      // of them read (the next connection reads its own), said once per message; not ended for it
				if (ex.Message != readError) Print("TatankaChartFeed: reading the server's lines failed: " + ex.Message);
				readError = ex.Message;
			}
		}

		// The server's chart symbols (Connections > Instruments, sent on connect): forward each root's trades, as the
		// built-in Contracts are. A root the watchlists already quote moves from quotes only to trades. One forwarded
		// that is not in the list (a built-in one, one taken off Instruments while NinjaTrader runs, or a plugin's) is
		// quoted only from now, as a watchlist future (the W line that follows keeps it or drops it): held, it would
		// get no R line and stay held; released, its rolls would go as a chart's C line, which the server drops for a
		// root it does not chart, so it never heard of them (C|..|quote) and took the jump for a move.
		private void SetCharts(string[] roots)
		{
			int added = 0;
			lock (feeds)
			{
				foreach (string root in roots)   // charted from now: its first live trade is still to come
					if (!chartRoots.Contains(root)) { long was; firstLive.TryRemove(root, out was); }
				chartRoots = new HashSet<string>(roots);
				for (int k = 0; k < feeds.Count; k++)
				{
					Feed f = feeds[k];
					if (f.QuoteOnly || f.Current == null || chartRoots.Contains(f.Master.Name)) continue;
					Instrument i = f.Current;
					MarketData md = f.Data;
					if (md != null) i.Dispatcher.InvokeAsync(() => md.Update -= OnMarketData);
					f.Data = null;
					WatchNext(f, null);
					bool was;
					held.TryRemove(f.Master.Name, out was);
					// A new Feed, as from quotes to trades below: a trade subscription the instrument thread hasn't made
					// yet (NinjaTrader starting up) finds the old one gone, so it is never made on a quoted market.
					Feed q = new Feed { Master = f.Master, QuoteOnly = true };
					feeds[k] = q;
					Forward(q, FrontMonth(q.Master) ?? i);
				}
				foreach (string root in roots)
				{
					Feed have = null;
					foreach (Feed f in feeds)
						if (f.Master.Name == root) have = f;
					if (have != null && !have.QuoteOnly) continue;
					Instrument any = have != null ? have.Current : AnyContract(root);
					if (have != null)
					{
						Instrument qi = have.Current;
						MarketData qmd = have.Data;
						if (qi != null && qmd != null) qi.Dispatcher.InvokeAsync(() => qmd.Update -= OnQuoteData);
						lock (quoting) quoting.Remove(root);   // its quote subscription's data, until removed, is left out
						have.Data = null;
						feeds.Remove(have);
					}
					if (any == null)
					{
						if (unknownRoots.Add(root)) Print("TatankaChartFeed: no NinjaTrader instrument for chart symbol " + root);
						continue;
					}
					Feed full = new Feed { Master = any.MasterInstrument };
					feeds.Add(full);
					held[root] = true;   // until its R line (right after this I line)
					Forward(full, FrontMonth(full.Master) ?? any);
					added++;
				}
			}
			if (added > 0) Print("TatankaChartFeed: forwarding " + added + " more chart symbols");
		}

		// The watchlists' futures: quote each root's front month, drop the ones no longer listed. Chart symbols are
		// already forwarded and quoted.
		private void SetWatch(string[] roots)
		{
			HashSet<string> want = new HashSet<string>(roots);
			int added = 0;
			lock (feeds)
			{
				for (int k = feeds.Count - 1; k >= 0; k--)
				{
					Feed f = feeds[k];
					if (!f.QuoteOnly || want.Contains(f.Master.Name)) continue;
					Instrument i = f.Current;
					MarketData md = f.Data;
					if (md != null) i.Dispatcher.InvokeAsync(() => md.Update -= OnQuoteData);
					f.Data = null;
					feeds.RemoveAt(k);
					lock (quoting) quoting.Remove(f.Master.Name);   // what its subscription still delivers is left out
					double d;
					long v;
					lastPrice.TryRemove(f.Master.Name, out d);
					priorClose.TryRemove(f.Master.Name, out d);
					dayVolume.TryRemove(f.Master.Name, out v);
					heardAt.TryRemove(f.Master.Name, out v);
				}
				foreach (string root in want)
				{
					bool have = false;
					foreach (Feed f in feeds)
						if (f.Master.Name == root) have = true;
					if (have) continue;
					Instrument any = AnyContract(root);
					if (any == null)
					{
						if (unknownRoots.Add(root)) Print("TatankaChartFeed: no NinjaTrader instrument for watchlist future " + root);
						continue;
					}
					Feed q = new Feed { Master = any.MasterInstrument, QuoteOnly = true };
					feeds.Add(q);
					Forward(q, FrontMonth(q.Master) ?? any);
					added++;
				}
			}
			if (added > 0) Print("TatankaChartFeed: quoting " + added + " more watchlist futures");
		}

		// Some contract of `root` NinjaTrader knows, to reach its master instrument: the coming 15 months are tried.
		private static Instrument AnyContract(string root)
		{
			DateTime month = DateTime.UtcNow;
			for (int k = 0; k < 15; k++, month = month.AddMonths(1))
			{
				Instrument i = Instrument.GetInstrument(root + " " + month.ToString("MM-yy", Inv));
				if (i != null) return i;
			}
			return null;
		}

		// NinjaTrader returns history in the time zone of Tools > Options > General; read it by name so this compiles
		// on any version, and fall back to the PC's zone. Read again at most once a minute (every trade asks).
		private static volatile TimeZoneInfo ntZone;
		private static long ntZoneAt;
		private static TimeZoneInfo NtZone()
		{
			long now = NowMs();
			TimeZoneInfo z = ntZone;
			if (z != null && now - Interlocked.Read(ref ntZoneAt) < 60000) return z;
			ntZone = z = ReadNtZone();
			Interlocked.Exchange(ref ntZoneAt, now);
			return z;
		}

		private static TimeZoneInfo ReadNtZone()
		{
			try
			{
				foreach (System.Reflection.Assembly a in AppDomain.CurrentDomain.GetAssemblies())
				{
					Type g = a.GetType("NinjaTrader.Core.Globals", false);
					if (g == null) continue;
					System.Reflection.PropertyInfo op = g.GetProperty("GeneralOptions");
					object options = op != null ? op.GetValue(null, null) : null;
					if (options == null) break;
					System.Reflection.PropertyInfo zp = options.GetType().GetProperty("TimeZoneInfo");
					TimeZoneInfo z = zp != null ? zp.GetValue(options, null) as TimeZoneInfo : null;
					if (z != null) return z;
					break;
				}
			}
			catch (Exception) { }
			return TimeZoneInfo.Local;
		}

		// NinjaTrader's user folder (Documents\NinjaTrader 8), where TokenFile is: NinjaTrader.Core.Globals.UserDataDir, read
		// as ReadNtZone reads its options; else the Documents folder's "NinjaTrader 8"
		private static string NtUserDir()
		{
			try
			{
				foreach (System.Reflection.Assembly a in AppDomain.CurrentDomain.GetAssemblies())
				{
					Type g = a.GetType("NinjaTrader.Core.Globals", false);
					if (g == null) continue;
					System.Reflection.PropertyInfo p = g.GetProperty("UserDataDir");
					object v = p != null ? p.GetValue(null, null) : null;
					if (v == null)
					{
						System.Reflection.FieldInfo f = g.GetField("UserDataDir");
						v = f != null ? f.GetValue(null) : null;
					}
					string dir = v as string;
					if (!string.IsNullOrEmpty(dir)) return dir;
					break;
				}
			}
			catch (Exception) { }
			return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "NinjaTrader 8");
		}

		// The token a HELLO line carries: TokenFile's first line that isn't blank, else Token. said: where it came from, for
		// NinjaScript Output (never the token itself); null when there is no file (nothing to say, as before).
		private static string ReadToken(string dir, out string said)
		{
			string path = Path.Combine(dir ?? "", TokenFile), fallback = Token.Length > 0 ? "the token in the add-on" : "no token";
			try
			{
				if (!File.Exists(path))
				{
					said = null;
					return Token;
				}
				foreach (string line in File.ReadAllLines(path))
				{
					string t = line.Trim('\uFEFF', ' ', '\t', '\r', '\n');
					if (t.Length == 0) continue;
					said = "the token from " + path;
					return t;
				}
				said = path + " is empty: " + fallback;
			}
			catch (Exception ex)
			{
				said = path + " could not be read (" + ex.Message + "): " + fallback;
			}
			return Token;
		}

		private static long ToUtcMs(DateTime t, TimeZoneInfo zone)
		{
			return new DateTimeOffset(TimeZoneInfo.ConvertTimeToUtc(DateTime.SpecifyKind(t, DateTimeKind.Unspecified), zone)).ToUnixTimeMilliseconds();
		}

		// Waits (on a history thread) until NinjaTrader's data connection is up (at NinjaTrader's start the add-on runs
		// before it), then 5 s more; false if the server connection it was asked on has closed meanwhile.
		private bool WaitDataUp(int gen, string sym)
		{
			bool waited = false;
			while (gen == connection && !DataConnected())
			{
				if (!waited) Print("TatankaChartFeed: history for " + sym + " waits for NinjaTrader's data connection");
				waited = true;
				Thread.Sleep(DataWaitMs);
			}
			if (waited) Thread.Sleep(DataWaitMs);
			return gen == connection;
		}

		// A history line (X, Y, Z), sent only on the connection it was asked on: one that closed meanwhile has its
		// requests asked again by the server, and a stray Z there would close the wrong window.
		private void EnqueueHistory(int gen, string line)
		{
			Enqueue("\u0001" + gen.ToString(Inv) + "\u0001" + line);
		}

		// Writes a queued line, unless it is a history line asked on another connection. marks: the server takes a T line's
		// 7th field (its V line); a trade queued with one goes without it to a server that doesn't.
		private static void Send(StreamWriter w, string line, int gen, bool marks)
		{
			if (line.Length > 0 && line[0] == '\u0003')   // a trade with its own time (OnMarketData)
			{
				line = line.Substring(1);
				if (!marks) line = line.Substring(0, line.LastIndexOf('|'));
				w.WriteLine(line);
				return;
			}
			if (line.Length > 0 && line[0] == '\u0001')
			{
				int end = line.IndexOf('\u0001', 1);
				if (end < 0 || line.Substring(1, end - 1) != gen.ToString(Inv)) return;
				line = line.Substring(end + 1);
			}
			else if (line.Length > 0 && line[0] == '\u0002')   // a settlement heard live (Settled), stamped with when
			{
				int end = line.IndexOf('\u0002', 1);
				long heard;
				if (end < 0) return;
				bool old = !long.TryParse(line.Substring(1, end - 1), NumberStyles.Integer, Inv, out heard) || NowMs() - heard > SettleLiveMs;
				line = line.Substring(end + 1) + (old ? "|held" : "");   // heard longer ago: maybe an earlier day's
			}
			w.WriteLine(line);
		}

		// From the data provider, not only what NinjaTrader recorded itself while it ran (a stretch it was closed for is
		// not in its own database); of this very contract, not merged with the one before it (by the global Merge policy
		// a contract after a by-volume roll would come back as the older one, back-adjusted). Set by name: it compiles
		// whichever namespace the enums are in.
		private static void HistoryPolicies(BarsRequest req)
		{
			SetEnum(req, "LookupPolicy", "Provider");
			SetEnum(req, "MergePolicy", "DoNotMerge");
		}

		private static void SetEnum(object target, string property, string value)
		{
			try
			{
				System.Reflection.PropertyInfo p = target.GetType().GetProperty(property);
				if (p != null && p.CanWrite && p.PropertyType.IsEnum) p.SetValue(target, Enum.Parse(p.PropertyType, value), null);
			}
			catch (Exception) { }   // a NinjaTrader without it: its own setting applies
		}

		// A live market-data feed is connected: a connection's price feed (PriceStatus; Status is its order side), not
		// Playback, not the Simulated Data Feed.
		private static bool DataConnected()
		{
			Connection playback = Connection.PlaybackConnection;
			if (playback != null && playback.Status == ConnectionStatus.Connected) return false;
			lock (Connection.Connections)
			{
				foreach (Connection c in Connection.Connections)
				{
					string provider = c.Options != null ? c.Options.Provider.ToString() : "";
					if (c.PriceStatus == ConnectionStatus.Connected && provider != "Simulator" && provider != "Playback")
						return true;
				}
			}
			return false;
		}

		// One GAP answered, on its own thread: [fromMs, toMs] of each contract in turn (Segments), as trades, or as 1-minute
		// bars when the stretch is long, the provider keeps no tick history, or the server asks for minutes; then Z.
		// older: from before the server's stored data, each contract by NinjaTrader's roll dates alone.
		private void History(string sym, long fromMs, long toMs, bool live, bool ticks, int gen, bool older = false)
		{
			try
			{
				if (!WaitDataUp(gen, sym)) return;
				long cut;
				if (live) toMs = firstLive.TryGetValue(sym, out cut) ? cut : Math.Max(toMs, NowMs());
				if (toMs <= fromMs)
				{
					EnqueueHistory(gen, "Z|" + sym + "|none|0|nothing before the first live trade");
					return;
				}
				Instrument current = null, charted = null;
				lock (feeds)
					foreach (Feed f in feeds)
						if (f.Master.Name == sym && !f.QuoteOnly) { current = f.Current; charted = f.Charted; }
				if (current == null)
				{
					EnqueueHistory(gen, "Z|" + sym + "|none|0|not forwarded");
					return;
				}
				if (ticks && toMs - fromMs > TickHistoryMaxMs) ticks = false;
				List<KeyValuePair<Instrument, long>> segs = Segments(older ? null : charted, current, fromMs, toMs, older);
				if (segs.Count == 0)
				{
					EnqueueHistory(gen, "Z|" + sym + "|minutes|0|ok");   // before the first roll date NinjaTrader knows
					return;
				}
				while (true)
				{
					int sent = 0;
					string error = null;
					for (int k = 0; k < segs.Count && error == null; k++)
					{
						long a = Math.Max(fromMs, segs[k].Value), b = k + 1 < segs.Count ? segs[k + 1].Value : toMs;
						int got = Fetch(sym, segs[k].Key, a, b, ticks, gen, out error);
						if (got < 0) return;   // its connection closed: the server asks again
						sent += got;
					}
					// No tick history here: 1-minute bars, if any could be stored (a stretch with no whole minute in it, the
					// usual reconnect's, is answered as its trades were: asking again as bars only doubled the tries)
					if (ticks && (sent == 0 || error != null) && WholeMinute(fromMs, toMs))
					{
						ticks = false;
						continue;
					}
					if (!RoomFor(gen)) return;
					if (error != null)
					{
						EnqueueHistory(gen, "Z|" + sym + "|error|0|" + error);
						Print("TatankaChartFeed: no history for " + sym + ": " + error);
					}
					else
					{
						EnqueueHistory(gen, string.Format(Inv, "Z|{0}|{1}|{2}|ok", sym, ticks ? "ticks" : "minutes", sent));
						Print("TatankaChartFeed: sent " + sent + " " + (ticks ? "trades" : "1-minute bars") + " of " + sym + " history");
					}
					return;
				}
			}
			catch (Exception ex)
			{
				EnqueueHistory(gen, "Z|" + sym + "|error|0|" + ex.Message);
			}
		}

		// Whether a whole minute [m, m + 60 s] fits in [fromMs, toMs]: 1-minute bars store nothing of a stretch without
		// one (Fetch sends those closing in it, the server keeps the whole minutes inside it).
		private static bool WholeMinute(long fromMs, long toMs)
		{
			long m = (fromMs + 59999) / 60000 * 60000;
			return m + 60000 <= toMs;
		}

		// The contract charted at each time of [fromMs, toMs], oldest first, each with the time it starts: NinjaTrader's
		// front month by its roll dates (each from the 17:00 CT open of its roll date's session), never older than the
		// one the server charted last (null: unknown) nor newer than the one forwarded now. older: none for a time before
		// the first roll date it knows (an empty list when all of it is), rather than a guess.
		private static List<KeyValuePair<Instrument, long>> Segments(Instrument charted, Instrument current, long fromMs, long toMs, bool older = false)
		{
			int cur = Months(current), oldest = charted != null ? Months(charted) : int.MinValue;
			List<KeyValuePair<int, long>> sched = new List<KeyValuePair<int, long>>();   // contract month, its start
			foreach (Rollover r in current.MasterInstrument.RolloverCollection)
			{
				DateTime eve = r.Date.Date.AddDays(-1);
				long start = new DateTimeOffset(TimeZoneInfo.ConvertTimeToUtc(
					new DateTime(eve.Year, eve.Month, eve.Day, 17, 0, 0, DateTimeKind.Unspecified), Central)).ToUnixTimeMilliseconds();
				sched.Add(new KeyValuePair<int, long>(r.ContractMonth.Year * 12 + r.ContractMonth.Month, start));
			}
			sched.Sort((x, y) => x.Value.CompareTo(y.Value));
			List<long> points = new List<long> { fromMs };
			foreach (KeyValuePair<int, long> e in sched)
				if (e.Value > fromMs && e.Value < toMs) points.Add(e.Value);
			List<KeyValuePair<Instrument, long>> segs = new List<KeyValuePair<Instrument, long>>();
			int had = int.MinValue;
			foreach (long t in points)
			{
				int m = int.MinValue;
				foreach (KeyValuePair<int, long> e in sched)
					if (e.Value <= t) m = e.Key;
				if (m == int.MinValue && older) continue;   // before any roll it knows: no contract to ask
				if (m == int.MinValue) m = oldest != int.MinValue ? oldest : cur;   // before any roll it knows
				m = Math.Min(Math.Max(m, oldest), cur);
				if (m == had) continue;
				Instrument i = m == cur ? current : m == oldest ? charted
					: Instrument.GetInstrument(current.MasterInstrument.Name + " " + (((m - 1) % 12) + 1).ToString("00", Inv) + "-" + (((m - 1) / 12) % 100).ToString("00", Inv));
				if (i == null) continue;   // a month NinjaTrader doesn't know: the one before goes on
				segs.Add(new KeyValuePair<Instrument, long>(i, t));
				had = m;
			}
			if (segs.Count == 0 && !older) segs.Add(new KeyValuePair<Instrument, long>(current, fromMs));
			return segs;
		}

		// [a, b] of one contract from NinjaTrader, its lines queued as they come (waiting for room). The count sent; -1 when
		// its connection closed; `error` after the retries (30 s apart) failed: an error NinjaTrader gives, twice more (one
		// that answered every request with Panic until it was restarted had each tried 22 times, as trades then as bars);
		// no answer, or an error while its data connection is down, ten times more (it may come up meanwhile).
		private int Fetch(string sym, Instrument instrument, long a, long b, bool ticks, int gen, out string error)
		{
			error = null;
			int errors = 0, silent = 0;
			while (true)
			{
				if (!WaitDataUp(gen, sym)) return -1;
				TimeZoneInfo zone = NtZone();
				DateTime from = TimeZoneInfo.ConvertTimeFromUtc(DateTimeOffset.FromUnixTimeMilliseconds(a).UtcDateTime, zone);
				DateTime to = TimeZoneInfo.ConvertTimeFromUtc(DateTimeOffset.FromUnixTimeMilliseconds(b).UtcDateTime, zone);
				BarsRequest req = new BarsRequest(instrument, from, to);
				req.BarsPeriod = new BarsPeriod { BarsPeriodType = ticks ? BarsPeriodType.Tick : BarsPeriodType.Minute, Value = 1 };
				req.TradingHours = instrument.MasterInstrument.TradingHours;
				HistoryPolicies(req);
				lock (requests) requests.Add(req);
				Print("TatankaChartFeed: filling " + instrument.FullName + " " + from.ToString("MM-dd HH:mm", Inv) + " to "
					+ to.ToString("MM-dd HH:mm", Inv) + " (" + zone.Id + ") from NinjaTrader's " + (ticks ? "trades" : "1-minute bars"));
				try
				{
					ManualResetEventSlim answered = new ManualResetEventSlim(false);
					BarsRequest got = null;
					ErrorCode code = ErrorCode.NoError;
					string message = "";
					req.Request((bars, e, m) => { got = bars; code = e; message = m; answered.Set(); });
					bool came = answered.Wait(HistoryWaitMs);
					if (gen != connection) return -1;
					if (came && code == ErrorCode.NoError && got != null)
					{
						int sent = 0;
						for (int i = 0; i < got.Bars.Count; i++)
						{
							long t = ToUtcMs(got.Bars.GetTime(i), zone), v = Convert.ToInt64(got.Bars.GetVolume(i));
							if (ticks)
							{
								if (t <= a || t >= b || v <= 0) continue;
								if (!RoomFor(gen)) return -1;
								EnqueueHistory(gen, string.Format(Inv, "X|{0}|{1}|{2}|{3}", sym, t, got.Bars.GetClose(i), v));
							}
							else
							{
								long open = t - 60000;   // NinjaTrader stamps a minute bar at its close
								if (open < a - 60000 || t > b) continue;
								if (!RoomFor(gen)) return -1;
								EnqueueHistory(gen, string.Format(Inv, "Y|{0}|{1}|{2}|{3}|{4}|{5}|{6}", sym, open, got.Bars.GetOpen(i),
									got.Bars.GetHigh(i), got.Bars.GetLow(i), got.Bars.GetClose(i), v));
							}
							sent++;
						}
						return sent;
					}
					bool failed = came && code != ErrorCode.NoError;
					if (failed && DataConnected() ? ++errors > HistoryErrorRetries : ++silent > HistoryRetries)
					{
						error = failed ? code + " " + message : "no answer from NinjaTrader";
						return 0;
					}
				}
				finally
				{
					lock (requests) requests.Remove(req);
					req.Dispose();
				}
				Thread.Sleep(HistoryRetryMs);
			}
		}

		private bool RoomFor(int gen)
		{
			while (queue.Count >= MaxQueue / 2 && gen == connection) Thread.Sleep(10);
			return gen == connection;
		}

		// Your fills and positions, read-only: every account NinjaTrader has (accounts that connect later are picked up
		// within a minute), with the fills it already has for this session and its open positions.
		private void WatchAccounts()
		{
			List<Account> added = new List<Account>();
			lock (Account.All)
				lock (watchedAccounts)
					foreach (Account a in Account.All)
						if (!watchedAccounts.Contains(a) && !IsReplayAccount(a))
						{
							watchedAccounts.Add(a);
							a.ExecutionUpdate += OnExecutionUpdate;
							a.PositionUpdate += OnPositionUpdate;
							added.Add(a);
						}
			foreach (Account a in added)
			{
				SendFills(a);
				SendPositions(a);
			}
		}

		// Market Replay (Playback101) and Strategy Analyzer (Backtest) fills are not trades: they stay out of the journal.
		private static bool IsReplayAccount(Account a)
		{
			string n = a.Name ?? "";
			return n.StartsWith("Playback", StringComparison.OrdinalIgnoreCase) || n.StartsWith("Backtest", StringComparison.OrdinalIgnoreCase);
		}

		private void SendFills(Account a)
		{
			lock (a.Executions)
				foreach (Execution x in a.Executions) EnqueueFill(x);
		}

		private void OnExecutionUpdate(object sender, ExecutionEventArgs e)
		{
			long now = NowMs(), at = EnqueueFill(e.Execution);
			if (e.Execution == null) return;
			Account a = e.Execution.Account ?? sender as Account;
			// A live fill (not the session's again, from SendFills) times the account's fills' clock. One over a minute
			// off is not live (an execution NinjaTrader restored) and is left out.
			if (a != null && at != 0 && Math.Abs(at - now) <= 60000) fillOffset[Clean(a.Name)] = at - now;
			MarkChanged(a, e.Execution.Instrument);
		}

		private void OnPositionUpdate(object sender, PositionEventArgs e)
		{
			if (e.Position != null) MarkChanged(e.Position.Account ?? sender as Account, e.Position.Instrument);
		}

		private static string Key(string account, Instrument i)
		{
			return Clean(account) + "|" + Clean(i.FullName);
		}

		// Each change (a new entry, not the one SendChanged may be reading) puts the P line off to a second after it, so
		// both events of each fill are in by then, in either order.
		private void MarkChanged(Account a, Instrument i)
		{
			if (a == null || i == null) return;
			DateTime now = DateTime.UtcNow;
			changed.AddOrUpdate(Key(a.Name, i), k => new Changed { Account = a, Instrument = i, First = now, At = now },
				(k, was) => new Changed { Account = a, Instrument = i, First = was.First, At = now });
		}

		// Now on the account's fills' clock, which a P line carries: after every fill it counts and before any to come,
		// however far off the PC's clock is. A position's own P line (key: its account and contract) is never before
		// that contract's last line or the account's last connect; a connect's (key null), never before the account's
		// last line. From its last live fill, less 2.25 s, the longest a position waits to be read (a second with no
		// change, then the send loop's next round): a P line read after a fill comes out at that fill's millisecond
		// (its contract's last line), so a fill made before the read but reported after it sorts after the P line,
		// however much slower its report was. Not at the account's last line: a fill of another contract in between
		// would put it after the fill it does not count. Early is safe: it is never before its last line, and the
		// server keeps one P line per account, contract and millisecond, so the next one clamped to the same
		// millisecond replaces it (which also puts right one that came out late, after a fill it did not count). Until
		// the account's first live fill, the PC's clock or the market data's, whichever is earlier (until NinjaTrader's
		// first live trade, the PC's).
		private long FillClock(Account a, string key)
		{
			long now = NowMs(), off, last;
			long at = fillOffset.TryGetValue(Clean(a.Name), out off) ? now + off - 2250 : now + Math.Min(0, Interlocked.Read(ref clockOffset));
			if (key == null) return sentAt.TryGetValue(Clean(a.Name), out last) ? Math.Max(at, last) : at;
			if (sentAtC.TryGetValue(key, out last)) at = Math.Max(at, last);
			return snapAt.TryGetValue(Clean(a.Name), out last) ? Math.Max(at, last) : at;
		}

		// Once a second, from the send loop: a P line for each position whose last change was a second ago or more (by
		// then the fills that changed it are in), or whose first was 5 s ago (changes that keep coming) and its last
		// 0.2 s ago (both events of a fill are in), or whose first was 10 s ago (changes that never stop), as NinjaTrader
		// has it now.
		private void SendChanged()
		{
			DateTime now = DateTime.UtcNow, due = now.AddSeconds(-1), cap = now.AddSeconds(-5), quiet = now.AddMilliseconds(-200),
				stop = now.AddSeconds(-10);
			foreach (KeyValuePair<string, Changed> kv in changed)
			{
				Changed c = kv.Value;   // removed only if it is still this one: changed again meanwhile, it waits
				if ((c.At > due && (c.First > cap || c.At > quiet) && c.First > stop) ||
					!((ICollection<KeyValuePair<string, Changed>>)changed).Remove(kv)) continue;
				long at = FillClock(c.Account, kv.Key);
				Enqueue(PositionLine(c.Account, c.Instrument, at));
				Sent(c.Account.Name, kv.Key, at);
			}
		}

		// On each connect, and for an account first seen: every open position, then P|<account>|<ms> (the others are
		// flat), all at one time.
		private void SendPositions(Account a)
		{
			long at = FillClock(a, null);
			List<Instrument> open = new List<Instrument>();
			lock (a.Positions)
				foreach (Position p in a.Positions)
					if (p.Instrument != null && p.MarketPosition != MarketPosition.Flat && p.Quantity > 0) open.Add(p.Instrument);
			foreach (Instrument i in open) Enqueue(PositionLine(a, i, at));
			Enqueue(string.Format(Inv, "P|{0}|{1}", Clean(a.Name), at));
			Sent(a.Name, null, at);
			snapAt.AddOrUpdate(Clean(a.Name), at, (k, was) => Math.Max(was, at));
		}

		// A line's time, for its account and its contract (key, if one).
		private void Sent(string account, string key, long at)
		{
			sentAt.AddOrUpdate(Clean(account), at, (k, was) => Math.Max(was, at));
			if (key != null) sentAtC.AddOrUpdate(key, at, (k, was) => Math.Max(was, at));
		}

		private static string PositionLine(Account a, Instrument i, long at)
		{
			int qty = 0;
			double avg = 0;
			lock (a.Positions)
				foreach (Position p in a.Positions)
					if (p.Instrument != null && p.Instrument.FullName == i.FullName && p.MarketPosition != MarketPosition.Flat)
					{
						qty = p.MarketPosition == MarketPosition.Long ? p.Quantity : -p.Quantity;
						avg = p.AveragePrice;
					}
			MasterInstrument m = i.MasterInstrument;
			return string.Format(Inv, "P|{0}|{1}|{2}|{3}|{4}|{5}|{6}", Clean(a.Name), Clean(m.Name), Clean(i.FullName), at, qty,
				avg, m.PointValue);
		}

		private static string Clean(string s)
		{
			return (s ?? "").Replace('|', '/').Replace('\r', ' ').Replace('\n', ' ');
		}

		// Its time (UTC ms), 0 when there is no fill to send.
		private long EnqueueFill(Execution x)
		{
			if (x == null || x.Instrument == null || x.Quantity <= 0) return 0;
			MasterInstrument m = x.Instrument.MasterInstrument;
			string account = x.Account != null ? x.Account.Name : "?";
			long at = ToUtcMs(x.Time, NtZone());
			Sent(account, Key(account, x.Instrument), at);
			Enqueue(string.Format(Inv, "E|{0}|{1}|{2}|{3}|{4}|{5}|{6}|{7}|{8}|{9}|{10}|{11}",
				Clean(account), Clean(m.Name), Clean(x.Instrument.FullName), at,
				x.Price, x.Quantity, x.MarketPosition == MarketPosition.Long ? 1 : -1, m.PointValue, x.Commission,
				Clean(x.ExecutionId), Clean(x.OrderId), Clean(x.Name)));
			return at;
		}

		// Runs on NinjaTrader's instrument thread: only format and enqueue, never touch the network here.
		private void OnMarketData(object source, MarketDataEventArgs e)
		{
			string sym = e.Instrument.MasterInstrument.Name;
			heardAt[sym] = NowMs();   // its data still comes: its Q lines go on
			if (e.MarketDataType == MarketDataType.Last)
			{
				if (e.Volume <= 0) return;
				long at = ToUtcMs(e.Time, NtZone()), seen;   // newer than any before on its contract (held or not live too)?
				bool had = newestAt.TryGetValue(e.Instrument.FullName, out seen), newer = had && at > seen;
				if (!had || newer) newestAt[e.Instrument.FullName] = at;
				if (held.ContainsKey(sym) || !IsLiveData()) return;   // held: maybe the wrong contract
				if (ReferenceEquals(Interlocked.Exchange(ref lastTrade, e), e)) return;   // the very same event again
				// NinjaTrader replays the last trade when it subscribes or reconnects: in the 16:00 break (it became the next
				// session's first print, at the last one's close), over a weekend. It keeps its own time: one older than
				// ReplayMs is left out, unless more than ReplayRun come in a row, each within ReplayRunMs of the one before
				// (the PC's clock is off, and every trade looks old: from then on they go). Replays, one a reconnect, come
				// minutes or hours apart, so they never add up to a run. Once a minute of its live trades has told the
				// market's clock from the PC's (Clock), a trade is judged by the market's: StaleMs old is a replay, so one
				// after an outage of a few minutes is left out too; a run measures it again (the PC's clock set meanwhile).
				// A replay is never newer than the trades before it on its contract: one that is only has to be under
				// ReplayMs old by the market's clock (the PC's clock set forward, trades delivered late, a quiet market's
				// each), and only such trades (or a run) set the market's clock, so replays never move it back.
				long now = NowMs(), prev, lag;
				Clock ck = clocks.GetOrAdd(sym, k => new Clock());
				bool known, ran = false;
				lock (ck) { known = ck.Known; lag = now + ck.Offset - at; }
				if (known ? lag > (newer ? ReplayMs : StaleMs) : now - at > ReplayMs)
				{
					bool near = replayAt.TryGetValue(sym, out prev) && now - prev <= ReplayRunMs;
					replayAt[sym] = now;
					if (replays.AddOrUpdate(sym, 1, (k, n) => near || n > ReplayRun ? Math.Min(n, ReplayRun) + 1 : 1) <= ReplayRun) return;
					ran = true;
				}
				else replays[sym] = 0;
				double price = e.Instrument.MasterInstrument.RoundToTickSize(e.Price);
				VolumeCheck vc = volumeChecks.GetOrAdd(sym, k => new VolumeCheck());
				lock (vc) vc.Sent += (long)e.Volume;
				liveTradeAt[sym] = now;
				int side = (e.Ask > 0 && price >= e.Ask) ? 1 : (e.Bid > 0 && price <= e.Bid) ? -1 : 0;
				lastPrice[sym] = price;
				// Older than the second its history request stops at (firstLive: NinjaTrader's catch-up of recent trades as
				// it starts mid-session, its last trade first or newest first): that history holds it too. Its own time
				// goes with it, to a server that takes it (Send), which keeps such a trade once.
				long first;
				string t = string.Format(Inv, "T|{0}|{1}|{2}|{3}|{4}", sym, now, price, e.Volume, side);
				Enqueue(firstLive.TryGetValue(sym, out first) && at < first ? "\u0003" + t + "|" + at.ToString(Inv) : t);
				lock (ck)
				{
					if (ran) ck.Max = long.MinValue;   // measured again from this one on
					if ((ran || newer) && at - now > ck.Max) ck.Max = at - now;   // never from a replay
					if (ck.Until == 0) ck.Until = now + 60000;   // its first: a minute of them before it is known
					else if (ran || now >= ck.Until)
					{
						if (ck.Max != long.MinValue)
						{
							ck.Offset = ck.Max;
							ck.Known = true;
						}
						ck.Max = long.MinValue;
						ck.Until = now + 60000;
					}
				}
				if (now >= Interlocked.Read(ref nextClock))   // against the PC's: P lines' clock until an account's first fill
				{
					Interlocked.Exchange(ref nextClock, now + 60000);
					Interlocked.Exchange(ref clockOffset, at - now);
				}
				if (!firstLive.ContainsKey(sym)) firstLive.TryAdd(sym, at / 1000 * 1000);
			}
			else if (e.MarketDataType == MarketDataType.LastClose && e.Price > 0)
			{
				if (IsLiveData()) priorClose[sym] = e.Price;
			}
			else if (e.MarketDataType == MarketDataType.Settlement) Settled(sym, e.Price);
			else if (e.MarketDataType == MarketDataType.DailyVolume && IsLiveData())
			{
				dayVolume[sym] = e.Volume;
				CheckVolume(sym, (long)e.Volume);
				Count(e.Instrument, (long)e.Volume, TimeZoneInfo.ConvertTimeFromUtc(DateTime.UtcNow, Central));
			}
		}

		// Trades sent against NinjaTrader's own count of the day's contracts, from the first count this add-on saw: once
		// 5,000 contracts in, NinjaScript Output says whether they agree (each trade sent once) and warns if not.
		private void CheckVolume(string sym, long daily)
		{
			if (daily <= 0 || !IsLiveData()) return;
			VolumeCheck vc = volumeChecks.GetOrAdd(sym, k => new VolumeCheck());
			lock (vc)
			{
				if (vc.Base < 0 || daily < vc.Base) { vc.Base = daily; vc.Sent = 0; return; }   // first count, or a new day
				long counted = daily - vc.Base;
				if (counted < 5000) return;
				double ratio = vc.Sent / (double)counted;
				bool ok = ratio > 0.8 && ratio < 1.25;
				if (ok && !vc.Reported)
				{
					vc.Reported = true;
					Print(string.Format(Inv, "TatankaChartFeed: {0} volume check OK: sent {1:N0}, NinjaTrader counted {2:N0}", sym, vc.Sent, counted));
				}
				else if (!ok && DateTime.UtcNow >= vc.NextWarning)
				{
					vc.NextWarning = DateTime.UtcNow.AddMinutes(30);
					Print(string.Format(Inv, "TatankaChartFeed: {0} sent {1:N0} contracts while NinjaTrader counted {2:N0} ({3:0.00}x): trades are not reaching the server one for one", sym, vc.Sent, counted, ratio));
				}
				if (counted >= 500000) { vc.Base = daily; vc.Sent = 0; }   // a fresh window now and then
			}
		}

		// A watchlist future's quote (instrument thread): remember the numbers; the send loop writes Q lines. Under the
		// lock Quoting changes the contract under, so no old contract's number is put back after it took them out.
		private void OnQuoteData(object source, MarketDataEventArgs e)
		{
			lock (quoting) OnQuote(e);
		}

		private void OnQuote(MarketDataEventArgs e)
		{
			string sym = e.Instrument.MasterInstrument.Name;
			Instrument cur;
			if (!quoting.TryGetValue(sym, out cur) || cur.FullName != e.Instrument.FullName) return;   // not the contract quoted now
			heardAt[sym] = NowMs();
			if (e.MarketDataType == MarketDataType.Last && e.Price > 0)
			{
				if (IsLiveData()) lastPrice[sym] = e.Price;
			}
			else if (e.MarketDataType == MarketDataType.LastClose && e.Price > 0)
			{
				if (IsLiveData()) priorClose[sym] = e.Price;
			}
			else if (e.MarketDataType == MarketDataType.DailyVolume)
			{
				if (IsLiveData()) dayVolume[sym] = e.Volume;
			}
			else if (e.MarketDataType == MarketDataType.Settlement) Settled(sym, e.Price);
		}

		// A settlement from NinjaTrader's data: sent when it changes (the exchange published the day's). Never Market
		// Replay's or the Simulated Data Feed's, nor kept to send again on a connect: a replayed day's replaced the real one.
		// The first after subscribing or after the data connection was down is the one NinjaTrader held (held), which
		// the server may place a day back; a later change is the latest publication, heard live. That one is queued
		// stamped with when it was heard: if it waits for the server (away) over SettleLiveMs, it goes held (Send).
		private void Settled(string sym, double price)
		{
			if (price <= 0 || !IsLiveData()) return;
			long until, now = NowMs();
			bool held = settleHeld.TryRemove(sym, out until) && now <= until;
			double was;
			if (settlement.TryGetValue(sym, out was) && was == price) return;
			settleSeen[sym] = new KeyValuePair<long, bool>(now, held);
			settlement[sym] = price;
			if (held) Enqueue(string.Format(Inv, "S|{0}|{1}|held", sym, price));
			else Enqueue("\u0002" + now.ToString(Inv) + "\u0002" + string.Format(Inv, "S|{0}|{1}", sym, price));
		}

		// Market Replay (Playback) and the Simulated Data Feed must never reach the live charts or alerts. The
		// provider is compared by name so this compiles whatever NinjaTrader calls its other providers.
		private static bool IsLiveData()
		{
			Connection playback = Connection.PlaybackConnection;
			if (playback != null && playback.Status == ConnectionStatus.Connected) return false;
			lock (Connection.Connections)
			{
				foreach (Connection c in Connection.Connections)
					if (c.Status == ConnectionStatus.Connected && c.Options != null && c.Options.Provider.ToString() == "Simulator")
						return false;
			}
			return true;
		}

		private void Enqueue(string line)
		{
			if (queue == null) return;
			try
			{
				while (!queue.TryAdd(line))
				{
					string old;
					if (queue.TryTake(out old))   // full: drop oldest, keep newest
					{
						Interlocked.Increment(ref dropped);
						firstLive.Clear();   // a first trade may be the one dropped: taken again from one still queued
						resendQueued = false;   // ...and fills queued for the server: sent again on connecting
					}
				}
			}
			catch (InvalidOperationException) { } // adding completed: shutting down
		}

		private static long NowMs() { return DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(); }

		// The watchlist's Q lines (the send loop's, once a second): each symbol's last price, only while its market data
		// comes and NinjaTrader's live data is connected. A price that stopped (the data connection lost, Market Replay
		// or the Simulated Data Feed connected, the market shut for the weekend) is not sent again as a fresh one: the
		// server's next source (IBKR, Yahoo) takes over and says how current it is.
		private void SendQuotes(StreamWriter w)
		{
			if (!DataConnected() || !IsLiveData()) return;
			long now = NowMs();
			foreach (KeyValuePair<string, double> kv in lastPrice)
			{
				double prev;
				long vol, at;
				if (!priorClose.TryGetValue(kv.Key, out prev) || !heardAt.TryGetValue(kv.Key, out at) || now - at > QuoteLiveMs) continue;
				if (dayVolume.TryGetValue(kv.Key, out vol))
					w.WriteLine(string.Format(Inv, "Q|{0}|{1}|{2}|{3}", kv.Key, kv.Value, prev, vol));
				else w.WriteLine(string.Format(Inv, "Q|{0}|{1}|{2}", kv.Key, kv.Value, prev));
			}
		}

		// The symbols with an S line still queued (heard while the server was away): those come in order, each marked as
		// when it was heard (Send), so none is sent again on connecting. Sent first, held, it took a value heard live
		// today for the day before's, and put the one queued before it a day on.
		private HashSet<string> QueuedSettlements()
		{
			HashSet<string> syms = new HashSet<string>();
			foreach (string queued in queue)
			{
				string line = queued;
				if (line.Length > 0 && line[0] == '\u0002') line = line.Substring(line.IndexOf('\u0002', 1) + 1);
				if (!line.StartsWith("S|", StringComparison.Ordinal)) continue;
				string[] p = line.Split('|');
				if (p.Length >= 3) syms.Add(p[1]);
			}
			return syms;
		}

		// The chart futures with a C line still queued (a roll while the server was away).
		private HashSet<string> QueuedContracts()
		{
			HashSet<string> roots = new HashSet<string>();
			foreach (string line in queue)
			{
				if (!line.StartsWith("C|", StringComparison.Ordinal)) continue;
				string[] p = line.Split('|');
				if (p.Length == 3) roots.Add(p[1]);
			}
			return roots;
		}

		// Whether a marked trade taken from the queue waits for the server's V line still: none has come on this
		// connection, one still may (VersionWaitMs from connecting: a server before 23 sends none) and the queue has room
		// (under three quarters full: it drops its oldest when full, and nothing is dropped for the wait).
		private bool Holds(System.Diagnostics.Stopwatch waited)
		{
			return serverVersion == 0 && waited.ElapsedMilliseconds < VersionWaitMs && queue.Count < MaxQueue / 4 * 3;
		}

		private void SendLoop()
		{
			CancellationToken ct = cts.Token;
			while (!ct.IsCancellationRequested)
			{
				if (turnedAway)   // what this one queued meanwhile the other add-on sent; once let in, the gap fill has the rest
				{
					string drop;
					while (queue.TryTake(out drop)) { }
					heldLine = null;
					firstLive.Clear();
					resendQueued = false;
					turnedAway = false;
				}
				try
				{
					using (TcpClient client = new TcpClient())
					{
						client.NoDelay = true;
						client.Connect(Host, Port);
						using (StreamWriter w = new StreamWriter(client.GetStream(), new UTF8Encoding(false)))
						{
							w.NewLine = "\n";
							serverVersion = 0;   // until this server's V line
							string said, token = ReadToken(TokenDir, out said);
							if (said != tokenSaid)
							{
								tokenSaid = said;
								if (said != null) Print("TatankaChartFeed: " + said);
							}
							w.WriteLine("HELLO|" + token + "|" + Version);
							heardR = false;
							lock (feeds)   // (Forward and Release queue theirs with it locked)
							{
								// Not for one whose roll is still queued: the trades queued before it are the old contract's,
								// and the server takes the roll as its C line comes, in order.
								HashSet<string> rolling = QueuedContracts();
								foreach (Feed f in feeds)
									if (f.Current != null && !f.QuoteOnly && !held.ContainsKey(f.Master.Name) && !rolling.Contains(f.Master.Name))
										w.WriteLine("C|" + f.Master.Name + "|" + f.Current.FullName);
							}
							w.Flush();
							foreach (string line in QuoteContracts()) w.WriteLine(line);   // a roll while the server was away
							DateTime releaseAt = DateTime.UtcNow.AddSeconds(10);   // a server that sends no R lines
							// The settlements known, again (one written into a connection that was closing is lost): held,
							// unless heard live within SettleLiveMs (today's; the server would take it for the day before's).
							HashSet<string> settling = QueuedSettlements();
							long nowMs = NowMs();
							foreach (KeyValuePair<string, double> kv in settlement)
							{
								if (settling.Contains(kv.Key)) continue;   // its own still queued, in order
								KeyValuePair<long, bool> seen;
								bool live = settleSeen.TryGetValue(kv.Key, out seen) && !seen.Value && nowMs - seen.Key <= SettleLiveMs;
								w.WriteLine(string.Format(Inv, live ? "S|{0}|{1}" : "S|{0}|{1}|held", kv.Key, kv.Value));
							}
							SendChanged();   // changes from while it was away first: a connect's positions come after them
							// Fills made while the server was away come again (it keeps each once), then the positions as they
							// are now; not again while those of a connection before are still queued (a server that keeps
							// going down before the queue goes: each try would queue them all once more).
							if (!resendQueued)
							{
								lock (watchedAccounts)
									foreach (Account a in watchedAccounts)
									{
										SendFills(a);
										SendPositions(a);
									}
								resendQueued = true;
							}
							Print("TatankaChartFeed: connected to " + Host + ":" + Port);
							NetworkStream stream = client.GetStream();
							int gen = ++connection;
							try
							{
								new Thread(() => ReadLoop(stream, gen)) { IsBackground = true, Name = "TatankaChartFeed reader" }.Start();
								// What was queued while the server was away waits for its V line (it comes first, right after
								// HELLO), so its trades keep their 7th field (Send): a catch-up NinjaTrader raised meanwhile is
								// kept once. A server before 23 sends none: after VersionWaitMs they go as before, or as soon as
								// the queue is half full (nothing is dropped for the wait). Heartbeats go meanwhile; quotes and
								// position changes once the queue has gone (a watchlist future's C line before its Q lines).
								System.Diagnostics.Stopwatch waited = System.Diagnostics.Stopwatch.StartNew();
								bool drained = false;
								DateTime nextBeat = DateTime.MinValue, nextQuotes = DateTime.MinValue;
								// until the server closes it: its reader sees that first (an end of stream), and nothing more is
								// written into a connection gone (those lines would be lost; the held one goes on the next)
								while (!ct.IsCancellationRequested && !turnedAway && readEnded != gen)
								{
									string line;
									if (serverVersion == 0 && waited.ElapsedMilliseconds < VersionWaitMs && queue.Count < MaxQueue / 2)
										ct.WaitHandle.WaitOne(10);
									else
									{
										// (what this connect queued goes now: if the connection fails meanwhile, the next one
										// queues the fills and positions again; the server keeps each fill once)
										resendQueued = false;
										// the 7th field read for each line: a big queue that went before the V line came (half
										// full) still has the lines sent after it marked. A marked trade (26) taken while no V
										// line has come waits for it (Holds), the queue behind it: it goes with its 7th field
										if (heldLine != null && !Holds(waited))
										{
											Send(w, heldLine, gen, serverVersion >= MarksFrom);
											w.Flush();   // (a failed write keeps it for the next connection)
											heldLine = null;
										}
										if (heldLine != null)
											ct.WaitHandle.WaitOne(10);
										else if (queue.TryTake(out line, 250, ct))
										{
											do
											{
												if (line.Length > 0 && line[0] == '\u0003' && Holds(waited))
												{
													heldLine = line;
													break;
												}
												Send(w, line, gen, serverVersion >= MarksFrom);
											}
											while (queue.TryTake(out line));
										}
										if (heldLine == null) drained = true;
									}
									DateTime now = DateTime.UtcNow;
									if (!heardR && !held.IsEmpty && now >= releaseAt)
									{
										lock (feeds)
											foreach (Feed f in feeds) Release(f);
										releaseAt = DateTime.MaxValue;
									}
									if (drained && now >= nextQuotes)
									{
										SendQuotes(w);
										nextQuotes = now.AddSeconds(1);
										SendChanged();
									}
									if (now >= nextBeat)
									{
										w.WriteLine("H|" + NowMs().ToString(Inv));
										nextBeat = now.AddSeconds(5);
										long d = Interlocked.Exchange(ref dropped, 0);
										if (d > 0) Print("TatankaChartFeed: dropped " + d + " lines while the server was unreachable");
									}
									w.Flush();
								}
							}
							finally
							{
								connection++;   // what is still asked on this connection is dropped; the server asks again
								firstLive.Clear();
							}
						}
					}
				}
				catch (OperationCanceledException) { break; }
				catch (Exception ex)
				{
					Print("TatankaChartFeed: " + ex.Message + " (retrying in 5 s)");
				}
				ct.WaitHandle.WaitOne(turnedAway ? 30000 : 5000);
			}
		}
	}
}
