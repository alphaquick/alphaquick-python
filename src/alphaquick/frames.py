"""Files as pandas DataFrames. Needs ``pip install "alphaquick[pandas]"``.

Every frame of records has a ``time`` column of UTC timestamps (nanosecond
resolution); :func:`book_frame` is a book at one moment and has none.
Prices, sizes and positions are floats by default; pass ``exact=True`` to keep
the scaled integers (x10**8) for exact sums.

A nanosecond timestamp holds the years 1677 to 2262. The few files whose
records carry a time outside them (``BITHUMB`` depth updates from 29 June to
25 November 2026, a known issue of those files) give an unrelated date in the
``time`` column, without an error: the readers' ``datetime`` is right for them.
"""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, Any, Iterable, Optional

from . import l2, orderlog
from ._container import FormatError, Source
from ._time import SCALE, TICKS_AT_UNIX_EPOCH

if TYPE_CHECKING:  # pragma: no cover
    import pandas as pd


def _pandas():
    try:
        import pandas
    except ImportError:  # pragma: no cover - depends on the environment
        raise ImportError('alphaquick.frames needs pandas: pip install "alphaquick[pandas]"') from None
    return pandas


def _frame(rows: list, columns: list[str], scaled: Iterable[str], exact: bool, time_ticks: bool = True) -> "pd.DataFrame":
    pd = _pandas()
    frame = pd.DataFrame(rows, columns=columns)
    if time_ticks:
        frame["time"] = pd.to_datetime((frame["time"].astype("int64") - TICKS_AT_UNIX_EPOCH) * 100, unit="ns", utc=True)
    if not exact:
        for column in scaled:
            frame[column] = frame[column] / SCALE
    return frame


_SIDES = {l2.SIDE_BUY: "buy", l2.SIDE_SELL: "sell", l2.SIDE_UNKNOWN: ""}


class _Directory:
    """What the frames of records need from a replay when no book is kept: the accounts, the block, META."""

    def __init__(self) -> None:
        self.accounts: dict[int, str] = {}
        self.block: Optional[orderlog.Block] = None
        self.meta: Optional[orderlog.Meta] = None

    def address(self, user_id: int) -> str:
        return self.accounts.get(user_id, "?")


def _walk(source: Source, *, trade_kinds: bool):
    """Yield ``(record, state)`` for every record of an order-log file.

    ``state`` has ``accounts``, ``address()``, ``block`` and ``meta``. The order
    book is rebuilt only when ``trade_kinds`` is set and the file is a HIP-4
    outcome market, whose trades' kinds come from the book: then ``state`` is
    the :class:`orderlog.Replay`, with ``last_trade_kind``. Elsewhere reading
    without a book gives the same rows in about half the time.
    """
    reader = orderlog.read_orderlog(source)
    first = next(reader, None)
    if first is None:
        return
    if trade_kinds and type(first) is orderlog.Meta and first.is_outcome:
        replay = orderlog.Replay(source)
        replay._reader, replay._pending = reader, first  # go on with the reader already open
        for record in replay:
            yield record, replay
        return
    state = _Directory()
    for record in itertools.chain((first,), reader):
        kind = type(record)
        if kind is orderlog.User:
            state.accounts[record.user_id] = record.address  # type: ignore[union-attr]
        elif kind is orderlog.Block:
            state.block = record  # type: ignore[assignment]
        elif kind is orderlog.Meta:
            state.meta = record  # type: ignore[assignment]
        yield record, state


def l2_trades(source: Source, *, exact: bool = False) -> "pd.DataFrame":
    """Every trade of an L2 file: ``time, price, volume, side, trade_id``.

    ``side`` is the aggressor (``buy`` or ``sell``). ``trade_id`` is the
    trade's number in the file, not the venue's id (see :class:`alphaquick.l2.Trade`).
    """
    rows = [(t.time, t.price, t.volume, _SIDES.get(t.side, ""), t.trade_id)
            for t in l2.read_l2(source) if type(t) is l2.Trade]
    return _frame(rows, ["time", "price", "volume", "side", "trade_id"], ("price", "volume"), exact)


