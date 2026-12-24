// Drives the add-on's own time on a catch-up's T lines (the 7th field) for tests/test_addon_marks.py: its real
// OnMarketData and send loop, connected to the test's server (the add-on compiled with the test's port). NinjaTrader's
// catch-up is its last trade first, then 300 older ones (oldest first), all older than the first one's second: the
// add-on marks those 300 with NinjaTrader's time, and sends the mark to a server whose V line says it takes it.
//   mono marks.exe <scenario> <root>
//     queued     the catch-up raised while no server listened (the server restarting): queued, then the add-on connects
//     nowait     the same, with the add-on's wait for the V line taken out (VersionWaitMs 0: as add-on 24 sent it)
//     connected  the add-on connected first (the server's V line read), then the catch-up
//     full       90,000 lines queued while no server listened, then 120,000 more while it waits for a V line that never
//                comes (more than the queue holds: 200,000): none dropped for the wait
//     quotes     a watchlist future quoted while the server was away (its C|..|quote line queued): its Q lines after it
//     backlog    180,000 lines of another market queued (over half the queue: no wait for the V line), then the
//                catch-up: its lines go after the V line came, marked
//     hold       (add-on 26) 120,000 lines of another market queued (over half: no wait), then the catch-up and 50 of
//                its own market's trades: the queue goes at once, the catch-up's first marked trade waits for the V line
//                (2 s after HELLO), the lines after it with it, in order
//     hold-nowait  the same with VersionWaitMs 0 (no wait, no hold: as add-on 25 sent it), against the same server
//     hold-old   the same against a server that sends no V line (before 23): the held trade goes after 3 s, unmarked
//     hold-full  as hold-old, and 160,000 more lines queued while it holds: it goes once the queue is three quarters
//                full, before the 3 s, none dropped
//     hold-reconnect  as hold, against a server that closes the connection 1 s after HELLO with no V line: the held
//                trade waits for the next connection (5 s on), and nothing is written into the one closed
// The test runs each against a server that sends V|25 150 ms after HELLO, one that sends none (before 23), one that
// reads slowly, or one that sends V|26 2 s after HELLO.
using System;
using System.Collections;
using System.Collections.Concurrent;
using System.Reflection;
using System.Threading;
using NinjaTrader.Cbi;
using NinjaTrader.Data;
using NinjaTrader.NinjaScript.AddOns;

public static class MarkHarness
{
	static TatankaChartFeed addon;

	static object Call(string name, params object[] args)
	{
		return typeof(TatankaChartFeed).GetMethod(name, BindingFlags.NonPublic | BindingFlags.Instance).Invoke(addon, args);
	}

	static void Set(string name, object value)
	{
		typeof(TatankaChartFeed).GetField(name, BindingFlags.NonPublic | BindingFlags.Instance).SetValue(addon, value);
	}

	static object Get(string name)
	{
		return typeof(TatankaChartFeed).GetField(name, BindingFlags.NonPublic | BindingFlags.Instance).GetValue(addon);
	}

	static MarketData Feed(Instrument inst)
	{
		Type t = typeof(TatankaChartFeed).GetNestedType("Feed", BindingFlags.NonPublic);
		object f = Activator.CreateInstance(t, true);
		t.GetField("Master").SetValue(f, inst.MasterInstrument);
		IList feeds = (IList)Get("feeds");
		lock (feeds) { feeds.Add(f); Call("Forward", f, inst); }
		for (int k = 0; k < 200 && t.GetField("Data").GetValue(f) == null; k++) Thread.Sleep(10);   // (on its dispatcher)
		return (MarketData)t.GetField("Data").GetValue(f);
	}

	static void CatchUp(MarketData md)
	{
		DateTime now = DateTime.Now;
		md.Raise(new MarketDataEventArgs { MarketDataType = MarketDataType.Last, Price = 112.5, Ask = 112.515625, Bid = 112.5,
			Volume = 3, Time = now });
		for (int k = 0; k < 300; k++)
			md.Raise(new MarketDataEventArgs { MarketDataType = MarketDataType.Last, Price = 112.5 + (k % 3) * 0.015625,
				Ask = 112.515625, Bid = 112.5, Volume = 1 + k % 7, Time = now.AddSeconds(-30).AddMilliseconds(k * 50) });
	}

