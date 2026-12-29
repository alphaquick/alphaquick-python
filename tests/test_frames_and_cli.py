import json
import struct

import pytest

import alphaquick as aq
from alphaquick import cli, l2, orderlog as ol

from build import P, T0, block, container, depth, header, l2_trade, meta, order, outcome, snap, trade, user
from test_l2 import G, GAPPED_LINES, S2, TR2, gapped
from test_orderlog import B1, OUTCOME_TEXT, capture, outcome_capture

pd = pytest.importorskip("pandas")
frames = pytest.importorskip("alphaquick.frames")


@pytest.fixture
def l2_file(tmp_path):
    path = tmp_path / "BTC_HYPERLIQUID_20261023.bin.lz4"
    path.write_bytes(container(
        depth(T0, 100.0, 1.0, l2.BUY | l2.CLEAR),
        depth(T0 + 10, 101.0, 2.0, l2.SELL | l2.END_OF_TRANSACTION)
        + l2_trade(T0 + 20, 100.5, 0.25, l2.SIDE_SELL, 5)
        + depth(T0 + 30, 100.0, 0.0, l2.BUY)
        + depth(T0 + 40, 99.5, 3.0, l2.BUY | l2.END_OF_TRANSACTION),
    ))
    return path


@pytest.fixture
def orderlog_file(tmp_path):
    path = tmp_path / "xyz_CL_HLC_20261023.bin.lz4"
    path.write_bytes(capture().getvalue())
    return path


@pytest.fixture
def outcome_file(tmp_path):
    path = tmp_path / "HIP4_3600_Fed-decision_HLC_20261023.bin.lz4"
    path.write_bytes(outcome_capture().getvalue())
    return path


def test_l2_frames(l2_file):
    trades = frames.l2_trades(l2_file)
    assert list(trades.columns) == ["time", "price", "volume", "side", "trade_id"]
    assert trades.iloc[0][["price", "volume", "side", "trade_id"]].tolist() == [100.5, 0.25, "sell", 5]
    assert str(trades["time"].dt.tz) == "UTC"
    quotes = frames.l2_quotes(l2_file)
    assert quotes[["bid", "ask"]].values.tolist() == [[100.0, 101.0], [99.5, 101.0]]
    exact = frames.l2_quotes(l2_file, exact=True)
    assert exact["bid"].tolist() == [10_000_000_000, 9_950_000_000]


def test_orderlog_frames(orderlog_file, outcome_file):
    trades = frames.orderlog_trades(orderlog_file)
    assert "kind" not in trades.columns
    first = trades.iloc[0]
    assert first[["block", "price", "size", "taker_side", "maker", "taker_oid"]].tolist() == [500, 100.0, 0.5, "sell", "0x" + "aa" * 20, 99]
    assert pd.isna(trades.iloc[1].taker_oid)  # the second trade names no taker order
    assert str(trades["maker_oid"].dtype) == "Int64"
    orders = frames.orderlog_orders(orderlog_file)
    assert "badAloPxRejected" in orders["status"].tolist()
    assert "badAloPxRejected" not in frames.orderlog_orders(orderlog_file, include_rejects=False)["status"].tolist()
    assert orders.iloc[1][["tif", "order_type"]].tolist() == ["NONE", "STOP_MARKET"]
    kinds = frames.orderlog_trades(outcome_file)["kind"].tolist()
    assert kinds == ["first_book", "mint", "merge", "second_book", "unknown", "system", "first_book"]
    replay = aq.Replay(orderlog_file).run(until=B1)
    book = frames.book_frame(replay.book, replay.accounts)
    assert book[["side", "price", "queue"]].values.tolist() == [["bid", 100.0, 0], ["bid", 100.0, 1], ["ask", 101.0, 0]]


