"""Hyperliquid order-log files (HLC): every order and trade of one instrument for one day.

A file holds, in order: a META record (what the file is), for a HIP-4 outcome
market with both books an OUTCOME record, then the BLOCK the day starts from
(timed just before 00:00 UTC) followed by the resting book at 00:00 UTC as
SNAPORDER records in queue order, in a perpetual market's file every
account's position at 00:00 as POSITION records, then each block of the day:
a BLOCK record followed by that block's ORDER events and TRADEs. A USER record
names each account right before the first record that refers to it, in the
same block. Every record carries the time of its block (META and OUTCOME that
of the block the day starts from), so the BLOCK records are the clock.

Within a block the records come in the order they must be applied: orders
that open, are rejected or trigger, then the trades, then the converter's
reduce-only resizes (status 252 with ``ORDER_RO_CAP``, holding each order's
size after the trades), then the removals (filled, canceled and so on).
Apply them in file order, as :class:`Replay` does.

Rebuild the book with :class:`Replay` (or :class:`OrderBook` directly)::

    replay = Replay("BTC_HLC_20261124.bin.lz4")
    for record in replay:          # each record is applied, then yielded
        ...
    replay.book.best_bid()
    replay.positions               # perpetual files: every account's position now

The book is the exchange's at the end of each block. While a block's records
are being applied it is a state on the way there and can be crossed: read it
when the next BLOCK record arrives, or after :meth:`Replay.run`.

Every market file also carries the day as an aggregated L2 view (record kinds
0 and 1, read with :func:`alphaquick.l2.read_l2`); its trades include the
system prints, which are not marked there.

Files are published one folder per day and market type:
``<YYYYMMDD>/PERPS/BTC_HLC_<YYYYMMDD>.bin.lz4``, ``HIP3/xyz_CL_…``,
``SPOT/HYPE_USDC_…`` and ``HIP4/<title>_id<outcome id>_…`` (see
:mod:`alphaquick.names`). A spot pair's or an outcome's own venue id (``@107``,
``HIP4:<id>``) is the coin of the file's META record.

See https://docs.alphaquick.io/data/hyperliquid-order-log#format
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Iterator, NamedTuple, Optional, Union

from ._container import _HEAD, FormatError, Source, iter_blocks
from ._levels import Levels
from ._time import SCALE, ticks_to_datetime, unix_ns_to_datetime

# --------------------------------------------------------------------------
# Record kinds and codes
# --------------------------------------------------------------------------

KIND_META = 16
KIND_BLOCK = 17
KIND_ORDER = 18
KIND_TRADE = 19
KIND_SNAPORDER = 20
KIND_USER = 21
KIND_OUTCOME = 22
KIND_POSITION = 23

#: Sides.
BID = 1
ASK = 2

#: META flags.
META_OUTCOME = 1  #: a HIP-4 outcome market with both books in one file

#: Order flags (ORDER and SNAPORDER).
ORDER_REDUCE_ONLY = 1
ORDER_TRIGGER = 2
ORDER_POSITION_TPSL = 4
#: With status 252 (and ORDER_REDUCE_ONLY): the exchange shrank a resting
#: reduce-only order so that the account's reduce-only orders on that side
#: total no more than its position. The exchange does not log this; the record
#: is written after the block's trades and holds the size after them.
ORDER_RO_CAP = 0x10
#: With status 251: an order of a system account (Hyperliquidity), whose
#: placement the node never logs, rebuilt and written in the block it was
#: placed in. A regular event, not a correction.
ORDER_REBUILT = 0x20
#: With status 250, 251 or 252: a correction against an exchange snapshot,
#: written in a BLOCK of its own (numbered with the snapshot's height).
ORDER_SNAPSHOT_FIX = 0x40
ORDER_SECOND_SIDE = 0x80  #: outcome files: the order rests on the second side's book

#: Trade flags.
TRADE_MAKER_OID = 1  #: the maker order id is set
TRADE_TAKER_OID = 2  #: the taker order id is set
TRADE_MAKER_IS_BUYER = 4
#: Bits 3-4: Hyperliquid's direction override: 0 none, 1 buy, 2 sell, 3 a system print.
TRADE_DIRECTION_SHIFT = 3
TRADE_DIRECTION_MASK = 0x18
#: The value of bits 3-4 for a system print (see :attr:`Trade.is_system_print`).
TRADE_SYSTEM_PRINT = 3
TRADE_MAKER_TWAP = 32
TRADE_TAKER_TWAP = 64
TRADE_SECOND_SIDE = 0x80  #: outcome files: the trade printed on the second side's book


class Status(IntEnum):
    """Order event statuses. The names are Hyperliquid's, except 250-252.

    250-252 are written by the converter, not by the exchange, and are applied
    like any other event (in file order). Their names here (``CORRECTION_…``,
    ``"correction: …"``) are this library's and say more than is true of most
    of them: only a record with ``ORDER_SNAPSHOT_FIX`` is a correction, and
    those are rare. The others are regular events the exchange does not log:

    * 250 removes the order. With ``ORDER_SNAPSHOT_FIX``: an exchange snapshot
      shows the order is gone. Without it: it follows the reject of a triggered
      order the file had made rest, and takes it out.
    * 251 adds the order at the back of its price. With ``ORDER_REBUILT``: an
      order of a system account (Hyperliquidity) placed in that block. With
      ``ORDER_SNAPSHOT_FIX``: an exchange snapshot shows the order rests.
      With neither (the order's own flags, such as ``ORDER_TRIGGER``, stay):
      a triggered stop or take-profit order that starts resting, a limit
      order at its price or the unfilled rest of a market order (the exchange
      logs only ``triggered`` for it).
    * 252 sets the order's remaining size and keeps its place in the queue.
      With ``ORDER_RO_CAP`` (and ``ORDER_REDUCE_ONLY``): the exchange shrank a
      reduce-only order to the account's position; written after the block's
      trades, with the size after them. With ``ORDER_SNAPSHOT_FIX``: an
      exchange snapshot shows the size.

    Corrections (``ORDER_SNAPSHOT_FIX``) come in a BLOCK of their own.
    """

    OPEN = 0
    FILLED = 1
    CANCELED = 2
    BAD_ALO_PX_REJECTED = 3
    PERP_MARGIN_REJECTED = 4
    MIN_TRADE_NTL_REJECTED = 5
    IOC_CANCEL_REJECTED = 6
    TOO_MANY_OPEN_ORDERS_REJECTED = 7
    INSUFFICIENT_SPOT_BALANCE_REJECTED = 8
    REDUCE_ONLY_CANCELED = 9
    REDUCE_ONLY_REJECTED = 10
    ORACLE_REJECTED = 11
    POSITION_INCREASE_AT_OPEN_INTEREST_CAP_REJECTED = 12
    SELF_TRADE_CANCELED = 13
    TRIGGERED = 14
    SIBLING_FILLED_CANCELED = 15
    POSITION_FLIP_AT_OPEN_INTEREST_CAP_REJECTED = 16
    OUTCOME_SETTLED_CANCELED = 17
    SCHEDULED_CANCEL = 18
    MARGIN_CANCELED = 19
    LIQUIDATED_CANCELED = 20
    TOO_AGGRESSIVE_AT_OPEN_INTEREST_CAP_REJECTED = 21
    OPEN_INTEREST_CAP_CANCELED = 22
    OPEN_INTEREST_INCREASE_REJECTED = 23
    VAULT_WITHDRAWAL_CANCELED = 24  #: a vault's resting orders canceled to free funds for a withdrawal
    PERP_MAX_POSITION_REJECTED = 25
    DELISTED_CANCELED = 26  #: every resting order of a market canceled when it is delisted
    INSUFFICIENT_WEI_CANCELED = 27  #: spot and HIP-4: the account no longer holds the tokens behind the order
    PRIORITY_ALO_REDUCE_ONLY_REJECTED = 28  #: a new reduce-only ALO order with a priority fee, refused
    CORRECTION_GONE = 250  #: written by the converter: the order is gone
    CORRECTION_RESTS = 251  #: written by the converter: the order rests (see the flags)
    CORRECTION_SIZE = 252  #: written by the converter: the order's remaining size (see the flags)
    OTHER = 255  #: a status the format has no code for (never in published files)


#: Hyperliquid's own name of each status. 250 to 252 and 255 have none: the
#: converter writes them, and their labels here are this library's (see
#: :class:`Status` for what each means with its flags).
STATUS_NAMES = {
    0: "open", 1: "filled", 2: "canceled", 3: "badAloPxRejected", 4: "perpMarginRejected",
    5: "minTradeNtlRejected", 6: "iocCancelRejected", 7: "tooManyOpenOrdersRejected",
    8: "insufficientSpotBalanceRejected", 9: "reduceOnlyCanceled", 10: "reduceOnlyRejected",
    11: "oracleRejected", 12: "positionIncreaseAtOpenInterestCapRejected", 13: "selfTradeCanceled",
    14: "triggered", 15: "siblingFilledCanceled", 16: "positionFlipAtOpenInterestCapRejected",
    17: "outcomeSettledCanceled", 18: "scheduledCancel", 19: "marginCanceled",
    20: "liquidatedCanceled", 21: "tooAggressiveAtOpenInterestCapRejected",
    22: "openInterestCapCanceled", 23: "openInterestIncreaseRejected",
    24: "vaultWithdrawalCanceled", 25: "perpMaxPositionRejected", 26: "delistedCanceled",
    27: "insufficientWeiCanceled", 28: "priorityAloReduceOnlyRejected",
    250: "correction: gone", 251: "correction: rests", 252: "correction: size", 255: "other",
}

#: Statuses that remove the order from the book.
REMOVING_STATUSES = frozenset({1, 2, 9, 13, 15, 17, 18, 19, 20, 22, 24, 26, 27, 250})
#: Statuses that are rejections: the order never rested.
REJECT_STATUSES = frozenset({3, 4, 5, 6, 7, 8, 10, 11, 12, 16, 21, 23, 25, 28})


class Tif(IntEnum):
    """Time in force. NONE marks a trigger order (stop or take-profit) that waits off the book."""

    NONE = 0
    GTC = 1
    ALO = 2  #: add liquidity only (post-only)
    IOC = 3
    FRONTEND_MARKET = 4
    LIQUIDATION_MARKET = 5
    OTHER = 255


class OrderType(IntEnum):
    """Order types. A triggered TRAILING_STOP_MARKET behaves like a STOP_MARKET, a
    triggered TRAILING_STOP_LIMIT like a STOP_LIMIT."""

    LIMIT = 0
    MARKET = 1
    STOP_MARKET = 2
    STOP_LIMIT = 3
    TAKE_PROFIT_MARKET = 4
    TAKE_PROFIT_LIMIT = 5
    TRAILING_STOP_MARKET = 6  #: a stop whose trigger follows the price
    TRAILING_STOP_LIMIT = 7  #: a stop limit whose trigger follows the price
    #: the exchange closing an account's position as it leaves a vault: a
    #: reduce-only Ioc order that never rests
    VAULT_CLOSE = 8
    #: a type the format has no code for, only on orders that cannot rest or
    #: trigger (such as Spot Dust Conversion)
    OTHER = 255


class TradeKind(IntEnum):
    """What a trade of a HIP-4 outcome market did (see :func:`trade_kind`)."""

    NONE = 0  #: not an outcome market
    FIRST_BOOK = 1  #: both orders on the first side's book: tokens changed hands
    SECOND_BOOK = 2  #: both orders on the second side's book
    MINT = 3  #: a buy on each book: a new pair of tokens was created
    MERGE = 4  #: a sell on each book: a pair was redeemed for its collateral
    #: the maker order was not in the book, so its book is not known
    UNKNOWN = 5
    #: a system print (:attr:`Trade.is_system_print`): a settlement or an
    #: outcome action the exchange booked without a match in the book
    SYSTEM = 6


def status_name(code: int) -> str:
    """Hyperliquid's name of a status code (this library's label for 250 to 252 and 255, which the
    converter writes), or ``"status <code>"`` for one this version does not know."""
    return STATUS_NAMES.get(code, f"status {code}")


# --------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------

_META = struct.Struct("<hHqIHBBHHIQQB")  # header, magic, version, szDecimals, dex, asset, flags, day, block, blockTimeNs, coinLen
_BLOCK = struct.Struct("<hHqQQQ")  # header, number, time ns, local time ns
_ORDER = struct.Struct("<hHqBBBBBQqqI")  # header, status, side, tif, type, flags, oid, px, sz, user
_TRADE = struct.Struct("<hHqBBqqQQIIqq")  # header, takerSide, flags, px, sz, makerOid, takerOid, makerUser, takerUser, makerPos, takerPos
_SNAPORDER = struct.Struct("<hHqBBBxQqqI")  # header, side, tif, flags, pad, oid, px, sz, user
_USER = struct.Struct("<hHqI20s")  # header, user id, address
_OUTCOME_HEAD = struct.Struct("<hHqH")  # header, version
_POSITION = struct.Struct("<hHqIBBHqqqQ")  # header, user, margin, reserved, leverage, size, entryNtl, isoRawUsd, settingNs

_MAGIC = int.from_bytes(b"HLC1", "little")


#: META ``dex`` of spot pairs and HIP-4 outcome files.
DEX_SPOT = 254


class Meta(NamedTuple):
    """What the file is. The first record of every file."""

    time: int
    version: int
    size_decimals: int  #: size decimals of the instrument
    #: 0 for the main perpetuals, the deployer's dex index for a HIP-3 market,
    #: :data:`DEX_SPOT` (254) for spot pairs and HIP-4 outcome files
    dex: int
    #: asset index within the dex; the pair index for spot; 65535 in HIP-4 outcome files
    asset: int
    flags: int  #: META_OUTCOME
    day: int  #: the day, as the number YYYYMMDD
    start_block: int  #: the block the day starts from
    start_block_time_ns: int  #: that block's time, Unix nanoseconds
    #: the coin (``xyz:CL``, ``PURR/USDC``, ``@107``); ``HIP4:<outcome id>`` in a
    #: HIP-4 outcome file (some earlier outcome files held the market's title
    #: here, cut to 64 bytes). The OUTCOME record names the market.
    coin: str

    @property
    def is_outcome(self) -> bool:
        """A HIP-4 outcome market with both books in one file."""
        return bool(self.flags & META_OUTCOME)


class Block(NamedTuple):
    """A new block: the records after it, up to the next Block, happened in it."""

    time: int
    number: int  #: the block height (for a BLOCK of snapshot corrections, the snapshot's height)
    time_ns: int  #: consensus block time, Unix nanoseconds: the clock to sequence by
    #: equal to ``time_ns`` in current files: no receive time is published.
    #: (Files of the withdrawn first build had the node's receive time here.)
    local_time_ns: int

    @property
    def datetime(self):
        return unix_ns_to_datetime(self.time_ns)


class User(NamedTuple):
    """An account. Each appears once, right before the first record that refers to it,
    in the same block (its ``time`` is that block's)."""

    time: int
    user_id: int  #: a number local to the file
    address: str  #: ``0x`` and 40 hex digits


class SnapOrder(NamedTuple):
    """One order of the book at 00:00 UTC. The records come in queue order."""

    time: int
    side: int  #: BID or ASK
    tif: int
    flags: int
    oid: int
    price: int  #: x10**8
    size: int  #: remaining size, x10**8
    user_id: int


class Order(NamedTuple):
    """An order event: one change of state of one order."""

    time: int
    status: int  #: a :class:`Status` code (kept as int: a newer file can carry new codes)
    side: int  #: BID or ASK
    tif: int  #: a :class:`Tif` code
    order_type: int  #: an :class:`OrderType` code
    flags: int
    oid: int
    price: int  #: x10**8
    size: int  #: the order's unfilled size at the event, x10**8
    user_id: int

    @property
    def status_name(self) -> str:
        return status_name(self.status)


class Trade(NamedTuple):
    """A fill between a maker and a taker order."""

    time: int
    taker_side: int  #: BID: the taker bought; ASK: the taker sold
    flags: int
    price: int  #: x10**8
    size: int  #: x10**8
    maker_oid: int
    taker_oid: int
    maker_user_id: int
    taker_user_id: int
    maker_position: int  #: the maker's position before the trade, x10**8
    taker_position: int  #: the taker's position before the trade, x10**8

    @property
    def has_maker_oid(self) -> bool:
        return bool(self.flags & TRADE_MAKER_OID)

    @property
    def has_taker_oid(self) -> bool:
        return bool(self.flags & TRADE_TAKER_OID)

    @property
    def direction(self) -> int:
        """Hyperliquid's direction override (flag bits 3-4): 0 none, 1 buy, 2 sell, 3 a system print."""
        return (self.flags >> TRADE_DIRECTION_SHIFT) & 3

    @property
    def is_system_print(self) -> bool:
        """A trade the exchange booked without a match in the book.

        HIP-4 settlements and outcome actions (mint, merge, negate) against a
        system account; in perpetual and spot files, the settlement of
        positions when a market is delisted, lending-pool liquidations, vault
        position nettings, auto-deleveraging (a position closed against an
        opposite one) and positions taken over by Hyperliquid's liquidator
        (``0x4000…000a``). The counter-order was never in a book, so do not
        expect to find it there. A system print moves both accounts'
        positions like any trade. Exchange candles do not count these trades:
        leave them out of volume and price statistics when comparing with
        candles.
        """
        return (self.flags >> TRADE_DIRECTION_SHIFT) & 3 == TRADE_SYSTEM_PRINT

    @property
    def on_second_side(self) -> bool:
        """Outcome files: the trade printed on the second side's book."""
        return bool(self.flags & TRADE_SECOND_SIDE)


class Outcome(NamedTuple):
    """A HIP-4 outcome market's description (outcome files with both books only)."""

    time: int
    version: int
    text: str  #: UTF-8, one ``key=value`` per line

    def info(self) -> "OutcomeInfo":
        return OutcomeInfo.parse(self.text)


#: POSITION margin modes.
MARGIN_CROSS = 0
MARGIN_ISOLATED = 1
MARGIN_UNKNOWN = 255  #: no setting stored for the account: the exchange's default


class Position(NamedTuple):
    """An account's position in the file's instrument at 00:00 UTC (POSITION, kind 23).

    Perpetual markets only (``PERPS``, ``HIP3`` files of the current build),
    one record for each account that holds a position, after the day-start
    book. Size and entry are exact at 00:00. The margin mode, leverage and
    ``iso_raw_usd`` are the account's settings in the exchange's snapshot taken
    at ``setting_ns``, the evening before; actions that change them are not in
    the order log. :attr:`Replay.positions` follows every position through the day.
    """

    time: int
    user_id: int
    margin: int  #: MARGIN_CROSS, MARGIN_ISOLATED or MARGIN_UNKNOWN
    leverage: int  #: 0 when none is stored
    size: int  #: x10**8, signed: positive long, negative short
    #: x10**8, in the market's collateral; the entry price is entry_notional / abs(size)
    entry_notional: int
    #: isolated margin: the exchange's ``rawUsd`` x10**8 (the margin less the
    #: position's cost, so negative on a long); 0 for cross
    iso_raw_usd: int
    setting_ns: int  #: when margin, leverage and rawUsd were read, Unix nanoseconds

    @property
    def entry_price(self) -> Optional[int]:
        """The entry price x10**8 (rounded down), or None when flat."""
        return self.entry_notional * SCALE // abs(self.size) if self.size else None

    @property
    def is_isolated(self) -> bool:
        return self.margin == MARGIN_ISOLATED


OrderLogRecord = Union[Meta, Block, User, SnapOrder, Order, Trade, Outcome, Position]


def read_orderlog(source: Source) -> Iterator[OrderLogRecord]:
    """Yield every order-log record of a file, in file order.

    The aggregated L2 view every market file also carries (record kinds 0 and
    1, read with :func:`alphaquick.l2.read_l2`) and kinds this version does
    not know are skipped.

    An order-log file starts with its META record. A file whose first record
    is a depth update or a trade (kind 0 or 1) is an L2 depth & trades file:
    it raises :class:`alphaquick.FormatError`, it is not read as an order log
    without orders.
    """
    meta, block, order, trade = _META.unpack_from, _BLOCK.unpack_from, _ORDER.unpack_from, _TRADE.unpack_from
    snap, user, outcome_head = _SNAPORDER.unpack_from, _USER.unpack_from, _OUTCOME_HEAD.unpack_from
    position = _POSITION.unpack_from
    make_block, make_order, make_trade, make_snap = Block._make, Order._make, Trade._make, SnapOrder._make
    head = _HEAD.unpack_from
    started = False
    for buf in iter_blocks(source):
        pos, end = 0, len(buf)
        if not started and end >= 12:
            started = True
            if head(buf, 0)[0] in (0, 1):  # an L2 file's first record
                raise FormatError("the file starts with an L2 depth update or trade, not a META record: it is an "
                                  "L2 depth & trades file, read it with alphaquick.read_l2")
        while pos < end:
            if pos + 12 > end:
                raise FormatError(f"a record header is cut off at the end of a block ({end - pos} bytes left)")
            kind, size = head(buf, pos)
            if size < 12 or pos + size > end:
                raise FormatError(f"record of kind {kind} at offset {pos} has an invalid size {size}")
            at, pos = pos, pos + size
            if kind == KIND_ORDER:
                _need(kind, size, 45)
                yield make_order(order(buf, at)[2:])
            elif kind == KIND_TRADE:
                _need(kind, size, 70)
                yield make_trade(trade(buf, at)[2:])
            elif kind == KIND_BLOCK:
                _need(kind, size, 36)
                yield make_block(block(buf, at)[2:])
            elif kind == KIND_SNAPORDER:
                _need(kind, size, 44)
                yield make_snap(snap(buf, at)[2:])
            elif kind == KIND_USER:
                _need(kind, size, 36)
                _, _, time, user_id, address = user(buf, at)
                yield User(time, user_id, "0x" + address.hex())
            elif kind == KIND_META:
                _need(kind, size, 45)
                fields = meta(buf, at)
                if fields[3] != _MAGIC:
                    raise FormatError("META record without the HLC1 magic: not an order-log file")
                coin_len = fields[12]
                if 45 + coin_len > size:
                    raise FormatError("META coin name runs past the record")
                coin = bytes(buf[at + 45:at + 45 + coin_len]).decode("utf-8", "replace")
                yield Meta(fields[2], *fields[4:12], coin)
            elif kind == KIND_OUTCOME:
                _need(kind, size, 14)
                _, _, time, version = outcome_head(buf, at)
                text = bytes(buf[at + 14:at + size]).decode("utf-8", "replace")
                yield Outcome(time, version, text)
            elif kind == KIND_POSITION:
                _need(kind, size, 52)
                _, _, time, user_id, margin, _reserved, leverage, *rest = position(buf, at)
                yield Position(time, user_id, margin, leverage, *rest)


def _need(kind: int, size: int, minimum: int) -> None:
    if size < minimum:
        raise FormatError(f"record of kind {kind} has {size} bytes, fewer than its {minimum}")


# --------------------------------------------------------------------------
# HIP-4 outcome markets
# --------------------------------------------------------------------------

#: One whole unit of collateral per pair, in the format's fixed point.
ONE = SCALE


@dataclass
class OutcomeInfo:
    """What an OUTCOME record says about the market. Keys a version does not know are ignored."""

    outcome: Optional[int] = None  #: the outcome id (the coin ``#N`` is the id times ten plus the side)
    title: str = ""  #: the market as Hyperliquid's app names it
    sides: tuple[str, str] = ("Yes", "No")  #: names of the first and the second side
    question_id: Optional[int] = None
    question: str = ""  #: the question the outcome answers, when it is one of several
    template: str = ""
    fields: list[tuple[str, str]] = field(default_factory=list)
    venue: str = ""
    deployer: str = ""
    settled: Optional[float] = None  #: the first side's settlement value (1, 0 or 0.5), when settled
    settle_detail: str = ""

    @classmethod
    def parse(cls, text: str) -> "OutcomeInfo":
        info = cls()
        sides = ["", ""]
        for line in text.splitlines():
            key, sep, value = line.partition("=")
            if not sep:
                continue
            key, value = key.strip(), value.strip()
            if key == "outcome":
                info.outcome = _int_or_none(value)
            elif key == "title":
                info.title = value
            elif key == "side0":
                sides[0] = value
            elif key == "side1":
                sides[1] = value
            elif key == "question_id":
                info.question_id = _int_or_none(value)
            elif key == "question":
                info.question = value
            elif key == "template":
                info.template = value
            elif key == "fields":
                info.fields = [tuple(pair.split(":", 1)) for pair in value.split("|") if ":" in pair]  # type: ignore[misc]
            elif key == "venue":
                info.venue = value
            elif key == "deployer":
                info.deployer = value
            elif key == "settled":
                try:
                    number = float(value)
                    info.settled = number if number == number and abs(number) != float("inf") else None
                except ValueError:
                    info.settled = None
            elif key == "settle_detail":
                info.settle_detail = value
        info.sides = (sides[0] or "Yes", sides[1] or "No")
        if not info.title:
            info.title = f"Outcome {info.outcome}" if info.outcome is not None else "Outcome market"
        return info


def _int_or_none(value: str) -> Optional[int]:
    try:
        return int(value)
    except ValueError:
        return None


def as_placed(side: int, price: int, flags: int) -> tuple[bool, int, int]:
    """An order of an outcome file as it was placed: ``(on_second_book, side, price)``.

    Outcome files store every order in the first side's terms: a buy of the
    second side at ``q`` is written as an ask at ``1 - q`` with
    ``ORDER_SECOND_SIDE``. This undoes that: a buy of "No" at 0.07698 comes
    back as ``(True, BID, 7_698_000)``.
    """
    if flags & ORDER_SECOND_SIDE:
        return True, (ASK if side == BID else BID), ONE - price
    return False, side, price


def trade_kind(trade_flags: int, taker_side: int, maker_flags: Optional[int]) -> TradeKind:
    """What a trade of an outcome file did.

    ``maker_flags`` are the maker order's flags as it rests in the book before
    the trade (None when it is not there). A system print (direction bits 3)
    is :attr:`TradeKind.SYSTEM`. Both orders on one book exchanged tokens; a
    taker and maker on different books minted a pair when the taker's order,
    as placed, was a buy, and merged one when it was a sell.
    """
    if (trade_flags >> TRADE_DIRECTION_SHIFT) & 3 == TRADE_SYSTEM_PRINT:
        return TradeKind.SYSTEM
    if maker_flags is None:
        return TradeKind.UNKNOWN
    taker_second = bool(trade_flags & TRADE_SECOND_SIDE)
    maker_second = bool(maker_flags & ORDER_SECOND_SIDE)
    if not taker_second and not maker_second:
        return TradeKind.FIRST_BOOK
    if taker_second and maker_second:
        return TradeKind.SECOND_BOOK
    placed = (ASK if taker_side == BID else BID) if taker_second else taker_side
    return TradeKind.MINT if placed == BID else TradeKind.MERGE


# --------------------------------------------------------------------------
# The order-level book
# --------------------------------------------------------------------------


class RestingOrder:
    """An order in the book. ``size`` is its remaining size (x10**8)."""

    __slots__ = ("oid", "side", "price", "size", "user_id", "flags", "seq")

    def __init__(self, oid: int, side: int, price: int, size: int, user_id: int, flags: int, seq: int) -> None:
        self.oid = oid
        self.side = side
        self.price = price
        self.size = size
        self.user_id = user_id
        self.flags = flags
        #: arrival number: lower is earlier, so further ahead in its price's
        #: queue. In an outcome book that holds within the orders placed as
        #: sells and within those placed as buys: the sells come first at a
        #: price, whatever their number (see :meth:`OrderBook.queue`).
        self.seq = seq

    def __repr__(self) -> str:
        side = "bid" if self.side == BID else "ask"
        return f"RestingOrder(oid={self.oid}, {side} {self.price / SCALE:g} x {self.size / SCALE:g}, user={self.user_id})"


class OrderBook:
    """The order-level (L3) book: every resting order, in queue order at each price.

    Apply SNAPORDER, ORDER and TRADE records in file order with :meth:`apply`
    (:class:`Replay` does this for you). The rules are the format's:

    * SNAPORDER adds an order; the records come in queue order.
    * ORDER ``open`` with a time in force other than NONE adds an order at the
      back of its price; status 251 adds one; status 252 sets the remaining
      size and keeps the place in the queue (see :class:`Status`).
    * ORDER with a removing status (:data:`REMOVING_STATUSES`) removes it.
    * TRADE reduces the maker and the taker order, where each rests.
    * Everything else (rejects, ``triggered``, trigger-order placements)
      leaves the book as it is.

    An order filled down to zero stays listed (size 0) until the event that
    removes it, which follows in the same block.

    Queue order is the order of the placements. It is exact except among
    orders at one price placed less than 400 ms apart: there the exchange
    sorts post-only orders by the priority fee their senders paid, which is
    not in the data, so a later order can be ahead of an earlier one. Outcome
    markets allow no priority fees.

    ``outcome=True`` (set by :class:`Replay` for a HIP-4 outcome file) is for
    a book that holds both side books of an outcome market, written in the
    first side's terms. At one price the exchange's queue order is
    price-side-time: the orders placed as sells are ahead of the orders placed
    as buys, each group in placement order. At a bid that is the second side's
    sells, then the first side's buys; at an ask the first side's sells, then
    the second side's buys. :meth:`queue` and :meth:`queue_position` follow
    that order. The price levels (:attr:`bids`, :attr:`asks`, :meth:`depth`)
    add up both books.
    """

    def __init__(self, *, outcome: bool = False) -> None:
        #: oid -> RestingOrder
        self.orders: dict[int, RestingOrder] = {}
        #: total resting size per price, best first
        self.bids = Levels(descending=True)
        self.asks = Levels(descending=False)
        # (side, price, ORDER_SECOND_SIDE bit or 0) -> {oid: order}, front of the queue first
        self._queues: dict[tuple[int, int, int], dict[int, RestingOrder]] = {}
        self._seq = 0
        self._book_bit = ORDER_SECOND_SIDE if outcome else 0

    def __len__(self) -> int:
        """Orders in the book, those filled down to size 0 and not removed yet included."""
        return len(self.orders)

    @property
    def outcome(self) -> bool:
        """True for a book of both side books of an outcome market (HIP-4 outcome files)."""
        return bool(self._book_bit)

    @outcome.setter
    def outcome(self, value: bool) -> None:
        bit = ORDER_SECOND_SIDE if value else 0
        if bit == self._book_bit:
            return
        self._book_bit = bit
        self._queues = {}
        for order in sorted(self.orders.values(), key=lambda o: o.seq):
            self._queues.setdefault(self._key(order.side, order.price, order.flags), {})[order.oid] = order

    def _key(self, side: int, price: int, flags: int) -> tuple[int, int, int]:
        return side, price, flags & self._book_bit

    def _books(self, side: int) -> tuple[int, ...]:
        """The book bits of a price's queue, front first: the book whose orders were placed as sells."""
        if not self._book_bit:
            return (0,)
        return (ORDER_SECOND_SIDE, 0) if side == BID else (0, ORDER_SECOND_SIDE)

    # -- changes -----------------------------------------------------------

    def apply(self, record: OrderLogRecord) -> None:
        """Apply one record. Records that do not change the book are ignored."""
        kind = type(record)
        if kind is Order:
            self.apply_order(record)  # type: ignore[arg-type]
        elif kind is Trade:
            self.apply_trade(record)  # type: ignore[arg-type]
        elif kind is SnapOrder:
            self.insert(record.oid, record.side, record.price, record.size, record.user_id, record.flags)  # type: ignore[union-attr]

    def apply_order(self, record: Order) -> None:
        status = record.status
        if status == 252:  # remaining size, same place in the queue
            self.resize(record.oid, record.size)
        elif (status == 0 and record.tif != 0) or status == 251:  # open (not a waiting trigger order); the order rests
            self.insert(record.oid, record.side, record.price, record.size, record.user_id, record.flags)
        elif status in REMOVING_STATUSES:
            self.remove(record.oid)

    def apply_trade(self, record: Trade) -> None:
        if record.flags & TRADE_MAKER_OID:
            self.reduce(record.maker_oid, record.size)
        if record.flags & TRADE_TAKER_OID:
            self.reduce(record.taker_oid, record.size)

    def insert(self, oid: int, side: int, price: int, size: int, user_id: int, flags: int = 0) -> RestingOrder:
        """Add an order at the back of its price. An order already there with this id is replaced."""
        if oid in self.orders:
            self.remove(oid)
        self._seq += 1
        order = RestingOrder(oid, side, price, size, user_id, flags, self._seq)
        self.orders[oid] = order
        key = (side, price, flags & self._book_bit)
        queue = self._queues.get(key)
        if queue is None:
            self._queues[key] = {oid: order}
        else:
            queue[oid] = order
        (self.bids if side == BID else self.asks).add(price, size)
        return order

    def remove(self, oid: int) -> Optional[RestingOrder]:
        order = self.orders.pop(oid, None)
        if order is not None:
            (self.bids if order.side == BID else self.asks).add(order.price, -order.size)
            key = (order.side, order.price, order.flags & self._book_bit)
            queue = self._queues[key]
            del queue[oid]
            if not queue:
                del self._queues[key]
        return order

    def reduce(self, oid: int, by: int) -> bool:
        """Take ``by`` off an order's remaining size (not below zero). False when it is not in the book."""
        order = self.orders.get(oid)
        if order is None:
            return False
        taken = min(by, order.size)
        order.size -= taken
        self._levels(order.side).add(order.price, -taken)
        return True

    def resize(self, oid: int, size: int) -> bool:
        """Set an order's remaining size and keep its place in the queue."""
        order = self.orders.get(oid)
        if order is None:
            return False
        self._levels(order.side).add(order.price, size - order.size)
        order.size = size
        return True

    def clear(self) -> None:
        self.orders.clear()
        self._queues.clear()
        self.bids.clear()
        self.asks.clear()
        self._seq = 0

    def _levels(self, side: int) -> Levels:
        return self.bids if side == BID else self.asks

    # -- reading -----------------------------------------------------------

    def best_bid(self) -> Optional[int]:
        """The best bid price (x10**8), or None."""
        return self.bids.best()

    def best_ask(self) -> Optional[int]:
        """The best ask price (x10**8), or None."""
        return self.asks.best()

    def mid(self) -> Optional[int]:
        """The mid price x10**8 (rounded down), or None unless both sides have orders."""
        bid, ask = self.bids.best(), self.asks.best()
        return None if bid is None or ask is None else (bid + ask) // 2

    def queue(self, side: int, price: int, second_side: Optional[bool] = None) -> list[RestingOrder]:
        """The orders resting at a price, front of the queue first.

        In an outcome book (:attr:`outcome`) both side books rest at a price
        and the exchange's order is price-side-time: the orders placed as sells
        first, then the orders placed as buys, each in placement order. At a
        bid that is the second side's sells (``ORDER_SECOND_SIDE``), then the
        first side's buys; at an ask the first side's sells, then the second
        side's buys. ``second_side=True`` or ``False`` keeps only that book's
        orders, in the same order. Elsewhere there is one book, and
        ``second_side=True`` gives an empty list.

        An order filled down to zero is still listed (size 0) until the event
        that removes it, later in the same block. Among orders placed less
        than 400 ms apart the order can differ from the exchange's (see the
        class description).
        """
        if second_side and not self._book_bit:
            return []
        orders: list[RestingOrder] = []
        for bit in self._books(side):
            if second_side is None or bool(bit) == second_side:
                orders.extend(self._queues.get((side, price, bit), {}).values())
        return orders

    def queue_position(self, oid: int) -> Optional[tuple[int, int]]:
        """``(orders_ahead, size_ahead)`` of a resting order in its price's queue, or None.

        In an outcome book the orders of both side books count, in the
        exchange's order (see :meth:`queue`): an order placed as a buy has
        every order placed as a sell at its price ahead of it. Orders placed
        less than 400 ms before this one may in fact be behind it, and those
        placed less than 400 ms after it ahead (priority fees, which the data
        does not show; outcome markets have none).
        """
        order = self.orders.get(oid)
        if order is None:
            return None
        ahead = size = 0
        for bit in self._books(order.side):
            for other in self._queues.get((order.side, order.price, bit), {}).values():
                if other is order:
                    return ahead, size
                if other.size > 0:  # an order filled to zero is about to be removed
                    ahead += 1
                    size += other.size
        raise AssertionError("an order is missing from its queue")  # pragma: no cover

    def depth(self, side: int, levels: Optional[int] = 10) -> list[tuple[int, int, int]]:
        """``[(price, total_size, order_count), ...]`` from the best price outwards.

        Orders filled down to zero (removed by an event later in the same
        block) are not counted. In an outcome book both side books count.
        """
        out = []
        queues = self._queues
        for price, total in self._levels(side).top(levels):
            count = 0
            for bit in ((0, ORDER_SECOND_SIDE) if self._book_bit else (0,)):
                queue = queues.get((side, price, bit))
                if queue:
                    count += sum(1 for order in queue.values() if order.size > 0)
            out.append((price, total, count))
        return out

    def orders_of(self, user_id: int) -> list[RestingOrder]:
        """Every resting order of one account."""
        return [order for order in self.orders.values() if order.user_id == user_id]


# --------------------------------------------------------------------------
# Positions (perpetual files)
# --------------------------------------------------------------------------


def position_fill(size: int, entry: int, delta: int, price: int) -> tuple[int, int, int]:
    """One fill on a position, as the exchange does it.

    ``size`` and ``delta`` are signed x10**8 (``delta`` positive for a buy),
    ``price`` x10**8, and ``entry`` the entry notional in the exchange's own
    integer, x10**6 of the collateral (a POSITION record's ``entry_notional``
    // 100). Returns ``(size, entry, closed)`` after the fill, ``closed`` being
    the part of the old position the fill closed (x10**8, not signed).

    Adding to a position adds the fill's notional, rounded down; reducing it
    keeps the entry price, scaling the notional by the remaining fraction in
    64-bit floating point as the exchange does; going through zero starts a
    new entry at the fill price.
    """
    new = size + delta
    if size == 0 or (size > 0) == (delta > 0):
        entry += price * abs(delta) // 10**10
        closed = 0
    elif abs(delta) <= abs(size):
        entry = math.floor(entry * (abs(new) / abs(size)))
        closed = abs(delta)
    else:
        entry = price * abs(new) // 10**10
        closed = abs(size)
    return new, (entry if new else 0), closed


class AccountPosition:
    """One account's position in a perpetual market, followed through the day.

    Sizes, prices and money are integers x10**8 (money in the market's
    collateral, USDC for the main dex). PnL is before fees and funding, which
    the files do not hold.
    """

    __slots__ = ("user_id", "size", "_entry", "realized", "start_size", "start_entry_notional",
                 "margin", "leverage", "fills", "entry_known", "_day_known")

    def __init__(self, user_id: int, size: int = 0, entry_notional: int = 0, margin: int = MARGIN_UNKNOWN,
                 leverage: int = 0) -> None:
        self.user_id = user_id
        self.size = size  #: x10**8, signed: positive long, negative short
        self._entry = entry_notional // 100  # the exchange's integer, x10**6
        #: realized PnL since 00:00 x10**8: (fill price - entry price) x closed size
        #: for a long, the opposite for a short, summed (Hyperliquid's closed PnL).
        #: Closings made while the entry was not known (``entry_known``) are not in it.
        self.realized = 0
        #: the position at 00:00 x10**8: its POSITION record or, in a file
        #: without POSITION records, the position before the account's first
        #: fill (0 for an account with neither)
        self.start_size = size
        #: its entry notional at 00:00 x10**8 (0, not known, in a file without POSITION records)
        self.start_entry_notional = entry_notional
        self.margin = margin  #: from the POSITION record: MARGIN_CROSS, MARGIN_ISOLATED or MARGIN_UNKNOWN
        self.leverage = leverage  #: from the POSITION record, 0 when none is stored
        self.fills = 0  #: fills since 00:00
        #: False when the entry is not known: the file has no POSITION records
        #: (perpetual files published before 29 November 2026) and the account
        #: held a position before its first fill, or a fill's start position
        #: disagreed with the rebuilt one (never in a published file). It is
        #: known again once the position goes flat or through zero; the day's
        #: PnL (:meth:`day_pnl`) stays unknown.
        self.entry_known = True
        self._day_known = True  # False once a fill came while the entry was not known

    @property
    def entry_notional(self) -> int:
        """The entry notional x10**8: the exchange's x10**6 integer times 100."""
        return self._entry * 100

    @property
    def entry_price(self) -> Optional[int]:
        """The entry price x10**8 (rounded down), or None when flat or not known."""
        if not self.size or not self.entry_known:
            return None
        return self._entry * 100 * SCALE // abs(self.size)

    def unrealized(self, mark: int) -> Optional[int]:
        """Unrealized PnL x10**8 at a mark price x10**8 (the files hold no mark price:
        take the book's :meth:`OrderBook.mid`). None when the entry is not known."""
        if not self.entry_known:
            return None
        if not self.size:
            return 0
        return self.size * mark // SCALE - (1 if self.size > 0 else -1) * self._entry * 100

    def start_unrealized(self, mark: int) -> int:
        """The 00:00 position's unrealized PnL x10**8 at a mark price (the 00:00 mark).

        In a file without POSITION records the 00:00 entry is not known
        (``start_entry_notional`` is 0), and this is the position's whole
        value at the mark, not a PnL.
        """
        if not self.start_size:
            return 0
        return self.start_size * mark // SCALE - (1 if self.start_size > 0 else -1) * self.start_entry_notional

    def day_pnl(self, mark: int, start_mark: int) -> Optional[int]:
        """PnL since 00:00 x10**8: realized + unrealized at ``mark`` - unrealized at 00:00 at ``start_mark``.

        None when the entry is not known now, or was not known at some time
        of the day (a file without POSITION records, for an account that held
        a position before its first fill): the day's realized PnL is then
        incomplete, also after ``entry_known`` is True again.
        """
        now = self.unrealized(mark)
        if now is None or not self._day_known:
            return None
        return self.realized + now - self.start_unrealized(start_mark)

    def fill(self, delta: int, price: int) -> None:
        """Apply one fill: ``delta`` x10**8 signed (positive for a buy), ``price`` x10**8."""
        old_size, old_entry = self.size, self._entry
        self.size, self._entry, closed = position_fill(old_size, old_entry, delta, price)
        self.fills += 1
        if not self.entry_known:
            self._day_known = False  # what this fill closed is not counted: no PnL for the day
        if closed and self.entry_known:
            # the entry notional the closed part carried, as the exchange removed it
            removed = old_entry - (self._entry if abs(delta) <= abs(old_size) else 0)
            sign = 1 if old_size > 0 else -1
            self.realized += sign * (price * closed - removed * 100 * SCALE) // SCALE
        if not self.entry_known and (self.size == 0 or (old_size > 0) != (self.size > 0)):
            self.entry_known = True  # flat, or a new entry at the fill price

    def __repr__(self) -> str:
        entry = self.entry_price
        return (f"AccountPosition(user={self.user_id}, size={self.size / SCALE:g}, "
                f"entry={'?' if entry is None else f'{entry / SCALE:g}'}, realized={self.realized / SCALE:g})")


# --------------------------------------------------------------------------
# Replay: records applied in order, with the state a reader needs
# --------------------------------------------------------------------------


class Replay:
    """Read a file and keep its book up to date as you iterate.

    Iterating yields each record after it has been applied to :attr:`book`.
    The book is the exchange's at the end of each block: while a block's
    records are being applied it is a state on the way there and can be
    crossed, so read it when a Block record is yielded (the block before it
    is then complete) or after :meth:`run`.
    Alongside it the replay keeps the file's :attr:`meta`, :attr:`outcome`
    (outcome files with both books), the accounts seen so far
    (:attr:`accounts`, user id -> address), the current :attr:`block` and, for
    each trade of an outcome market, its :attr:`last_trade_kind` (read from the
    book before the trade changed it). Records are applied in file order,
    which is the order the format requires.

    For an outcome file the book holds both side books, with the exchange's
    queue order at each price (``OrderBook(outcome=True)``, set from the META
    record).

    In a perpetual market's file (``PERPS``, ``HIP3``: META ``dex`` not 254)
    the replay also follows every account's position (:attr:`positions`): it
    starts from the POSITION records at 00:00 and applies every fill (system
    prints too) with the exchange's entry rule. Each TRADE carries both
    accounts' position before it; a disagreement with the rebuilt position
    is counted in :attr:`position_mismatches` (0 on every published file) and
    the account goes on from the trade's figure with its entry not known. In
    spot and HIP-4 files a trade's start position is a token balance, not a
    position, and nothing is followed (:attr:`tracks_positions` is False).
    """

    def __init__(self, source: Source) -> None:
        self.source = source
        self.book = OrderBook()
        self.meta: Optional[Meta] = None
        self.outcome: Optional[OutcomeInfo] = None
        self.accounts: dict[int, str] = {}
        self._ids: dict[str, int] = {}  # address -> account id, for user_id()
        self.block: Optional[Block] = None
        self.last_trade_kind: TradeKind = TradeKind.NONE
        #: perpetual files: user id -> position, for every account with a
        #: POSITION record or a fill so far (flat ones included: they keep
        #: their realized PnL)
        self.positions: dict[int, AccountPosition] = {}
        #: fills whose start position differed from the rebuilt one
        self.position_mismatches = 0
        #: True in a perpetual market's file, once its META record is read
        self.tracks_positions = False
        self._seeded = False  # the file has POSITION records
        self._outcome_file = False
        self._reader: Optional[Iterator[OrderLogRecord]] = None
        self._pending: Optional[OrderLogRecord] = None
        self._exhausted = False  # the reader has no record left
        self._failed: Optional[FormatError] = None  # reading stopped at this error
        # Orders removed in the current block, with their flags: a block's
        # removals are meant to follow its trades, and a file that writes one
        # first must not lose the maker's book (Order-Log Replay regroups too).
        self._removed_in_block: dict[int, int] = {}

    def __iter__(self) -> Iterator[OrderLogRecord]:
        """Yield each record after applying it, from wherever the replay stands."""
        step = self._step
        for record in self._records():
            step(record)
            yield record

    def run(self, until: Optional[int] = None) -> "Replay":
        """Read on and return the replay.

        With ``until`` (a time in ticks, see :func:`alphaquick.datetime_to_ticks`),
        stop before the first block later than it: the book is then as it
        stood at that moment. The file's first block, which carries the
        day-start book, is always read, so a moment before the day starts gives
        the day-start book. Otherwise read to the end of the file. Blocks are the
        clock: every other record carries the time of its block. A replay can
        be run on in steps
        (``run(until=t1)``, then ``run(until=t2)`` or a ``for`` loop): each
        continues where the previous one stopped.
        """
        step = self._step
        for record in self._records():
            if until is not None and type(record) is Block and record.time > until and self.block is not None:
                self._pending = record  # read but not applied: the next run starts with it
                break
            step(record)
        return self

    def _records(self) -> Iterator[OrderLogRecord]:
        # Not "yield from": stopping a loop over this generator must not close
        # the file reader, so that the replay can go on later.
        if self._reader is None:
            self._reader = read_orderlog(self.source)
        while True:
            if self._pending is not None:
                record, self._pending = self._pending, None
            else:
                if self._failed is not None:
                    # The reader stopped at an error (a truncated or damaged
                    # file). Reading on must say so again: the file did not end.
                    raise self._failed
                try:
                    record = next(self._reader, None)
                except FormatError as error:
                    self._failed = error
                    raise
                if record is None:
                    self._exhausted = True
                    return
            yield record

    @property
    def at_end(self) -> bool:
        """True once every record of the file has been applied.

        After ``run(until=…)`` it means the file has no block later than
        ``until``: the book is the file's last, as of :attr:`block`, which can
        be well before the moment asked. A file holds only the blocks in which
        something happened to the instrument, so that is the rule in a quiet
        market, and also what a preview or a file cut short between two
        frames looks like.
        It stays False when reading stopped at an error (a truncated or
        damaged file raises :class:`alphaquick.FormatError`, and raises it
        again if the replay is run on).
        """
        return self._exhausted and self._pending is None

    def _step(self, record: OrderLogRecord) -> None:
        kind = type(record)
        if kind is Order:
            if self._outcome_file and record.status in REMOVING_STATUSES:  # type: ignore[union-attr]
                gone = self.book.orders.get(record.oid)  # type: ignore[union-attr]
                if gone is not None:
                    self._removed_in_block[gone.oid] = gone.flags
            self.book.apply_order(record)  # type: ignore[arg-type]
        elif kind is Trade:
            if self._outcome_file:
                self.last_trade_kind = trade_kind(record.flags, record.taker_side, self._maker_flags(record))  # type: ignore[arg-type, union-attr]
            elif self.tracks_positions:
                self._fill_positions(record)  # type: ignore[arg-type]
            self.book.apply_trade(record)  # type: ignore[arg-type]
        elif kind is Block:
            self.block = record  # type: ignore[assignment]
            self._removed_in_block.clear()
        elif kind is SnapOrder:
            self.book.apply(record)
        elif kind is User:
            self.accounts[record.user_id] = record.address  # type: ignore[union-attr]
            self._ids[record.address] = record.user_id  # type: ignore[union-attr]
        elif kind is Meta:
            self.meta = record  # type: ignore[assignment]
            self._outcome_file = record.is_outcome  # type: ignore[union-attr]
            self.book.outcome = self._outcome_file  # both side books, sells placed ahead of buys
            self.tracks_positions = record.dex != DEX_SPOT and not self._outcome_file  # type: ignore[union-attr]
        elif kind is Outcome:
            self.outcome = record.info()  # type: ignore[union-attr]
        elif kind is Position:
            if self.tracks_positions:
                self._seeded = True
                self.positions[record.user_id] = AccountPosition(  # type: ignore[union-attr]
                    record.user_id, record.size, record.entry_notional, record.margin, record.leverage)  # type: ignore[union-attr]

    def _fill_positions(self, trade: Trade) -> None:
        taker_buys = trade.taker_side == BID
        same = trade.maker_user_id == trade.taker_user_id
        for second, (user_id, start, buys) in enumerate(((trade.maker_user_id, trade.maker_position, not taker_buys),
                                                         (trade.taker_user_id, trade.taker_position, taker_buys))):
            if second and same:
                start = self.positions[user_id].size  # both start positions are from before the trade
            position = self.positions.get(user_id)
            if position is None:
                position = self.positions[user_id] = AccountPosition(user_id)
                if start and not self._seeded:
                    # a file without POSITION records: the position before the
                    # first fill is known, its entry is not
                    position.size = position.start_size = start
                    position.entry_known = False
            if position.size != start:
                self.position_mismatches += 1
                position.size, position._entry, position.entry_known = start, 0, False
            position.fill(trade.size if buys else -trade.size, trade.price)

    def position(self, user_id: int) -> Optional[AccountPosition]:
        """An account's position (perpetual files), or None when it has neither a POSITION record nor a fill yet."""
        return self.positions.get(user_id)

    def _maker_flags(self, trade: Trade) -> Optional[int]:
        if not trade.flags & TRADE_MAKER_OID:
            return None
        maker = self.book.orders.get(trade.maker_oid)
        if maker is not None:
            return maker.flags
        return self._removed_in_block.get(trade.maker_oid)

    def address(self, user_id: int) -> str:
        """The address of an account id, or ``"?"`` when it has not been seen."""
        return self.accounts.get(user_id, "?")

    def user_id(self, address: str) -> Optional[int]:
        """The account id of an address (``0x…``, any case) in this file, or None when it has not
        been seen up to where the replay stands. Account ids are local to a file: look one up
        in each file, for :meth:`position`, :meth:`OrderBook.orders_of` or a record's ``user_id``."""
        return self._ids.get(address.strip().lower())

    @property
    def datetime(self):
        """The time of the current block, as a UTC datetime, or None before the first block."""
        return None if self.block is None else self.block.datetime


def record_datetime(record: OrderLogRecord):
    """The time in a record's header as a UTC datetime."""
    return ticks_to_datetime(record.time)
