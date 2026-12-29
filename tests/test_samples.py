"""The real files: the free samples, checked against the numbers Order-Log Replay
and Depth Replay produce for them.

These run when the samples are already in the cache, or when
ALPHAQUICK_FETCH_SAMPLES=1 lets the tests download the small ones (about
34 MB: PURR/USDC, the Arsenal HIP-4 market, the wallet file and Hyperliquid
BTC L2 with its continuity file). The xyz:CL order log (470 MB) runs when it
is cached, or with ALPHAQUICK_FETCH_SAMPLES=all.

A sample that is not there is skipped, unless ALPHAQUICK_REQUIRE_SAMPLES says
it must run: ``1`` for the small ones (CI), ``all`` for every one. Then a
missing sample fails the test instead of passing it unrun.
"""

import collections
import os
from datetime import datetime, timezone

import pytest

import alphaquick as aq
from alphaquick import l2, orderlog as ol, samples

pytestmark = pytest.mark.samples

LARGE = {"orderlog-xyz-cl"}


def sample(name: str):
    entry = samples.SAMPLES[name]
    cached = samples.cache_dir() / "samples" / entry.relative_path
    allowed = os.environ.get("ALPHAQUICK_FETCH_SAMPLES", "")
    if not cached.exists() and not (allowed == "all" or (allowed == "1" and name not in LARGE)):
        how = "all" if name in LARGE else "1"
        required = os.environ.get("ALPHAQUICK_REQUIRE_SAMPLES", "")
        if required == "all" or (required == "1" and name not in LARGE):
            pytest.fail(f"sample {name} is required (ALPHAQUICK_REQUIRE_SAMPLES={required}) but not cached")
        pytest.skip(f"sample {name} not cached; set ALPHAQUICK_FETCH_SAMPLES={how} to download it")
    return samples.fetch(name)


def sides(book: ol.OrderBook):
    bids = sum(1 for o in book.orders.values() if o.side == ol.BID)
    return bids, len(book.orders) - bids


def test_the_samples_are_cached_under_their_folders():
    entry = samples.SAMPLES["orderlog-hip4"]
    assert entry.relative_path == "hyperliquid-orderlog/HIP4/" + entry.filename
    assert samples.SAMPLES["l2-btc-hyperliquid"].relative_path == "l2-depth-trades/BTC_HYPERLIQUID_20261127.bin.lz4"
    assert all(s.sha256 for s in samples.SAMPLES.values())  # the 3.2 GB BTC order log too


def test_spot_order_log_purr_usdc():
    path = sample("orderlog-purr")
    assert aq.names.parse_orderlog_name(path) == ("PURR/USDC", "spot", "20261124")
    replay = ol.Replay(path)
    blocks = crossed = 0
    counts: collections.Counter = collections.Counter()

    def is_crossed():
        bid, ask = replay.book.best_bid(), replay.book.best_ask()
        return bid is not None and ask is not None and bid >= ask

    for record in replay:
        kind = type(record).__name__
        counts[kind] += 1
        if kind == "Block":
            if blocks:
                crossed += is_crossed()  # the book at the end of the block before
            blocks += 1
    crossed += is_crossed()
    assert (counts["Block"], counts["Order"], counts["Trade"], counts["SnapOrder"]) == (155_638, 413_955, 3_599, 4_280)
    assert crossed == 0 and counts["Position"] == 0
    assert len(replay.accounts) == 1_147
    assert (replay.meta.coin, replay.meta.dex, replay.meta.is_outcome) == ("PURR/USDC", ol.DEX_SPOT, False)
    assert not replay.tracks_positions and replay.positions == {}  # spot: start positions are balances
    book = replay.book
    assert sides(book) == (540, 3_762)
    assert (book.best_bid(), book.best_ask()) == (6_785_200, 6_799_700)
    front = book.queue(ol.BID, book.best_bid())[0]
    assert (front.size, replay.address(front.user_id)) == (110_100_000_000, "0x399965e15d4e61ec3529cc98b7f7ebb93b733336")


def test_spot_book_at_a_moment_and_running_on():
    path = sample("orderlog-purr")
    moment = datetime(2026, 11, 24, 12, tzinfo=timezone.utc)
    replay = ol.Replay(path).run(until=aq.datetime_to_ticks(moment))
    assert replay.block.datetime <= moment
    assert replay._pending is not None and replay._pending.datetime > moment  # the next block
    assert 0 < len(replay.book) and replay.book.best_bid() < replay.book.best_ask()
    replay.run()
    whole = ol.Replay(path).run()
    assert {oid: o.size for oid, o in replay.book.orders.items()} == {oid: o.size for oid, o in whole.book.orders.items()}