def test_cli_info_book_dump(l2_file, orderlog_file, outcome_file, capsys):
    assert cli.main(["info", str(orderlog_file)]) == 0
    out = capsys.readouterr().out
    assert "Order log: xyz:CL (xyz), day 20261023" in out
    assert "3 orders resting at 00:00 UTC, 3 blocks, 8 order events, 2 trades, 2 accounts" in out
    assert "best bid 100, best ask 101" in out
    assert cli.main(["info", str(outcome_file)]) == 0
    out = capsys.readouterr().out
    assert "HIP-4 outcome market 3600" in out and "mint 1" in out and "unknown 1" in out and "system 1" in out
    assert "Order log: Fed decision \u2014 No change (outcome)" in out  # the full title, not META's
    assert cli.main(["info", str(l2_file)]) == 0
    assert "BTC on HYPERLIQUID" in capsys.readouterr().out
    assert cli.main(["book", str(orderlog_file), "--at", "00:00:00.1", "--queue", "5"]) == 0
    out = capsys.readouterr().out
    assert "book at 2026-10-23 00:00:00.100000 UTC" in out and "queue at the best bid 100" in out
    assert cli.main(["book", str(l2_file), "--levels", "1"]) == 0
    assert "99.5" in capsys.readouterr().out
    assert cli.main(["dump", str(orderlog_file), "--type", "trade", "--limit", "1"]) == 0
    line = json.loads(capsys.readouterr().out.strip())
    assert line["type"] == "trade" and line["maker_oid"] == 10 and line["datetime"].startswith("2026-10-23T00:00:00.1")


def test_cli_to_parquet_and_errors(l2_file, orderlog_file, tmp_path, capsys):
    pytest.importorskip("pyarrow")
    out_dir = tmp_path / "out"
    assert cli.main(["to-parquet", str(orderlog_file), "-o", str(out_dir), "--orders"]) == 0
    assert sorted(p.name for p in out_dir.iterdir()) == ["xyz_CL_HLC_20261023.orders.parquet", "xyz_CL_HLC_20261023.trades.parquet"]
    assert len(pd.read_parquet(out_dir / "xyz_CL_HLC_20261023.trades.parquet")) == 2
    assert cli.main(["to-parquet", str(l2_file), "-o", str(out_dir)]) == 0
    assert (out_dir / "BTC_HYPERLIQUID_20261023.quotes.parquet").exists()
    broken = tmp_path / "broken.bin.lz4"
    broken.write_bytes(container(depth(T0, 1.0, 1.0, 1))[:-3])
    assert cli.main(["info", str(broken)]) == 1
    assert "alphaquick:" in capsys.readouterr().err
    assert cli.main(["book", str(l2_file), "--at", "nonsense"]) == 1
    # Cut inside its second frame: what the file holds is still reported, with a warning.
    whole = container(depth(T0, 1.0, 1.0, 1), depth(T0 + 1, 2.0, 1.0, 1) * 40)
    assert cli.main(["info", str(tmp_path / "missing.bin.lz4")]) == 1
    capsys.readouterr()
    l2_cut = tmp_path / "ETH_HYPERLIQUID_20261023.bin.lz4"
    l2_cut.write_bytes(whole[:-5])
    assert cli.main(["info", str(l2_cut)]) == 0
    out = capsys.readouterr().out
    assert "1 depth update, 0 seeds" in out and "warning: the file is cut short" in out


