"""Made-up Jigsaw daytradr logs for the tests: single lines as Jigsaw writes them, random days and weeks with a known truth."""
import random

from chartsrv import journal
from chartsrv.jigsaw_log import Reader

TICKS = {"MES": .25, "ES": .25, "MNQ": .25, "NQ": .25, "EP": .25}
COST, POINT = {"MES": .60, "ES": 2.24}, {"MES": 5.0, "ES": 50.0}   # a side, one contract
D = "2026-12-22"
A = "A1@Clearing"
WEEK = [f"2026-12-{d:02d}" for d in (14, 15, 16, 17, 18, 21, 22)]


def O(t, oid, side, qty, filled, price, status="", sym="MESH27", acct=A, day=D, typ="Limit", stop=""):   # noqa: E743
    """An order line: qty ordered, `filled` contracts so far."""
    status = status or ("Working" if not filled else "Filled" if filled == qty else "Partially Filled")
    return ";".join([f"{day} {t}", "Order Status", str(oid), acct, sym, "", "", "", "", side, status, str(qty), str(filled), typ, "", str(stop), str(price), "DAY"])


def P(t, side, qty, average="", sym="MESH27", acct=A, day=D):
    """A position line."""
    return ";".join([f"{day} {t}", "Position Status", "", acct, sym, side, "", "", str(qty), "", "", "", "", str(average)])


def hms(s: int) -> str:
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"


def held(s: int, pos: int, average, day=D, was: int = 0) -> str:
    """A position line; a flat one names the side it was and that one's average entry (was), as Jigsaw does."""
    side = pos or was
    return P(hms(s), "Long" if side > 0 else "Short" if side else "", abs(pos), average if side else "", day=day)


def read(lines, day=D, reader=None, **kw) -> Reader:
    r = reader or Reader(ticks=TICKS, **kw)
    for n, x in enumerate(lines, 1):
        r.line(x, day, n)
    return r


def rows(r, clock=1 << 60, now=0):
    return r.fills, r.points + r.pending(clock, now)


def trades(fills, points=()) -> list[dict]:
    """The journal's trades of a Reader's rows, at the tests' costs."""
    return journal.trades([{**f, "point_value": POINT[f["symbol"]], "commission": COST[f["symbol"]] * f["qty"]} for f in fills],
                          [{**p, "point_value": POINT[p["symbol"]]} for p in points])


def day_of(r: random.Random) -> tuple[list[str], list[tuple]]:
    """A random day: partial fills, lines sent again, position lines before or after their order line, whole seconds.
    Returns its lines and the truth, [(signed quantity, price)]."""
    s, pos, average, lines, truth = 8 * 3600, 0, 0.0, [], []
    for i in range(r.randrange(4, 40)):
        s += r.choice((0, 1, 2, 7, 30, 300))
        q, side = r.randrange(1, 4), r.choice((1, -1))
        if pos and r.random() < .5:
            side, q = (-1 if pos > 0 else 1), abs(pos)
        price, filled = 6900 + r.randrange(-40, 40) * .25, 0
        word = "Buy" if side > 0 else "Sell"
        lines.append(O(hms(s), f"o{i}", word, q, 0, price))
        while filled < q:
            part = r.randrange(1, q - filled + 1)
            filled += part
            truth.append((side * part, price))
            old, pos = pos, pos + side * part
            average = price if old == 0 or old * pos < 0 else (average * abs(old) + price * part) / abs(pos) if old * side > 0 else average
            two = [O(hms(s), f"o{i}", word, q, filled, price), held(s, pos, round(average, 6), was=old)]
            lines += two if r.random() < .5 else two[::-1]
            s += r.random() < .3
        if r.random() < .2:
            lines += [x for x in r.sample(lines, min(3, len(lines))) if "Order" in x]
    return lines, truth


def beaten(r: random.Random, lines: list[str]) -> list[str]:
    """The same day from a program that writes its position again every 1 to 3 s while one is held."""
    out, last = [], None
    sec = lambda x: sum(int(v) * m for v, m in zip(x.split(";")[0].split()[1].split(":"), (3600, 60, 1)))
    for x, after in zip(lines, lines[1:] + [None]):
        out.append(x)
        last = x if "Position" in x else last
        if after and last and last.split(";")[5]:
            for t in range(sec(x) + r.randrange(1, 4), min(sec(after), sec(x) + 90), r.randrange(1, 4)):
                out.append(last.replace(hms(sec(last)), hms(t), 1))
    return out