def test_hip4_outcome_market_with_both_books():
    path = sample("orderlog-hip4")
    assert aq.names.parse_orderlog_name(path) == ("HIP4:1481", "outcome", "20261124")
    assert len(ol.Replay(path).run(until=0).book) == 102  # before the day: the day-start book
    replay = ol.Replay(path)
    records = list(replay._records())
    # Orders the exchange removed in a block without filling them (self-trade
    # prevention, cancels): a taker's sweep may pass them.
    removed = collections.defaultdict(set)
    for record in records:
        if type(record) is ol.Order and record.status in ol.REMOVING_STATUSES and record.status != ol.Status.FILLED:
            removed[record.time].add(record.oid)
    sweeps: collections.Counter = collections.Counter()
    counts: collections.Counter = collections.Counter()
    kinds: collections.Counter = collections.Counter()
    reported = None
    i = 0
    while i < len(records):  # look at the book before each taker order's fills
        record = records[i]
        group = [record]
        if type(record) is ol.Trade and not record.is_system_print and record.flags & ol.TRADE_MAKER_OID:
            while (i + len(group) < len(records) and type(records[i + len(group)]) is ol.Trade
                   and records[i + len(group)].taker_oid == record.taker_oid and records[i + len(group)].time == record.time):
                group.append(records[i + len(group)])
            filled = {t.maker_oid for t in group}
            skipped = 0  # orders ahead of a filled maker that the sweep passed
            for t in group:
                maker = replay.book.orders[t.maker_oid]
                for other in replay.book.queue(maker.side, maker.price):
                    if other is maker:
                        break
                    skipped += (other.oid not in filled and other.size > 0 and other.oid not in removed[record.time]
                                and other.oid < record.taker_oid)  # placed later in the block than the taker: not there yet
            sweeps["front" if skipped == 0 else "behind"] += 1
            if reported is None:  # the day's first trade: buys of No at 0.86824 against the 0.13176 bid
                reported = (replay.book.queue_position(614494184900), replay.book.queue_position(614491683517))
        for r in group:
            counts[type(r).__name__] += 1
            replay._step(r)
            if type(r) is ol.Trade:
                kinds[replay.last_trade_kind.name] += 1
        i += len(group)
    assert (counts["SnapOrder"], counts["Block"], counts["Order"], counts["Trade"]) == (102, 15_106, 22_462, 1_748)
    assert kinds == {"FIRST_BOOK": 127, "SECOND_BOOK": 209, "MINT": 669, "MERGE": 733, "SYSTEM": 10}
    assert sweeps == EXPECTED_SWEEPS  # the filled makers are the front of the exchange's queue
    # The No sell filled first is at the front; the Yes buy placed before it is behind all three No sells.
    assert reported == ((0, 0), (3, 637 * 100_000_000))
    assert len(replay.accounts) == 84
    meta, info = replay.meta, replay.outcome
    assert (meta.coin, meta.dex, meta.asset, meta.is_outcome) == ("HIP4:1481", ol.DEX_SPOT, 65535, True)
    assert (info.outcome, info.question_id, info.sides) == (1481, 199, ("Yes", "No"))
    assert info.title == "2026/2027 UEFA Champions League winner — Arsenal"
    assert not replay.tracks_positions
    book = replay.book
    assert sides(book) == (42, 34)
    assert (book.best_bid(), book.best_ask()) == (14_827_000, 14_842_000)
    second = sum(1 for o in book.orders.values() if o.flags & ol.ORDER_SECOND_SIDE)
    assert 0 < second < len(book.orders)


def test_perpetual_positions_xyz_cl():
    path = sample("orderlog-xyz-cl")
    replay = ol.Replay(path)
    counts: collections.Counter = collections.Counter()
    for record in replay:
        counts[type(record).__name__] += 1
    assert (counts["Block"], counts["Order"], counts["Trade"], counts["Position"]) == (947_257, 21_711_000, 36_966, 2_166)
    assert len(replay.accounts) == 3_058
    assert (replay.book.best_bid(), replay.book.best_ask()) == (8_164_100_000, 8_164_500_000)
    assert replay.tracks_positions and replay.position_mismatches == 0  # every fill's start position agrees
    held = sorted((p for p in replay.positions.values() if p.size), key=lambda p: -abs(p.size))
    assert len(held) == 2_188
    largest = held[0]
    assert (largest.size, largest.entry_price // 10_000, replay.address(largest.user_id)) == (
        -12_000_000_800_000, 928_074, "0xebe126adabe1a8f08d3ce53b45e7cc994ca14070")
    assert sum(p.size for p in replay.positions.values()) == 0  # every long has a short