def test_parse_moment():
    from datetime import date, datetime, timezone
    day = date(2026, 11, 1)
    assert cli.parse_moment("9:05", day) == datetime(2026, 11, 1, 9, 5, tzinfo=timezone.utc)
    assert cli.parse_moment("12:00:30.5", day) == datetime(2026, 11, 1, 12, 0, 30, 500_000, tzinfo=timezone.utc)
    assert cli.parse_moment("2026-11-02T01:00Z", None) == datetime(2026, 11, 2, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        cli.parse_moment("12:00", None)


def test_detect(l2_file, orderlog_file, tmp_path):
    assert aq.detect(l2_file) == "l2" and aq.detect(orderlog_file) == "orderlog"
    empty = tmp_path / "empty.bin.lz4"
    empty.write_bytes(b"")
    assert aq.detect(empty) is None
    assert ol.KIND_META == 16


# -- 0.2.0 ---------------------------------------------------------------------


@pytest.fixture
def gapped_file(tmp_path):
    path = tmp_path / "SYM_EX_20261023.bin.lz4"
    path.write_bytes(gapped())
    (tmp_path / "SYM_EX_20261023.continuity.jsonl").write_text("".join(json.dumps(x) + "\n" for x in GAPPED_LINES))
    return path


def test_l2_quotes_do_not_carry_a_book_through_a_gap(gapped_file):
    quotes = frames.l2_quotes(gapped_file)
    assert quotes["time"].is_monotonic_increasing
    values = quotes[["bid", "ask"]].values.tolist()
    assert values[:2] == [[100.0, 101.0], [100.5, 101.0]] and values[3] == [99.0, 99.5]
    assert pd.isna(values[2][0]) and pd.isna(values[2][1])  # the gap: no quote from here
    assert quotes["time"].iloc[2] == pd.Timestamp(aq.ticks_to_datetime(G))
    exact = frames.l2_quotes(gapped_file, exact=True)
    assert str(exact["bid"].dtype) == "Int64" and exact["bid"].isna().tolist() == [False, False, True, False]
    assert exact["bid"].iloc[0] == 100 * P
    plain = frames.l2_quotes(gapped_file, continuity=None)  # gaps not read: the old rows only
    assert len(plain) == 3 and not plain["bid"].isna().any()
    # a size too large for a float stays exact
    big = gapped_file.parent / "BIG_EX_20261023.bin.lz4"
    huge = header(0, 29, T0) + struct.pack("<qqB", P, 100_000_000_000_000_001, l2.BUY | l2.CLEAR)  # 1e9 + 1e-8
    big.write_bytes(container(huge + depth(T0, 2.0, 1.0, l2.SELL | l2.END_OF_TRANSACTION)))
    assert frames.l2_quotes(big, exact=True)["bid_size"].iloc[0] == 100_000_000_000_000_001


def test_l2_quotes_one_sided(tmp_path, gapped_file):
    """A side that empties: no row by default; a row with that side missing with one_sided=True."""
    second = 10_000_000
    path = tmp_path / "X_EX_20261023.bin.lz4"
    path.write_bytes(container(
        depth(T0, 100.0, 1.0, l2.BUY | l2.CLEAR)
        + depth(T0, 101.0, 1.0, l2.SELL | l2.END_OF_TRANSACTION)
        + depth(T0 + 15 * second // 10, 101.0, 0.0, l2.SELL | l2.END_OF_TRANSACTION)  # the only ask goes
        + l2_trade(T0 + 25 * second // 10, 100.0, 0.5, l2.SIDE_SELL, 1)
        + depth(T0 + 35 * second // 10, 102.0, 1.0, l2.SELL | l2.END_OF_TRANSACTION)
        + depth(T0 + 45 * second // 10, 100.0, 0.0, l2.BUY)  # the book empties
        + depth(T0 + 45 * second // 10, 102.0, 0.0, l2.SELL | l2.END_OF_TRANSACTION)
    ))
    two = frames.l2_quotes(path)
    assert list(two.columns) == ["time", "bid", "bid_size", "ask", "ask_size"]  # as before 0.3.3
    assert two[["bid", "ask"]].values.tolist() == [[100.0, 101.0], [100.0, 102.0]]
    one = frames.l2_quotes(path, one_sided=True)
    assert list(one.columns) == ["time", "bid", "bid_size", "ask", "ask_size", "known"]
    assert one["known"].tolist() == [True] * 4
    values = one[["bid", "bid_size", "ask", "ask_size"]]
    assert values.astype(object).where(values.notna(), None).values.tolist() == [
        [100.0, 1.0, 101.0, 1.0], [100.0, 1.0, None, None], [100.0, 1.0, 102.0, 1.0], [None, None, None, None]]
    assert one["time"].iloc[1] == pd.Timestamp(aq.ticks_to_datetime(T0 + 15 * second // 10))
    exact = frames.l2_quotes(path, exact=True, one_sided=True)
    assert exact["ask"].isna().tolist() == [False, True, False, True] and exact["bid"].iloc[1] == 100 * P
    # carried forward: at 2.9 s the ask is gone and the bid stays, at 3.9 s the ask is 102
    at = pd.DataFrame({"time": [pd.Timestamp(aq.ticks_to_datetime(T0 + t * second // 10)) for t in (29, 39)]})
    at["time"] = at["time"].astype(one["time"].dtype)
    asof = pd.merge_asof(at, one, on="time")
    assert pd.isna(asof["ask"].iloc[0]) and asof["bid"].iloc[0] == 100.0 and asof["ask"].iloc[1] == 102.0
    # a gap is a row with known False; on a book that never empties a side the rows are the default ones
    gapped = frames.l2_quotes(gapped_file, one_sided=True)
    assert gapped["known"].tolist() == [True, True, False, True]
    assert gapped.drop(columns="known").equals(frames.l2_quotes(gapped_file))


def test_a_moment_after_the_file_ends(l2_file, orderlog_file, capsys):
    """book_at and Replay.run(until) say when the file ran out before the moment (a preview cut, say)."""
    from test_orderlog import B1, B3
    late = T0 + 12 * 3600 * 10_000_000
    inside = l2.book_at(l2_file, T0 + 15)
    assert not inside.at_end and inside.time == T0 + 10
    after = l2.book_at(l2_file, late)
    assert after.at_end and after.time == T0 + 40
    assert l2.replay_into(l2.L2Book(), l2.read_l2(l2_file)).at_end  # no until: read to the end
    replay = aq.Replay(orderlog_file)
    assert not replay.at_end
    replay.run(until=B1)
    assert not replay.at_end and replay.block.number == 500
    replay.run(until=late)
    assert replay.at_end and replay.block.number == 502 and replay.block.time == B3
    assert aq.Replay(orderlog_file).run().at_end
    assert cli.main(["book", str(l2_file), "--at", "12:00"]) == 0
    out = capsys.readouterr().out
    assert "the file's last book update is at 2026-10-23 00:00:00.000004 UTC, before the moment asked" in out
    assert cli.main(["book", str(orderlog_file), "--at", "12:00"]) == 0
    assert "the file's last block is 502, at 2026-10-23 00:00:00.300000 UTC, before the moment asked" in capsys.readouterr().out
    for path, moment in ((l2_file, "00:00:00.000001"), (orderlog_file, "00:00:00.1")):
        assert cli.main(["book", str(path), "--at", moment]) == 0
        assert "before the moment asked" not in capsys.readouterr().out


def test_a_moment_before_the_file_starts(l2_file, orderlog_file, capsys):
    # L2: no book update yet at the moment asked; the empty ladder comes with the reason.
    assert cli.main(["book", str(l2_file), "--at", "2026-10-22T12:00"]) == 0
    out = capsys.readouterr().out
    assert "the file's first book update is at 2026-10-23 00:00:00.000000 UTC, after the moment asked" in out
    # Order log: the first block is always read, and the label says the book is the file's first, not the moment's.
    assert cli.main(["book", str(orderlog_file), "--at", "2026-10-22T12:00"]) == 0
    out = capsys.readouterr().out
    assert "the file starts from block 500" in out and "after the moment asked" in out
    for path in (l2_file, orderlog_file):  # a moment the file covers: no such note
        assert cli.main(["book", str(path), "--at", "00:00:00.15"]) == 0
        out = capsys.readouterr().out
        assert "after the moment asked" not in out


def test_cli_warns_inside_a_gap(gapped_file, capsys):
    moment = aq.ticks_to_datetime(TR2).strftime("%H:%M:%S.%f")
    assert cli.main(["book", str(gapped_file), "--at", moment]) == 0
    out = capsys.readouterr().out
    assert "warning: the moment asked is inside a gap in the feed since 2026-10-23" in out and "(sequence)" in out
    assert cli.main(["book", str(gapped_file), "--at", aq.ticks_to_datetime(S2).strftime("%H:%M:%S.%f")]) == 0
    assert "warning" not in capsys.readouterr().out
    assert cli.main(["book", str(gapped_file), "--at", moment, "--continuity", str(gapped_file) + ".none"]) == 1
    assert "alphaquick:" in capsys.readouterr().err
    assert cli.main(["info", str(gapped_file)]) == 0
    out = capsys.readouterr().out
    assert "gaps in the feed (continuity file): 1 (sequence 1)" in out and "warning" not in out


def test_orderlog_frames_v2(tmp_path):
    path = tmp_path / "HMSTR_HLC_20261023.bin.lz4"
    system = ol.TRADE_MAKER_OID | (ol.TRADE_SYSTEM_PRINT << ol.TRADE_DIRECTION_SHIFT)
    path.write_bytes(container(
        meta("HMSTR") + user(1, 0xAA) + user(2, 0xBB) + snap(10, ol.BID, 1.0, 5.0, 1),
        block(500, B1)
        + order(ol.Status.PERP_MAX_POSITION_REJECTED, 20, ol.BID, 1.2, 1.0, 2, time=B1)
        + order(ol.Status.PRIORITY_ALO_REDUCE_ONLY_REJECTED, 21, ol.ASK, 0.8, 1.0, 2, tif=ol.Tif.ALO, time=B1)
        + trade(ol.ASK, 1.0, 1.0, 10, 0, 1, 2, flags=ol.TRADE_MAKER_OID, time=B1)
        + trade(ol.ASK, 1.0, 2.0, 77, 0, 2, 1, flags=system, time=B1)
        + order(ol.Status.DELISTED_CANCELED, 10, ol.BID, 1.0, 4.0, 1, time=B1),
    ))
    trades = frames.orderlog_trades(path)
    assert trades["system_print"].tolist() == [False, True] and trades["system_print"].dtype == bool
    assert trades.loc[~trades.system_print, "size"].sum() == 1.0
    orders = frames.orderlog_orders(path, include_rejects=False)
    assert orders["status"].tolist() == ["delistedCanceled"]
    assert len(frames.orderlog_orders(path)) == 3


def test_outcome_book_frame_and_cli_queues(tmp_path, capsys):
    path = tmp_path / "HIP4_3600_HLC_20261023.bin.lz4"
    path.write_bytes(container(
        meta("HIP4:3600", flags=ol.META_OUTCOME) + outcome(OUTCOME_TEXT) + user(1, 1) + user(2, 2),
        block(1, B1)
        + order(ol.Status.OPEN, 1, ol.BID, 0.60, 5, 1, time=B1)
        + order(ol.Status.OPEN, 2, ol.BID, 0.60, 7, 2, flags=ol.ORDER_SECOND_SIDE, time=B1)
        + order(ol.Status.OPEN, 3, ol.BID, 0.60, 1, 1, time=B1)
        + order(ol.Status.OPEN, 4, ol.ASK, 0.61, 1, 1, time=B1),
    ))
    replay = aq.Replay(path).run()
    book = frames.book_frame(replay.book, replay.accounts)
    # One queue per price across both books: the No sell (placed after 1) is ahead of the Yes buys.
    assert book[["oid", "queue", "second_side"]].values.tolist() == [[2, 0, True], [1, 1, False], [3, 2, False], [4, 0, False]]
    assert cli.main(["book", str(path), "--queue", "5"]) == 0
    out = capsys.readouterr().out
    bid = out.split("queue at the best bid 0.6, front first:")[1].split("queue at the best ask")[0]
    assert bid.index("sell No 0.4") < bid.index("buy Yes 0.6")
    assert bid.count("buy Yes 0.6") == 2 and "queue at the best ask 0.61, front first:" in out
    assert cli.main(["info", str(path)]) == 0
    assert "Order log: Fed decision — No change (outcome)" in capsys.readouterr().out


def test_record_frames_read_without_a_book_and_match_a_replay(orderlog_file, outcome_file):
    # orderlog_trades and orderlog_orders keep no book (but for an outcome file's trade
    # kinds); their rows must be what a full Replay gives.
    for path in (orderlog_file, outcome_file):
        replay = aq.Replay(path)
        expected = [(replay.block.number, replay.address(r.maker_user_id), replay.address(r.taker_user_id))
                    for r in replay if type(r) is ol.Trade]
        trades = frames.orderlog_trades(path)
        assert list(zip(trades["block"], trades["maker"], trades["taker"])) == expected
        replay = aq.Replay(path)
        expected = [(replay.block.number, replay.address(r.user_id), r.oid) for r in replay if type(r) is ol.Order]
        orders = frames.orderlog_orders(path)
        assert list(zip(orders["block"], orders["account"], orders["oid"])) == expected


def test_cli_at_takes_an_offset_and_says_what_is_wrong(l2_file, capsys):
    from datetime import date, datetime, timezone
    noon = datetime(2026, 10, 23, 12, tzinfo=timezone.utc)
    assert cli.parse_moment("12:00", date(2026, 10, 23)) == noon
    assert cli.parse_moment("2026-10-23T12:00", None) == cli.parse_moment("2026-10-23T12:00Z", None) == noon
    moment = cli.parse_moment("2026-10-23T13:00+01:00", None)  # an offset: the same moment, in UTC
    assert moment == noon and moment.utcoffset().total_seconds() == 0
    assert cli.main(["book", str(l2_file), "--at", "2026-10-23T01:00:00.000001+01:00"]) == 0
    assert "book at 2026-10-23 00:00:00.000001 UTC" in capsys.readouterr().out
    for wrong in ("noon", "25:00", "12:61", "2026-13-01T00:00"):
        assert cli.main(["book", str(l2_file), "--at", wrong]) == 1
        err = capsys.readouterr().err
        assert f"--at {wrong!r} is not a time" in err and "isoformat" not in err


def test_cli_tells_a_file_without_a_book_and_one_from_before_gaps_were_marked(tmp_path, capsys):
    trades_only = tmp_path / "xyz_IBM_HYPERLIQUID_20260901.bin.lz4"
    trades_only.write_bytes(container(l2_trade(T0, 100.5, 0.25, l2.SIDE_SELL, 1)))
    for command in (["info", str(trades_only)], ["book", str(trades_only)]):
        assert cli.main(command) == 0
        out = capsys.readouterr().out
        assert "trades only: such a file has no book and no continuity file" in out and "Download it" not in out
    assert "0 depth updates, 0 seeds (fresh copies of the book), 1 trade\n" in (cli.main(["info", str(trades_only)]), capsys.readouterr().out)[1]
    book = container(depth(T0, 100.0, 1.0, l2.BUY | l2.END_OF_TRANSACTION))
    early = tmp_path / "HANA-USDT-SWAP_BYBIT_20260526.bin.lz4"  # before 31 July 2026: no continuity file exists
    early.write_bytes(book)
    assert cli.main(["info", str(early)]) == 0
    out = capsys.readouterr().out
    assert "have none before 31 July 2026" in out and "next to the file" not in out
    legacy = tmp_path / "KRW-BTC_UPBIT_20260807.bin.lz4"  # the earlier recorder: seeds, and no gap even where data is lost
    legacy.write_bytes(book)
    (tmp_path / "KRW-BTC_UPBIT_20260807.continuity.jsonl").write_text(
        '{"kind":"seed","reason":"legacy_seed","ordinal":1,"received_at_ms":1}\n')
    assert cli.main(["info", str(legacy)]) == 0
    out = capsys.readouterr().out
    assert "gaps in the feed (continuity file): none marked" in out and "continuity file): 0" not in out


def test_cli_says_when_an_l2_file_has_no_continuity_file(l2_file, capsys):
    assert cli.main(["info", str(l2_file)]) == 0
    assert "no continuity file (BTC_HYPERLIQUID_20261023.continuity.jsonl) next to the file" in capsys.readouterr().out
    assert cli.main(["book", str(l2_file), "--queue", "3"]) == 0
    out = capsys.readouterr().out
    assert "an L2 file has price levels only" in out and "gaps in the feed are not known" in out
    (l2_file.parent / "BTC_HYPERLIQUID_20261023.continuity.jsonl").write_text(
        '{"kind":"seed","reason":"day_roll","ordinal":1,"received_at_ms":1}\n')
    assert cli.main(["info", str(l2_file)]) == 0
    out = capsys.readouterr().out
    assert "gaps in the feed (continuity file): 0" in out and "no continuity file" not in out


def test_cli_dump_refuses_a_type_the_file_does_not_have(l2_file, orderlog_file, capsys):
    assert cli.main(["dump", str(orderlog_file), "--type", "trades"]) == 1
    err = capsys.readouterr().err
    assert "--type trades" in err and "snaporder" in err
    assert cli.main(["dump", str(orderlog_file), "--type", "depthupdate"]) == 1
    assert "--l2" in capsys.readouterr().err
    assert cli.main(["dump", str(orderlog_file), "--l2", "--type", "DepthUpdate", "--limit", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["type"] == "depthupdate"
    assert cli.main(["dump", str(l2_file), "--type", "order"]) == 1
    capsys.readouterr()