def l2_quotes(source: Source, *, exact: bool = False, uncross: bool = False, continuity: Any = "auto",
              one_sided: bool = False) -> "pd.DataFrame":
    """Best bid and ask after each update that ends a transaction (the book is consistent there).

    Columns ``time, bid, bid_size, ask, ask_size``; a row is written only while
    both sides have a level and the book is known. ``continuity`` (by default
    the continuity file next to ``source``, when there is one) gives the feed's
    gaps: from a gap until the next fresh book there are no rows, and the gap
    itself is a row with the four values missing, so that the last quote
    before it is not taken as current through the gap (for example by
    ``pandas.merge_asof``). That row's time is the gap's, or the last quote's
    when the gap's is earlier. With ``exact=True`` the four columns are pandas'
    nullable ``Int64``.

    By default an update that leaves a side without levels writes no row, so
    the last two-sided row looks current until that side has a level again.
    With ``one_sided=True`` such an update writes a row too: the empty side's
    price and size are missing and the other side's are there (all four
    missing when the book is empty). The frame then has a column ``known``,
    True for a row of the book and False for the row of a gap. Carried
    forward (``merge_asof``, ``ffill``), these rows give the book's best
    prices at any moment, a side that has emptied included.
    """
    book = l2.L2Book(uncross=uncross)
    rows = []
    quoted = False  # the last row is a quote (not a gap)
    last = None
    for event in l2.read_l2(source, continuity=continuity):
        kind = type(event)
        if kind is l2.DepthUpdate:
            book.apply(event)
            if book.consistent and book.known:
                bid, ask = book.bids.best(), book.asks.best()
                if bid is not None and ask is not None:
                    rows.append((event.time, bid, book.bids.size[bid], ask, book.asks.size[ask], True))
                    quoted, last = True, event.time
                elif one_sided:
                    rows.append((event.time, bid, None if bid is None else book.bids.size[bid],
                                 ask, None if ask is None else book.asks.size[ask], True))
                    quoted, last = True, event.time
        elif kind is l2.Gap:
            book.apply_gap(event)
            if quoted:
                rows.append((max(event.time, last), None, None, None, None, False))
                quoted = False
    pd = _pandas()
    ticks = pd.Series([row[0] for row in rows], dtype="int64")
    frame = pd.DataFrame({"time": pd.to_datetime((ticks - TICKS_AT_UNIX_EPOCH) * 100, unit="ns", utc=True)})
    for i, column in enumerate(("bid", "bid_size", "ask", "ask_size"), 1):
        values = [row[i] for row in rows]
        # straight from the integers: a float on the way would round large sizes
        frame[column] = pd.array(values, dtype="Int64") if exact else pd.Series(values, dtype="float64") / SCALE
    if one_sided:
        frame["known"] = pd.Series([row[5] for row in rows], dtype="bool")
    return frame


def orderlog_trades(source: Source, *, exact: bool = False) -> "pd.DataFrame":
    """Every trade of an order-log file, with both accounts.

    Columns: ``time, block, price, size, taker_side`` (``buy``/``sell``),
    ``maker, taker`` (addresses), ``maker_oid, taker_oid`` (None when not set),
    ``maker_position, taker_position`` (before the trade), ``flags``,
    ``system_print`` and, for a HIP-4 outcome file with both books, ``kind``
    (``mint``, ``merge``, ``first_book``, ``second_book``, ``system`` for a
    system print, or ``unknown``). In
    such a file each position is in the token of the order's own book, while
    ``taker_side`` and ``price`` are in the first side's terms (see
    ``orderlog.as_placed``).

    ``system_print`` marks a trade the exchange booked without a match in the
    book (settlements, lending-pool liquidations, vault nettings,
    auto-deleveraging, positions taken over by the liquidator, HIP-4 outcome
    actions; see ``orderlog.Trade.is_system_print``). Exchange candles do not
    count them: leave them out of volume and price statistics when comparing
    with candles, e.g. ``trades[~trades.system_print]``.
    """
    rows = []
    replay = None
    for record, replay in _walk(source, trade_kinds=True):
        if type(record) is orderlog.Trade:
            rows.append((
                record.time, replay.block.number if replay.block else None, record.price, record.size,
                "buy" if record.taker_side == orderlog.BID else "sell",
                replay.address(record.maker_user_id), replay.address(record.taker_user_id),
                record.maker_oid if record.flags & orderlog.TRADE_MAKER_OID else None,
                record.taker_oid if record.flags & orderlog.TRADE_TAKER_OID else None,
                record.maker_position, record.taker_position, record.flags,
                record.is_system_print,
                replay.last_trade_kind.name.lower() if replay.meta and replay.meta.is_outcome else None,
            ))
    columns = ["time", "block", "price", "size", "taker_side", "maker", "taker", "maker_oid", "taker_oid",
               "maker_position", "taker_position", "flags", "system_print", "kind"]
    frame = _frame(rows, columns, ("price", "size", "maker_position", "taker_position"), exact)
    # Order ids can be missing: nullable integers keep them exact.
    try:
        frame["maker_oid"] = frame["maker_oid"].astype("Int64")
        frame["taker_oid"] = frame["taker_oid"].astype("Int64")
    except (TypeError, ValueError, OverflowError):
        raise FormatError("a trade holds an order id above 2**63, which no order has: the file is damaged") from None
    frame["system_print"] = frame["system_print"].astype(bool)
    if replay is None or replay.meta is None or not replay.meta.is_outcome:
        frame = frame.drop(columns=["kind"])
    return frame