def test_the_wallet_file_sample():
    from alphaquick import fees, wallets
    path = sample("orderlog-wallets")
    header = wallets.meta(path)
    assert header["date"] == 20261124 and "sample" in header
    lines = list(wallets.read(path))
    assert len(lines) == 53_004
    assert [w["a"] for w in lines] == sorted(w["a"] for w in lines)
    with_rates = [w for w in lines if "fee_rates" in w]
    assert with_rates and all(fees.FeeModel.of(w).source == "wallet" for w in with_rates)


def test_l2_whole_day_with_its_gaps():
    path = sample("l2-btc-hyperliquid")
    lines = l2.read_continuity(sample("l2-btc-hyperliquid-continuity"))
    kinds = collections.Counter(line["kind"] for line in lines)
    book = aq.L2Book()
    depth = trades = gaps = clears = inside = 0
    for event in aq.read_l2(path, continuity="auto"):
        kind = type(event)
        if kind is l2.Trade:
            trades += 1
        elif kind is l2.Gap:
            gaps += 1
            book.apply_gap(event)
        else:
            depth += 1
            if event.clears_book:
                clears += 1
            elif not book.known:
                inside += 1  # a depth update inside a gap: the recorder writes none
            book.apply(event)
    assert gaps == kinds["gap"] > 0 and clears == kinds["seed"]
    assert inside == 0 and book.known
    assert (depth, trades) == EXPECTED_L2
    assert book.best_bid() < book.best_ask()
    assert lines[0]["kind"] == "seed" and lines[0]["reason"] in ("day_roll", "snapshot")


EXPECTED_SWEEPS = {"front": 1_358}  # every sweep took the front of the queue at its price
EXPECTED_L2 = (410_373, 405_040)


def test_every_l2_sample_has_its_continuity_file():
    for name, entry in samples.SAMPLES.items():
        if entry.filename.endswith(".bin.lz4") and entry.path.startswith("/api/data/samples/l2-depth-trades/"):
            companion = samples.SAMPLES[name + samples.CONTINUITY]
            assert companion.filename == l2.continuity_path(entry.filename)
            assert companion.relative_path == l2.continuity_path(entry.relative_path)


def test_fetch_brings_the_continuity_file_and_leaves_it_readable(tmp_path, monkeypatch, capsys):
    import hashlib
    import io
    import stat

    data, lines = b"\x00" * 10, b'{"kind":"seed"}\n'
    fake = {
        "l2-x": samples.Sample("l2-x", "/api/data/samples/l2-depth-trades/X_OKX_20261127.bin.lz4", "X_OKX_20261127.bin.lz4",
                               len(data), hashlib.sha256(data).hexdigest(), "test"),
        "l2-x-continuity": samples.Sample("l2-x-continuity", "/api/data/samples/l2-depth-trades/X_OKX_20261127.continuity.jsonl",
                                          "X_OKX_20261127.continuity.jsonl", len(lines), hashlib.sha256(lines).hexdigest(), "test"),
    }
    served = []

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.close()

    def urlopen(request, timeout):
        served.append(request.full_url)
        return Response(lines if request.full_url.endswith(".jsonl") else data)

    monkeypatch.setattr(samples, "SAMPLES", fake)
    monkeypatch.setattr(samples.urllib.request, "urlopen", urlopen)
    path = samples.fetch("l2-x", tmp_path)
    assert path == tmp_path / "l2-depth-trades" / "X_OKX_20261127.bin.lz4"
    assert (tmp_path / "l2-depth-trades" / "X_OKX_20261127.continuity.jsonl").read_bytes() == lines
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    assert len(served) == 2
    samples.fetch("l2-x", tmp_path)  # both cached: nothing is downloaded again
    assert len(served) == 2
    samples.fetch("l2-x", tmp_path / "other", sidecar=False)
    assert not (tmp_path / "other" / "l2-depth-trades" / "X_OKX_20261127.continuity.jsonl").exists()
    # The command prints the path alone on standard output, for path=$(alphaquick samples fetch NAME);
    # the progress lines go to standard error.
    from alphaquick import cli
    capsys.readouterr()
    assert cli.main(["samples", "fetch", "l2-x", "--dir", str(tmp_path / "cli")]) == 0
    printed = capsys.readouterr()
    assert printed.out == str(tmp_path / "cli" / "l2-depth-trades" / "X_OKX_20261127.bin.lz4") + "\n"
    assert printed.err.count("downloading ") == 2
