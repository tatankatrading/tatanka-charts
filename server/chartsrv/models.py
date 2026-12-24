from dataclasses import dataclass


@dataclass(slots=True)
class Tick:
    symbol: str
    ts: int          # epoch ms
    price: float
    size: int
    side: int = 0    # +1 buyer aggressor (lifted the ask), -1 seller (hit the bid), 0 unknown


@dataclass(slots=True)
class Marked(Tick):
    """A trade from a T line NinjaTrader's catch-up sent (its 7th field, add-on 23+): stored, it is a catch-up row
    (store.py's catchup_rows), which fix_catchup tells from a real trade."""
    at: int = 0      # NinjaTrader's own time for it (UTC ms): its copy in a gap fill's history has this time
    since: int = 0   # its catch-up: the highest ticks rowid stored when the add-on's connection it came on began
    cut: int | None = None   # the stamp of that connection's first live trade (gapfill.GapFill.cut): the gap fill's
                             # history is stored only before it; None: not known


@dataclass(slots=True)
class Bar:
    t: int           # open time, epoch ms
    o: float
    h: float
    l: float
    c: float
    v: int = 0
    bv: int = 0      # aggressive buy volume
    sv: int = 0      # aggressive sell volume
    n: int = 0       # trade count
    seq: int = 0     # position in its series; the x value for tick, range and volume charts
    st: list | None = None   # study values at the bar's last update: [vwap, sd, rth_vwap, rth_sd, week_vwap, week_sd,
                             # month_vwap, month_sd, quarter_vwap, quarter_sd, year_vwap, year_sd]
    pre: int = 0     # contracts traded in the millisecond it opened that went to the bars before it (tick, volume,
                     # range and Renko bars: one print or one sweep can finish several), so its footprint skips them

    def add(self, price: float, size: int, side: int) -> None:
        if price > self.h:
            self.h = price
        if price < self.l:
            self.l = price
        self.c = price
        self.v += size
        if side > 0:
            self.bv += size
        elif side < 0:
            self.sv += size
        self.n += 1

    def merge(self, b: "Bar") -> None:
        self.h = max(self.h, b.h)
        self.l = min(self.l, b.l)
        self.c = b.c
        self.v += b.v
        self.bv += b.bv
        self.sv += b.sv
        self.n += b.n

    def to_dict(self) -> dict:
        d = {"t": self.t, "o": self.o, "h": self.h, "l": self.l, "c": self.c,
             "v": self.v, "d": self.bv - self.sv, "seq": self.seq}
        if self.v and not self.bv and not self.sv:   # no trade of it has a side (a backfilled minute): no delta, not one of 0
            d["nd"] = 1
        if self.st is not None:
            d["st"] = self.st
        if self.pre:
            d["pre"] = self.pre
        return d