def week_of(r: random.Random) -> dict[str, list[str]]:
    """{day: lines} of a week with fills missing (Jigsaw closed), orders and positions over midnight, position lines before
    their order line or left out."""
    pos, out, over, n = 0, {}, None, 0
    for day in WEEK:
        lines, s = [], 60
        if over:   # an order part filled the day before, the rest today
            oid, side, q, filled, price = over
            pos, over = pos + side * (q - filled), None
            lines += [O(hms(s), oid, "Buy" if side > 0 else "Sell", q, q, price, day=day), held(s, pos, price, day, pos - side * (q - filled))]
        for i in range(r.randrange(2, 12)):
            s, n = s + r.randrange(20, 4000), n + 1
            side, q, price = r.choice((1, -1)), r.randrange(1, 4), 6900 + r.randrange(-40, 40) * .25
            if pos and r.random() < .5:
                side, q = (-1 if pos > 0 else 1), abs(pos)
            if r.random() < .08:   # not in the log
                pos += side * q
                continue
            filled = 1 if i > 8 and q > 1 else q
            pos += side * filled
            lines += [O(hms(s), f"o{n}", "Buy" if side > 0 else "Sell", q, filled, price, day=day), held(s, pos, price, day, pos - side * filled)]
            if filled < q:
                over = (f"o{n}", side, q, filled, price)
                break
        for i in range(len(lines) - 1):
            if "Order" in lines[i] and "Position" in lines[i + 1] and r.random() < .3:
                lines[i], lines[i + 1] = lines[i + 1], lines[i]
        out[day] = [x for x in lines if "Order" in x or r.random() > .05]
    return out


def midway(r: random.Random, first: int = 0) -> tuple[list[str], list[tuple]]:
    """A log as Jigsaw writes it (each position line some 33 ms before its fill's, every fill twice, the part fills of an order
    within some ms) that begins `first` orders into the trading. Its lines, and what was true: (side, contracts closed, gross)
    of each trade closed in it, the first with what was held before at its average entry."""
    at, pos, average, lines, ins, outs, out = 8 * 3_600_000, 0, 0.0, [], 0.0, 0.0, []
    stamp = lambda ms: f"{hms(ms // 1000)}.{ms % 1000:03d}"
    traded = 0
    for i in range(first + r.randrange(3, 30)):
        at += r.choice((1500, 3000, 8000, 60_000, 600_000))
        side, q = r.choice((1, -1)), r.randrange(1, 6)
        if pos and r.random() < .6:
            side, q = (-1 if pos > 0 else 1), r.randrange(1, abs(pos) + 1) if r.random() < .4 else abs(pos)
        q, filled, first_lines, fills = min(q, abs(pos)) if pos * side < 0 else q, 0, [], []
        if i == first:
            ins, outs, traded = abs(pos) * average, 0.0, 0
        while filled < q:
            part, price, old = r.randrange(1, q - filled + 1), 6900 + r.randrange(-40, 40) * .25, pos
            filled, pos = filled + part, pos + side * part
            if old * side >= 0:
                average, ins = (average * abs(old) + price * part) / abs(pos) if old else price, (ins if old else 0.0) + part * price
                outs, traded = (outs, traded) if old else (0.0, 0)
            else:
                outs, traded = outs + part * price, traded + part
            n = len(fills)
            first_lines.append(P(stamp(at + n), "Long" if (pos or old) > 0 else "Short", abs(pos), round(average, 6)))
            fills.append([O(stamp(at + 33 + n), f"o{i}", "Buy" if side > 0 else "Sell", q, filled, price)] * 2)
            if not pos and i >= first:
                out.append((-side, traded, round(-side * 5 * (outs - ins), 2)))
        if i >= first:   # P P O O as often as P O P O
            both = r.random() < .5
            lines += [*first_lines, *(x for two in fills for x in two)] if both else [x for a, two in zip(first_lines, fills) for x in (a, *two)]
    return lines, out


def column_log(r: random.Random, kind: str, orders: int = 400) -> list[tuple[str, float]]:
    """[(line, the part's true price)] of orders filled in parts, the price column holding the "last" price, the "average"
    so far, or the "average2" (written with two decimals)."""
    out, t = [], 3600
    for i in range(orders):
        q, side, base, filled, total = r.randrange(2, 7), r.choice(("Buy", "Sell")), 6900 + r.randrange(-80, 80) * .25, 0, 0.0
        while filled < q:
            part = r.randrange(1, q - filled + 1)
            price = base + (r.choice((0, 0, 0, .25, .25, .5)) if filled else 0)
            filled, total, t = filled + part, total + part * price, t + 3
            shown = price if kind == "last" else round(total / filled, 2 if kind == "average2" else 6)
            out.append((O(hms(t), f"o{i}", side, q, filled, shown), price))
    return out


def market(t, oid, side, qty, price, era, typ="Market", **kw) -> list[str]:
    """A market or a stop order (typ; price: its stop, slip: how much worse it was filled) as Jigsaw's log had it in its three
    eras: "none", no price at all; "limit", the limit it goes to the exchange with; "real", what it was filled at."""
    slip, sign = kw.pop("slip", 0), 1 if side == "Buy" else -1
    limit, stop = price + sign * (15 if "NQ" in kw.get("sym", "") else 5), price if typ == "Stop" else 0
    placed, filled = {"none": (0, 0), "limit": (limit, limit), "real": (limit, price + sign * slip)}[era]
    return [O(t, oid, side, qty, 0, 0, "Submitted", typ=typ, stop=stop, **kw), O(t, oid, side, qty, 0, placed, "Placed", typ=typ, stop=stop, **kw),
            O(t, oid, side, qty, qty, filled, typ="Limit" if typ == "Stop" and era != "none" else typ, stop=stop, **kw)]