def orderlog_orders(source: Source, *, exact: bool = False, include_rejects: bool = True) -> "pd.DataFrame":
    """Every order event of an order-log file.

    Columns: ``time, block, status`` (Hyperliquid's name; for the statuses
    250 to 252, which the converter writes, this library's label, see
    ``orderlog.Status``), ``side`` (``bid``/``ask``), ``tif, order_type,
    flags, oid, price, size`` (unfilled at the event), ``account`` (the
    address). Rejected orders (``orderlog.REJECT_STATUSES``)
    make up a large share of a busy file; ``include_rejects=False`` leaves
    them out.
    """
    rows = []
    rejects = orderlog.REJECT_STATUSES
    tif_names = {t.value: t.name for t in orderlog.Tif}
    type_names = {t.value: t.name for t in orderlog.OrderType}
    for record, replay in _walk(source, trade_kinds=False):
        if type(record) is orderlog.Order:
            if not include_rejects and record.status in rejects:
                continue
            rows.append((
                record.time, replay.block.number if replay.block else None, orderlog.status_name(record.status),
                "bid" if record.side == orderlog.BID else "ask", tif_names.get(record.tif, str(record.tif)),
                type_names.get(record.order_type, str(record.order_type)), record.flags, record.oid,
                record.price, record.size, replay.address(record.user_id),
            ))
    columns = ["time", "block", "status", "side", "tif", "order_type", "flags", "oid", "price", "size", "account"]
    return _frame(rows, columns, ("price", "size"), exact)


def positions_frame(replay: orderlog.Replay, mark: Optional[int] = None, *, exact: bool = False,
                    open_only: bool = True) -> "pd.DataFrame":
    """Every account's position as a replay stands (perpetual files), largest first.

    Columns: ``account, user_id, size`` (signed: positive long), ``entry_price,
    unrealized`` (at ``mark``, a price x10**8, by default the book's mid
    price; the files hold no mark price; missing when the entry is not
    known), ``realized`` (since 00:00), ``start_size`` (at
    00:00), ``fills`` (since 00:00), ``margin`` (``cross``, ``isolated`` or
    ``""`` when none is stored) and ``leverage`` (0 when none is stored). PnL
    is before fees and funding. Sizes, prices and PnL are floats unless
    ``exact=True`` (then integers x10**8). ``open_only=False`` keeps accounts
    that are flat now. Run the replay to the moment first::

        replay = orderlog.Replay(path).run(until=aq.datetime_to_ticks(moment))
        frames.positions_frame(replay)
    """
    if mark is None:
        mark = replay.book.mid()
    margins = {orderlog.MARGIN_CROSS: "cross", orderlog.MARGIN_ISOLATED: "isolated"}
    rows = []
    for position in sorted(replay.positions.values(), key=lambda p: (-abs(p.size), p.user_id)):
        if open_only and not position.size:
            continue
        unrealized = None if mark is None else position.unrealized(mark)
        rows.append((replay.address(position.user_id), position.user_id, position.size, position.entry_price,
                     unrealized, position.realized, position.start_size, position.fills,
                     margins.get(position.margin, ""), position.leverage))
    pd = _pandas()
    columns = ["account", "user_id", "size", "entry_price", "unrealized", "realized", "start_size", "fills",
               "margin", "leverage"]
    frame = pd.DataFrame(rows, columns=columns)
    for column in ("size", "entry_price", "unrealized", "realized", "start_size"):
        values = frame[column].tolist()
        frame[column] = pd.array(values, dtype="Int64") if exact else pd.Series(
            [None if v is None else v / SCALE for v in values], dtype="float64")
    return frame


def book_frame(book: orderlog.OrderBook, accounts: Optional[dict[int, str]] = None, *, exact: bool = False) -> "pd.DataFrame":
    """Every resting order of an order-level book: ``side, price, queue, size, account, oid``.

    ``account`` is the address when ``accounts`` is given (``replay.accounts``),
    otherwise the account's number in the file (``user_id``).
    ``queue`` is the place in its price's queue, 0 at the front. In a HIP-4
    outcome book (``book.outcome``) both side books share each price's queue,
    the orders placed as sells ahead of those placed as buys (see
    :meth:`~alphaquick.orderlog.OrderBook.queue`); a ``second_side`` column
    says which book an order rests on.
    """
    rows = []
    for side in (orderlog.BID, orderlog.ASK):
        for price, _total, _count in book.depth(side, None):
            for place, order in enumerate(book.queue(side, price)):
                account = accounts.get(order.user_id, "?") if accounts else order.user_id
                second = bool(order.flags & orderlog.ORDER_SECOND_SIDE)
                rows.append(("bid" if side == orderlog.BID else "ask", price, place, order.size, account, order.oid, second))
    frame = _frame(rows, ["side", "price", "queue", "size", "account", "oid", "second_side"], ("price", "size"), exact,
                   time_ticks=False)
    return frame if book.outcome else frame.drop(columns=["second_side"])
