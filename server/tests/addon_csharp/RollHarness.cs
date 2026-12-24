// Drives the add-on's roll by volume for tests/test_addon_roll.py (add-on 24): its real Count, Target and Switch, the
// times given (CT), with ES on 12-26 and 03-27 next. Prints per scenario "<scenario> <contract on> <lines queued, ^-joined>".
//   mono roll.exe
//     reset      Dec 3 2026's case: 12-26 traded 1,500,000 that day, 03-27 200,000; 12-26's count started again at the
//                next open, heard at 16:59:30 on a PC clock behind the exchange's (and decided then)
//     crossed    03-27 out-traded 12-26 that day, a server of 24: asked once (U), then its K line
//     oldserver  the same with a server of 23 (its V line): it rolls on these counts
//     noserver   the same with no server heard from yet: not by volume
//     crossed is with a server of 24 heard on an earlier connection, this one's V line not yet come (a reconnect)
//     stale      03-27's count from the day before, out-trading 12-26's of the day: stays
//     traded     crossed, but 12-26 printed a trade a moment ago (CME open, the PC's clock behind): stays
//     early      crossed, decided at 16:02 and 16:58: too near the break's ends
//     weekend    crossed on Friday, decided Saturday noon (asks about Friday); none Sunday 16:57
//     most       12-26 counted 1,000 at 10:00, then 500 at 11:00 (the most stays); 03-27 900: stays
//     breaknoise 03-27's count heard in Thursday's break (2,000,000) and 500,000 on Friday, 12-26 900,000: stays
//     back       on 03-27, the server's K line back to 12-26
using System;
using System.Collections;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Globalization;
using System.Reflection;
using System.Threading;
using NinjaTrader.Cbi;
using NinjaTrader.Data;
using NinjaTrader.NinjaScript.AddOns;

public static class RollHarness
{
	static TatankaChartFeed addon;
	static object feed;
	static MasterInstrument es;
	static readonly BindingFlags Any = BindingFlags.NonPublic | BindingFlags.Instance;

	static object Call(string name, params object[] args)
	{
		return typeof(TatankaChartFeed).GetMethod(name, Any).Invoke(addon, args);
	}

	static Instrument Contract(int year, int month)
	{
		Instrument i = new Instrument { FullName = "ES " + month.ToString("00") + "-" + (year % 100).ToString("00"), MasterInstrument = es,
			Expiry = new DateTime(year, month, 1) };
		Instrument.Known[i.FullName] = i;
		return i;
	}

	static DateTime At(int day, int hour, int minute, int second = 0)
	{
		return new DateTime(2026, 12, day, hour, minute, second);   // Dec 3 2026 a Thursday
	}

	static void Fresh(int server)
	{
		addon = new TatankaChartFeed();
		typeof(TatankaChartFeed).GetField("queue", Any).SetValue(addon, new BlockingCollection<string>(new ConcurrentQueue<string>(), 1000));
		typeof(TatankaChartFeed).GetField("knownVersion", Any).SetValue(addon, server);   // (this connection's: none yet)
		Type t = typeof(TatankaChartFeed).GetNestedType("Feed", BindingFlags.NonPublic);
		feed = Activator.CreateInstance(t, true);
		t.GetField("Master").SetValue(feed, es);
		t.GetField("Current").SetValue(feed, Instrument.GetInstrument("ES 12-26"));
		IList feeds = (IList)typeof(TatankaChartFeed).GetField("feeds", Any).GetValue(addon);
		lock (feeds) feeds.Add(feed);
	}

	static void Count(string contract, long volume, DateTime ct)
	{
		Call("Count", Instrument.GetInstrument(contract), volume, ct);
	}

	static void Decide(DateTime ct)   // the minute's check (CheckRolls) at `ct`
	{
		IList feeds = (IList)typeof(TatankaChartFeed).GetField("feeds", Any).GetValue(addon);
		lock (feeds)
		{
			Instrument want = (Instrument)Call("Target", feed, ct);
			Instrument cur = (Instrument)feed.GetType().GetField("Current").GetValue(feed);
			if (want != null && want.FullName != cur.FullName) Call("Forward", feed, want);
		}
	}

	static void Report(string name)
	{
		BlockingCollection<string> q = (BlockingCollection<string>)typeof(TatankaChartFeed).GetField("queue", Any).GetValue(addon);
		List<string> lines = new List<string>();
		string line;
		while (q.TryTake(out line)) lines.Add(line);
		Instrument cur = (Instrument)feed.GetType().GetField("Current").GetValue(feed);
		Console.WriteLine(name + " " + cur.FullName.Replace(' ', '_') + " " + (lines.Count == 0 ? "-" : string.Join("^", lines.ToArray())));
	}

