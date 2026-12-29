"""The ``alphaquick`` command: look into a file without writing code.

    alphaquick info FILE                 what the file holds
    alphaquick book FILE [--at 12:00]    the book at a moment (UTC), or at the end
    alphaquick positions FILE [--at 12:00]  perpetual order log: positions at a moment
    alphaquick dump FILE [--limit N]     records as JSON lines, for any other tool
    alphaquick to-parquet FILE [-o DIR]  trades (and quotes or order events) as Parquet
    alphaquick samples [fetch NAME]      the free sample files
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import date, datetime, time as dtime, timezone
from pathlib import Path
from typing import Optional, Sequence

from . import __version__, detect, l2, names, orderlog, samples, wallets
from ._container import FormatError, TruncatedFileError
from ._time import SCALE, datetime_to_ticks, ticks_to_datetime


def _px(value: Optional[int]) -> str:
    return "-" if value is None else f"{value / SCALE:,.8f}".rstrip("0").rstrip(".")


def _sz(value: int) -> str:
    return f"{value / SCALE:,.8f}".rstrip("0").rstrip(".")


def _kind_of(path: str) -> str:
    parsed = names.parse_l2_name(path)
    if parsed is not None and parsed.continuity:
        raise ValueError(f"{os.path.basename(path)} is a continuity file (JSON lines: the seeds and gaps of the feed), "
                         "not a data file: give the .bin.lz4 file next to it (the commands read the continuity "
                         "file beside it, or the one given with --continuity)")
    kind = names.file_kind(path) or detect(path)
    if kind is None or (kind != "wallets" and os.path.getsize(path) <= 4):
        raise FormatError("the file holds no records" + ("" if os.path.getsize(path) else ": it is empty (0 bytes)"))
    return kind


def _need_meta(replay: orderlog.Replay, truncated: Optional[FormatError]) -> None:
    """An order-log file starts with its META record: without one there is nothing to report."""
    if replay.meta is None:
        raise truncated or FormatError("the file has no META record: it is not an order-log file")


def _no_wallets(kind: str, command: str) -> None:
    if kind == "wallets":
        raise ValueError(f"{command} reads data files (.bin.lz4); a wallet file (WALLETS_HLC_<day>.jsonl.lz4) "
                         "holds accounts, not a book: try alphaquick info or alphaquick dump on it, or alphaquick.wallets")


def _file_day(path: str, kind: str) -> Optional[date]:
    """The UTC day of a file, from its name or (order log) its META record, or its first record."""
    parsed = names.parse_orderlog_name(path) if kind == "orderlog" else names.parse_l2_name(path)
    if parsed:
        return datetime.strptime(parsed.day, "%Y%m%d").date()
    if kind == "orderlog":
        for record in orderlog.read_orderlog(path):
            if isinstance(record, orderlog.Meta):
                return datetime.strptime(str(record.day), "%Y%m%d").date()
            break
        return None
    for event in l2.read_l2(path):
        return ticks_to_datetime(event.time).date()
    return None


def parse_moment(text: str, day: Optional[date]) -> datetime:
    """``HH:MM[:SS[.ffffff]]`` on the file's day, or a full ISO date and time.

    The result is in UTC: a time without an offset is taken as UTC, one with
    an offset (``2026-11-24T13:00+01:00``) is converted.
    """
    clock = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?", text.strip())
    try:
        if clock:
            if day is None:
                raise ValueError("the file's day is not known: give a full date and time, e.g. 2026-11-01T12:00")
            hours, minutes, seconds, fraction = clock.groups()
            moment = dtime(int(hours), int(minutes), int(seconds or 0), int((fraction or "0").ljust(6, "0")))
            return datetime.combine(day, moment, timezone.utc)
        # Python 3.10's fromisoformat takes 0, 3 or 6 fraction digits: pad to 6.
        iso = re.sub(r"\.(\d{1,6})", lambda m: "." + m.group(1).ljust(6, "0"), text.strip().replace("Z", "+00:00"))
        moment = datetime.fromisoformat(iso)
    except ValueError as error:
        if "day is not known" in str(error):
            raise
        raise ValueError(f"--at {text!r} is not a time: give HH:MM[:SS[.ffffff]] on the file's day, or a full date "
                         "and time such as 2026-11-24T12:00 (UTC, unless it ends with an offset such as +01:00)") from None
    # a time with an offset is that moment in UTC: everything printed is UTC
    return moment.astimezone(timezone.utc) if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------


def cmd_info(args: argparse.Namespace) -> int:
    path = args.file
    kind = _kind_of(path)
    size = os.path.getsize(path)
    print(f"{os.path.basename(path)}  ({_mb(size)})")
    if kind == "wallets":
        header = wallets.meta(path)
        height = header.get("snapshot_height")
        print(f"Wallets at the start of {header.get('date')}: the exchange snapshot of block "
              f"{f'{height:,}' if isinstance(height, int) else '?'} at {header.get('snapshot_time', '?')}")
        print(f"{len(header.get('dexes', {})):,} perpetual dexes, {len(header.get('tokens', {})):,} spot tokens")
        print(f"{wallets.count(path):,} accounts")
        return 0
    if kind == "l2":
        parsed = names.parse_l2_name(path)
        if parsed:
            print(f"L2 depth & trades: {parsed.symbol} on {parsed.venue}, {parsed.day}")
        continuity = _continuity(path, args.continuity)
        lines = l2.read_continuity(continuity) if continuity is not None else None
        book = l2.L2Book()
        depth = trades = clears = 0
        gaps: Counter = Counter()
        first = last = None
        truncated = None
        try:
            for event in l2.read_l2(path, continuity=lines):
                kind_of = type(event)
                if kind_of is l2.Gap:
                    gaps[event.reason] += 1
                    book.apply_gap(event)
                    continue
                first = event.time if first is None else first
                last = event.time
                if kind_of is l2.Trade:
                    trades += 1
                else:
                    depth += 1
                    clears += bool(event.flags & l2.CLEAR)
                    book.apply(event)
        except TruncatedFileError as error:
            truncated = error
        if truncated is not None and first is None:
            raise truncated  # cut before its first record: there is nothing to report
        print(f"{_count(depth, 'depth update')}, {_count(clears, 'seed')} (fresh copies of the book), {_count(trades, 'trade')}")
        if first is not None:
            print(f"from {ticks_to_datetime(first):%Y-%m-%d %H:%M:%S.%f} to {ticks_to_datetime(last):%Y-%m-%d %H:%M:%S.%f} UTC")
        if lines is not None:
            told = ", ".join(f"{reason} {n:,}" for reason, n in gaps.most_common())
            if not gaps and any(line.get("reason") == "legacy_seed" for line in lines):
                # the earlier recorder (files up to 2026-11-25) did not detect lost messages
                print("gaps in the feed (continuity file): none marked. This file is from the earlier recorder, "
                      "which did not mark lost data: its book can be out of date without a sign")
            else:
                print(f"gaps in the feed (continuity file): {sum(gaps.values()):,}" + (f" ({told})" if told else ""))
        else:
            _no_continuity(path, has_book=depth > 0)
        bid, ask = book.best_bid(), book.best_ask()
        print(f"book at the end: best bid {_px(bid and bid[0])}, best ask {_px(ask and ask[0])}, "
              f"{len(book.bids):,} bid / {len(book.asks):,} ask levels")
        _gap_warning(book, "the end of the file")
        return _truncated(truncated)

    replay = orderlog.Replay(path)
    counts: Counter = Counter()
    statuses: Counter = Counter()
    kinds: Counter = Counter()
    first_block = None
    truncated = None
    system = 0
    try:
        for record in replay:
            kind_name = type(record).__name__
            counts[kind_name] += 1
            if kind_name == "Order":
                statuses[record.status] += 1  # type: ignore[union-attr]
            elif kind_name == "Trade":
                system += record.is_system_print  # type: ignore[union-attr]
                if replay.meta is not None and replay.meta.is_outcome:
                    kinds[replay.last_trade_kind.name.lower()] += 1
            elif kind_name == "Block" and first_block is None:
                first_block = record
    except TruncatedFileError as error:
        truncated = error
    _need_meta(replay, truncated)
    meta = replay.meta
    if meta is not None:
        market = names.parse_orderlog_name(path)
        # META of an outcome file holds HIP4:<id> (the title, cut short, in some earlier files): show the title
        coin = replay.outcome.title if replay.outcome is not None else meta.coin
        print(f"Order log: {coin}{f' ({market.market})' if market else ''}, day {meta.day}, starts from block {meta.start_block:,}")
    if replay.outcome is not None:
        info = replay.outcome
        print(f"HIP-4 outcome market {info.outcome}" + (f", question: {info.question}" if info.question else ""))
        print(f"  sides: {info.sides[0]} / {info.sides[1]}; prices are {info.sides[0]}'s, as shares of 1")
    print(f"{counts['SnapOrder']:,} orders resting at 00:00 UTC, {counts['Block']:,} blocks, "
          f"{counts['Order']:,} order events, {counts['Trade']:,} trades, {len(replay.accounts):,} accounts")
    if first_block is not None and replay.block is not None:
        print(f"blocks from {first_block.datetime:%Y-%m-%d %H:%M:%S.%f} to {replay.block.datetime:%Y-%m-%d %H:%M:%S.%f} UTC")
    if statuses:
        common = ", ".join(f"{orderlog.status_name(code)} {n:,}" for code, n in statuses.most_common(6))
        print(f"order events: {common}")
    if kinds:
        print("trades: " + ", ".join(f"{name.replace('_', ' ')} {n:,}" for name, n in sorted(kinds.items())))
    elif system:
        print(f"trades: {system:,} system prints among them")
    if replay.tracks_positions:
        held = sum(1 for p in replay.positions.values() if p.size)
        print(f"positions: {counts['Position']:,} at 00:00 UTC, {held:,} open at the end; "
              f"fills whose start position differs from the rebuilt one: {replay.position_mismatches:,}")
    book = replay.book
    print(f"book at the end: best bid {_px(book.best_bid())}, best ask {_px(book.best_ask())}, "
          f"{sum(1 for o in book.orders.values() if o.side == orderlog.BID):,} bid / "
          f"{sum(1 for o in book.orders.values() if o.side == orderlog.ASK):,} ask orders")
    return _truncated(truncated)


def _mb(size: int) -> str:
    """A size in MB of 1024 x 1024 bytes, the unit alphaquick.io uses."""
    return f"{size / 1024 ** 2:,.1f} MB"


def _continuity(path: str, given: Optional[str]):
    """The continuity file to read gaps from: the one given, or the one next to the data file."""
    if given:
        return given
    sibling = l2.continuity_path(path) if path.endswith(".bin.lz4") else None
    return sibling if sibling and os.path.isfile(sibling) else None


def _count(number: int, what: str) -> str:
    """``1 trade``, ``2 trades``."""
    return f"{number:,} {what}{'' if number == 1 else 's'}"


#: AlphaQuick's own recordings have a continuity file from this day on.
_FIRST_CONTINUITY_DAY = "20260731"


def _no_continuity(path: str, has_book: bool = True) -> None:
    if not has_book:
        print("trades only: such a file has no book and no continuity file")
        return
    parsed = names.parse_l2_name(path)
    if parsed is not None and parsed.day < _FIRST_CONTINUITY_DAY:
        print("no continuity file: AlphaQuick's own recordings have none before 31 July 2026, and their files do "
              "not mark lost data (Hyperliquid L2 History has one for every day: download it with the data file)")
        return
    sibling = os.path.basename(l2.continuity_path(path)) if path.endswith(".bin.lz4") else "<name>.continuity.jsonl"
    print(f"no continuity file ({sibling}) next to the file: gaps in the feed are not known. "
          "Download it with the data file, or pass --continuity PATH.")


def _gap_warning(book: l2.L2Book, moment: str) -> None:
    if book.known:
        return
    gap = book.gap
    since = f" since {ticks_to_datetime(gap.time):%Y-%m-%d %H:%M:%S.%f} UTC ({gap.reason})" if gap else ""
    print(f"warning: {moment} is inside a gap in the feed{since}: no depth was recorded from the gap "
          "until the next fresh book, so the levels above are the last ones before the gap, not the venue's book.")


def _truncated(error) -> int:
    if error is None:
        return 0
    print(f"warning: the file is cut short ({error}); the figures above cover what it holds, "
          "the book is as far as the file reaches. Download the file again for the whole day.")
    return 0


def cmd_book(args: argparse.Namespace) -> int:
    path = args.file
    kind = _kind_of(path)
    _no_wallets(kind, "alphaquick book")
    until = None
    if args.at:
        moment = parse_moment(args.at, _file_day(path, kind))
        until = datetime_to_ticks(moment)
        print(f"book at {moment:%Y-%m-%d %H:%M:%S.%f} UTC")
    else:
        print("book at the end of the file")
    if kind == "l2":
        book = l2.L2Book()
        truncated = None
        continuity = _continuity(path, args.continuity)
        if args.queue:
            print("(--queue lists the orders of an order-log file; an L2 file has price levels only)")
        try:
            l2.replay_into(book, l2.read_l2(path, continuity=continuity), until)
        except TruncatedFileError as error:
            truncated = error
        if truncated is not None and book.time is None:
            raise truncated  # cut before its first book update: there is no book to show
        if truncated is not None and book.time is not None:
            print(f"(the file ends at {ticks_to_datetime(book.time):%Y-%m-%d %H:%M:%S.%f} UTC: the book below is from there)")
        elif until is not None and book.at_end and book.time is not None and book.time < until:
            print(f"(the file's last book update is at {ticks_to_datetime(book.time):%Y-%m-%d %H:%M:%S.%f} UTC, before "
                  "the moment asked: the book below is as of then. In a whole file the book did not change again; "
                  "a preview or a file cut short does not show whether it did)")
        elif until is not None and book.time is None:
            first = next((e for e in l2.read_l2(path) if type(e) is l2.DepthUpdate), None)
            if first is not None:
                print(f"(the file's first book update is at {ticks_to_datetime(first.time):%Y-%m-%d %H:%M:%S.%f} UTC, after "
                      "the moment asked: the file holds no book for it)")
        bids, asks = book.depth(args.levels)
        _print_ladder([(p, s, None) for p, s in bids], [(p, s, None) for p, s in asks])
        if not book.consistent:
            print("(the book is in the middle of a transaction at this moment)")
        if continuity is None:
            # no update at all up to the end of the file: it holds trades only
            _no_continuity(path, has_book=not (book.at_end and book.time is None))
        _gap_warning(book, "the moment asked" if until is not None else "the end of the file")
        return _truncated(truncated)
    replay = orderlog.Replay(path)
    truncated = None
    try:
        replay.run(until)
    except TruncatedFileError as error:
        truncated = error
        _need_meta(replay, truncated)
        if replay.block is not None:
            print(f"(the file ends at block {replay.block.number:,}, {replay.block.datetime:%Y-%m-%d %H:%M:%S.%f} UTC: the book below is from there)")
    else:
        _need_meta(replay, None)
        if until is not None and replay.at_end and replay.block is not None and replay.block.time < until:
            print(f"(the file's last block is {replay.block.number:,}, at {replay.block.datetime:%Y-%m-%d %H:%M:%S.%f} UTC, "
                  "before the moment asked: the book below is as of then. In a whole file nothing happened to the "
                  "instrument after it; a preview or a file cut short does not show what did)")
        elif until is not None and replay.block is not None and replay.block.time > until:
            print(f"(the file starts from block {replay.block.number:,}, at {replay.block.datetime:%Y-%m-%d %H:%M:%S.%f} UTC, "
                  "after the moment asked: the book below is the one the file starts from)")
    book = replay.book
    _print_ladder(book.depth(orderlog.BID, args.levels), book.depth(orderlog.ASK, args.levels))
    if args.queue:
        outcome = replay.outcome
        for side, best in ((orderlog.BID, book.best_bid()), (orderlog.ASK, book.best_ask())):
            if best is None:
                continue
            print(f"\nqueue at the best {'bid' if side == orderlog.BID else 'ask'} {_px(best)}, front first:")
            labels = outcome.sides if outcome is not None else ("first side", "second side")
            for place, order in enumerate(book.queue(side, best)[: args.queue], 1):
                placed = ""
                if book.outcome:  # both books, the orders placed as sells first
                    second, as_side, as_price = orderlog.as_placed(order.side, order.price, order.flags)
                    placed = f"  {'sell' if as_side == orderlog.ASK else 'buy'} {labels[1] if second else labels[0]} {_px(as_price)}"
                print(f"  {place:>3}. {_sz(order.size):>14}{placed}  {replay.address(order.user_id)}  oid {order.oid}")
    return _truncated(truncated)



def cmd_positions(args: argparse.Namespace) -> int:
    path = args.file
    kind = _kind_of(path)
    _no_wallets(kind, "alphaquick positions")
    if kind != "orderlog":
        raise ValueError("positions are in the order log's perpetual files (PERPS, HIP3), not in L2 files")
    until = None
    if args.at:
        moment = parse_moment(args.at, _file_day(path, kind))
        until = datetime_to_ticks(moment)
    replay = orderlog.Replay(path)
    truncated = None
    try:
        replay.run(until)
    except TruncatedFileError as error:
        truncated = error
    _need_meta(replay, truncated)
    if not replay.tracks_positions:
        raise ValueError("positions are followed in perpetual files only (PERPS, HIP3); in a spot or HIP-4 file "
                         "a trade's start position is the account's token balance")
    when = f"{replay.block.datetime:%Y-%m-%d %H:%M:%S.%f} UTC" if replay.block else "the start"
    mid = replay.book.mid()
    held = [p for p in replay.positions.values() if p.size]
    longs = sum(1 for p in held if p.size > 0)
    print(f"positions at {when} (block {replay.block.number:,}): {len(held):,} open, {longs:,} long and "
          f"{len(held) - longs:,} short; mid {_px(mid)}" if replay.block else "no blocks")
    if replay.position_mismatches:
        print(f"warning: {replay.position_mismatches:,} fills started from a position other than the rebuilt one")
    if args.account:
        wanted = args.account.lower()
        chosen = [p for p in replay.positions.values() if replay.address(p.user_id) == wanted]
        if not chosen:
            print(f"{args.account}: no position and no fill up to then")
            return _truncated(truncated)
    else:
        chosen = sorted(held, key=lambda p: (-abs(p.size), p.user_id))[: args.top]
    print(f"{'side':<6} {'size':>16} {'entry':>14} {'unrealized':>16} {'realized today':>16}  account")
    for p in chosen:
        unrealized = None if mid is None else p.unrealized(mid)
        side = "long" if p.size > 0 else "short" if p.size < 0 else "flat"
        print(f"{side:<6} {_sz(abs(p.size)):>16} {_px(p.entry_price):>14} {_money(unrealized):>16} "
              f"{_money(p.realized):>16}  {replay.address(p.user_id)}")
    if mid is None:
        print("(no mid price: one side of the book is empty, so no unrealized PnL)")
    return _truncated(truncated)


def _money(value: Optional[int]) -> str:
    return "-" if value is None else f"{value / SCALE:,.2f}"


def _print_ladder(bids, asks) -> None:
    print(f"{'orders':>7} {'bid size':>16} {'bid':>14} | {'ask':<14} {'ask size':<16} {'orders':<7}".rstrip())
    for i in range(max(len(bids), len(asks))):
        left = right = ""
        if i < len(bids):
            price, size, count = bids[i]
            left = f"{'' if count is None else count:>7} {_sz(size):>16} {_px(price):>14}"
        else:
            left = " " * 39
        if i < len(asks):
            price, size, count = asks[i]
            right = f"{_px(price):<14} {_sz(size):<16} {'' if count is None else count:<7}"
        print(f"{left} | {right}".rstrip())


_L2_TYPES = frozenset({"depthupdate", "trade"})
_ORDERLOG_TYPES = frozenset({"meta", "outcome", "block", "user", "snaporder", "position", "order", "trade"})


def _record_json(record) -> dict:
    out = {"type": type(record).__name__.lower()}
    out.update(record._asdict())
    out["datetime"] = ticks_to_datetime(record.time).isoformat()
    return out


def cmd_dump(args: argparse.Namespace) -> int:
    path = args.file
    kind = _kind_of(path)
    if kind == "wallets":
        return _dump_lines(wallets.read(path), args.limit)
    as_l2 = kind == "l2" or args.l2
    wanted = {k.lower() for k in args.type} if args.type else None
    known = _L2_TYPES if as_l2 else _ORDERLOG_TYPES
    if wanted and not wanted <= known:
        unknown = ", ".join(sorted(wanted - known))
        hint = " (add --l2 for the aggregated L2 view of an order-log file)" if "depthupdate" in wanted else ""
        raise ValueError(f"--type {unknown}: this file has no such records{hint}; its types: {', '.join(sorted(known))}")
    reader = l2.read_l2(path) if as_l2 else orderlog.read_orderlog(path)
    shown = 0
    out = sys.stdout
    try:
        for record in reader:
            if wanted and type(record).__name__.lower() not in wanted:
                continue
            out.write(json.dumps(_record_json(record)) + "\n")
            shown += 1
            if args.limit and shown >= args.limit:
                break
    except BrokenPipeError:  # e.g. piped into head
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    return 0


def _dump_lines(rows, limit: int) -> int:
    try:
        for shown, row in enumerate(rows, 1):
            sys.stdout.write(json.dumps(row) + "\n")
            if limit and shown >= limit:
                break
    except BrokenPipeError:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    return 0


def cmd_to_parquet(args: argparse.Namespace) -> int:
    from . import frames

    path = args.file
    kind = _kind_of(path)
    _no_wallets(kind, "alphaquick to-parquet")
    folder = Path(args.output or ".")
    folder.mkdir(parents=True, exist_ok=True)
    stem = os.path.basename(path).removesuffix(".bin.lz4")
    written = []
    if kind == "l2":
        written.append(_save(frames.l2_trades(path, exact=args.exact), folder / f"{stem}.trades.parquet"))
        written.append(_save(frames.l2_quotes(path, exact=args.exact), folder / f"{stem}.quotes.parquet"))
    else:
        written.append(_save(frames.orderlog_trades(path, exact=args.exact), folder / f"{stem}.trades.parquet"))
        if args.orders:
            written.append(_save(frames.orderlog_orders(path, exact=args.exact, include_rejects=not args.no_rejects),
                                 folder / f"{stem}.orders.parquet"))
    for target, rows in written:
        print(f"{target}  ({rows:,} rows)")
    return 0


def _save(frame, target: Path):
    frame.to_parquet(target, index=False)
    return target, len(frame)


def cmd_samples(args: argparse.Namespace) -> int:
    if args.action == "fetch":
        if not args.name:
            print("which sample? alphaquick samples fetch NAME", file=sys.stderr)
            return 2
        print(samples.fetch(args.name, args.dir, quiet=False))
        return 0
    shown = [s for s in samples.SAMPLES.values() if not s.name.endswith(samples.CONTINUITY)]
    width = max(len(s.name) for s in shown)
    for sample in shown:
        print(f"{sample.name:<{width}}  {sample.size / 1024 ** 2:>8.1f} MB  {sample.description}")
    print(f"\nalphaquick samples fetch NAME   downloads one into {samples.cache_dir() / 'samples'}"
          "\n(sizes in MB of 1024 x 1024 bytes; an L2 sample comes with its small .continuity.jsonl file)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="alphaquick", description="Look into AlphaQuick market data files (.bin.lz4).")
    parser.add_argument("--version", action="version", version=f"alphaquick {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("info", help="what a file holds")
    p.add_argument("file")
    p.add_argument("--continuity", metavar="PATH", help="L2: the continuity file (default: the one next to FILE)")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("book", help="the book at a moment, or at the end of the file")
    p.add_argument("file")
    p.add_argument("--at", help="a UTC time on the file's day (12:00, 12:00:30.5) or a full date and time")
    p.add_argument("--levels", type=int, default=10, help="price levels each side (default 10)")
    p.add_argument("--queue", type=int, default=0, metavar="N", help="order log: also list the first N orders at each best price")
    p.add_argument("--continuity", metavar="PATH", help="L2: the continuity file (default: the one next to FILE)")
    p.set_defaults(func=cmd_book)

    p = sub.add_parser("positions", help="perpetual order-log files: the positions at a moment, or at the end")
    p.add_argument("file")
    p.add_argument("--at", help="a UTC time on the file's day (12:00, 12:00:30.5) or a full date and time")
    p.add_argument("--top", type=int, default=10, metavar="N", help="the N largest positions (default 10)")
    p.add_argument("--account", metavar="ADDRESS", help="one account's position instead")
    p.set_defaults(func=cmd_positions)

    p = sub.add_parser("dump", help="records as JSON lines")
    p.add_argument("file")
    p.add_argument("--limit", type=int, default=0, help="stop after N records")
    p.add_argument("--type", action="append", help="only these record types (repeatable): order, trade, block, user, snaporder, position, meta, outcome, depthupdate")
    p.add_argument("--l2", action="store_true", help="order log: read its aggregated L2 view instead")
    p.set_defaults(func=cmd_dump)

    p = sub.add_parser("to-parquet", help='trades (and quotes or order events) as Parquet; needs "alphaquick[pandas]"')
    p.add_argument("file")
    p.add_argument("-o", "--output", help="folder to write into (default: here)")
    p.add_argument("--orders", action="store_true", help="order log: also every order event")
    p.add_argument("--no-rejects", action="store_true", help="with --orders: leave rejected orders out")
    p.add_argument("--exact", action="store_true", help="keep prices and sizes as integers x10^8")
    p.set_defaults(func=cmd_to_parquet)

    p = sub.add_parser("samples", help="list the free sample files, or fetch one")
    p.add_argument("action", nargs="?", choices=["list", "fetch"], default="list")
    p.add_argument("name", nargs="?")
    p.add_argument("--dir", help="where to save (default: the cache)")
    p.set_defaults(func=cmd_samples)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (FormatError, ValueError, samples.SampleError, FileNotFoundError, ImportError) as error:
        print(f"alphaquick: {error}", file=sys.stderr)
        return 1
    except OverflowError as error:  # a time or a number no real record holds
        print(f"alphaquick: the file is damaged: a record holds a value out of range ({error})", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