	public static int Main(string[] args)
	{
		Instrument inst = new Instrument { FullName = args[1] + " 03-27", MasterInstrument = new MasterInstrument { Name = args[1],
			TickSize = 0.015625 }, Expiry = new DateTime(2027, 3, 1) };
		Connection.Connections.Add(new Connection { Status = ConnectionStatus.Connected, PriceStatus = ConnectionStatus.Connected });
		addon = new TatankaChartFeed();
		Set("queue", new BlockingCollection<string>(new ConcurrentQueue<string>(), 200000));
		Set("cts", new CancellationTokenSource());
		if (args[0] == "nowait")
			typeof(TatankaChartFeed).GetField("VersionWaitMs", BindingFlags.NonPublic | BindingFlags.Static).SetValue(null, 0);
		if (args[0] == "full")
		{
			for (int k = 0; k < 90000; k++) Call("Enqueue", "T|" + args[1] + "|" + (1800000000000L + k) + "|112.5|1|1");
			new Thread(() => Call("SendLoop")) { IsBackground = true }.Start();
			for (int k = 0; k < 500 && (int)Get("connection") == 0; k++) Thread.Sleep(10);   // connected: waiting for V
			for (int k = 90000; k < 210000; k++) Call("Enqueue", "T|" + args[1] + "|" + (1800000000000L + k) + "|112.5|1|1");
			Thread.Sleep(6000);
			Environment.Exit(0);
		}
		if (args[0] == "quotes")
		{
			Type t = typeof(TatankaChartFeed).GetNestedType("Feed", BindingFlags.NonPublic);
			object q = Activator.CreateInstance(t, true);
			t.GetField("Master").SetValue(q, inst.MasterInstrument);
			t.GetField("QuoteOnly").SetValue(q, true);
			IList feeds = (IList)Get("feeds");
			lock (feeds) { feeds.Add(q); Call("Forward", q, inst); }   // queues its C|..|quote line
			((ConcurrentDictionary<string, double>)Get("lastPrice"))[args[1]] = 112.5;
			((ConcurrentDictionary<string, double>)Get("priorClose"))[args[1]] = 112.25;
			((ConcurrentDictionary<string, long>)Get("heardAt"))[args[1]] = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() + 60000;
			new Thread(() => Call("SendLoop")) { IsBackground = true }.Start();
			Thread.Sleep(4500);
			Environment.Exit(0);
		}
		if (args[0] == "backlog")
			for (int k = 0; k < 180000; k++) Call("Enqueue", "T|ZW|" + (1800000000000L + k) + "|112.5|1|1");
		if (args[0].StartsWith("hold"))
		{
			if (args[0] == "hold-nowait")
				typeof(TatankaChartFeed).GetField("VersionWaitMs", BindingFlags.NonPublic | BindingFlags.Static).SetValue(null, 0);
			for (int k = 0; k < 120000; k++) Call("Enqueue", "T|ZW|" + (1800000000000L + k) + "|112.5|1|1");
			CatchUp(Feed(inst));   // nobody listening yet: queued, behind the other market's
			for (int k = 0; k < 50; k++) Call("Enqueue", "T|" + args[1] + "|" + (1900000000000L + k) + "|112.5|1|-1");
			new Thread(() => Call("SendLoop")) { IsBackground = true }.Start();
			if (args[0] == "hold-reconnect")
			{
				Thread.Sleep(12000);   // (the next connection: 5 s after the first ended)
				Console.Out.Flush();
				Environment.Exit(0);
			}
			if (args[0] == "hold-full")
			{
				for (int k = 0; k < 500 && Get("heldLine") == null; k++) Thread.Sleep(10);   // holding it
				for (int k = 0; k < 160000; k++) Call("Enqueue", "T|" + args[1] + "|" + (2000000000000L + k) + "|112.5|1|1");
			}
			Thread.Sleep(4500);
			Console.Out.Flush();
			Environment.Exit(0);
		}
		MarketData md = Feed(inst);
		if (args[0] == "connected")
		{
			new Thread(() => Call("SendLoop")) { IsBackground = true }.Start();
			for (int k = 0; k < 500 && (int)Get("serverVersion") == 0; k++) Thread.Sleep(10);
			CatchUp(md);
		}
		else
		{
			CatchUp(md);   // nobody listening yet: all of it queued
			new Thread(() => Call("SendLoop")) { IsBackground = true }.Start();
		}
		Thread.Sleep(4500);   // (the queue waits 3 s at most for a V line)
		Console.Out.Flush();
		Environment.Exit(0);
		return 0;
	}
}