	public static int Main(string[] args)
	{
		es = new MasterInstrument { Name = "ES" };
		DateTime now = DateTime.UtcNow;   // NinjaTrader's roll dates far from now: the late rule never applies
		es.RolloverCollection.Add(new Rollover { ContractMonth = new DateTime(2026, 12, 1), Date = now.AddDays(-60) });
		es.RolloverCollection.Add(new Rollover { ContractMonth = new DateTime(2027, 3, 1), Date = now.AddDays(60) });
		es.RolloverCollection.Add(new Rollover { ContractMonth = new DateTime(2027, 6, 1), Date = now.AddDays(150) });
		Contract(2026, 12);
		Contract(2027, 3);
		Contract(2027, 6);

		Fresh(24);
		Count("ES 12-26", 1500000, At(3, 15, 59));
		Count("ES 03-27", 200000, At(3, 15, 58));
		Count("ES 12-26", 300, At(3, 16, 59, 30));   // its count started again at the open, heard before 17:00 on the PC
		Decide(At(3, 16, 59, 30));
		Decide(At(3, 16, 30));
		Report("reset");

		Fresh(24);
		Count("ES 12-26", 800000, At(3, 15, 59));
		Count("ES 03-27", 1200000, At(3, 15, 59));
		Decide(At(3, 16, 30));
		Decide(At(3, 16, 31));   // asked once a break
		Report("crossed");
		Call("Switch", "ES", "ES 03-27");
		Report("crossed-K");

		Fresh(23);
		Count("ES 12-26", 800000, At(3, 15, 59));
		Count("ES 03-27", 1200000, At(3, 15, 59));
		Decide(At(3, 16, 30));
		Report("oldserver");

		Fresh(0);   // no server heard from since NinjaTrader started
		Count("ES 12-26", 800000, At(3, 15, 59));
		Count("ES 03-27", 1200000, At(3, 15, 59));
		Decide(At(3, 16, 30));
		Report("noserver");

		Fresh(24);
		Count("ES 03-27", 1200000, At(2, 15, 59));
		Count("ES 12-26", 800000, At(3, 15, 59));
		Decide(At(3, 16, 30));
		Report("stale");

		Fresh(24);
		Count("ES 12-26", 800000, At(3, 15, 59));
		Count("ES 03-27", 1200000, At(3, 15, 59));
		((ConcurrentDictionary<string, long>)typeof(TatankaChartFeed).GetField("liveTradeAt", Any).GetValue(addon))["ES"] =
			DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() - 30000;
		Decide(At(3, 16, 30));
		Report("traded");

		Fresh(24);
		Count("ES 12-26", 800000, At(3, 15, 59));
		Count("ES 03-27", 1200000, At(3, 15, 59));
		Decide(At(3, 16, 2));
		Decide(At(3, 16, 58));
		Report("early");

		Fresh(24);
		Count("ES 12-26", 800000, At(4, 15, 59));
		Count("ES 03-27", 1200000, At(4, 15, 59));
		Decide(At(6, 16, 57));   // Sunday, 3 minutes before the open
		Report("weekend-sunday");
		Decide(At(5, 12, 0));    // Saturday noon
		Report("weekend");

		Fresh(24);
		Count("ES 12-26", 1000, At(3, 10, 0));
		Count("ES 12-26", 500, At(3, 11, 0));
		Count("ES 03-27", 900, At(3, 15, 0));
		Decide(At(3, 16, 30));
		Report("most");

		Fresh(24);   // a count heard in Thursday's break (a data reconnect's 2,000,000, the day before's) never counts for Friday
		Count("ES 03-27", 2000000, At(3, 16, 45));
		Count("ES 12-26", 900000, At(4, 15, 59));
		Count("ES 03-27", 500000, At(4, 15, 59));
		Decide(At(4, 16, 30));
		Report("breaknoise");

		Fresh(24);
		feed.GetType().GetField("Current").SetValue(feed, Instrument.GetInstrument("ES 03-27"));
		Call("Switch", "ES", "ES 12-26");
		Call("Switch", "ES", "ES 12-26");   // again: already on it
		Call("Switch", "NQ", "ES 03-27");   // another root's: nothing
		Report("back");
		return 0;
	}
}
