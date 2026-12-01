"""Files that are not what they are taken for: a length no writer produces, an
L2 file read as an order log, a file with no record, a continuity file given
as data, a replay read on after it failed. Each is refused with a reason,
never read as an empty or a complete file."""

import io
import json
import struct
import tracemalloc

import lz4.block
import lz4.frame
import pytest

import alphaquick as aq
from alphaquick import cli, l2, orderlog as ol, samples, wallets
from alphaquick._container import MAX_BLOCK, decode_frame

from build import T0, block, container, depth, header, l2_trade, meta, order, user
from test_orderlog import capture


def peak_of(read) -> int:
    tracemalloc.start()
    try:
        with pytest.raises(aq.FormatError):
            read()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_a_length_no_writer_produces_is_refused_before_memory_is_taken(tmp_path):
    # Nine bytes that state a frame of a gigabyte: read from a real file, where
    # asking for the frame would reserve all of it.
    huge = tmp_path / "huge.bin.lz4"
    huge.write_bytes(struct.pack("<ii", 65536, 1 << 30) + b"\x00")
    for read in (lambda: list(aq.iter_blocks(huge)), lambda: list(aq.read_l2(huge)),
                 lambda: list(aq.read_orderlog(huge)), lambda: aq.detect(huge)):
        assert peak_of(read) < 1 << 20
    with pytest.raises(aq.FormatError, match="invalid frame length 1073741824"):
        list(aq.iter_blocks(huge))
    # A frame within the limit that states a block above it (the 255-fold
    # bound of LZ4 alone would let 300 KiB ask for 76 MiB).
    payload = bytes(300 << 10)
    frame = bytes([3 << 6]) + (MAX_BLOCK + 1 - len(payload)).to_bytes(4, "little") + payload
    with pytest.raises(aq.FormatError, match="more than"):
        decode_frame(frame)
    assert peak_of(lambda: decode_frame(frame)) < 2 << 20
    # The largest block a writer could make still reads.
    block_ = bytes(MAX_BLOCK)
    packed = lz4.block.compress(block_, store_size=False)
    whole = bytes([3 << 6]) + (len(block_) - len(packed)).to_bytes(4, "little") + packed
    assert len(decode_frame(whole)) == MAX_BLOCK


def test_an_l2_file_is_not_an_order_log_without_orders(tmp_path):
    data = container(depth(T0, 100.0, 1.0, l2.BUY | l2.CLEAR) + depth(T0, 101.0, 1.0, l2.SELL | l2.END_OF_TRANSACTION)
                     + l2_trade(T0 + 5, 100.5, 1.0, l2.SIDE_BUY, 1))
    with pytest.raises(aq.FormatError, match="L2 depth & trades file"):
        list(aq.read_orderlog(io.BytesIO(data)))
    with pytest.raises(aq.FormatError, match="not a META record"):
        aq.Replay(io.BytesIO(data)).run()
    # The L2 view inside an order-log file (after its META record) is still skipped.
    assert aq.Replay(capture()).run().meta.coin == "xyz:CL"
    # A kind this version does not know in front is not an L2 file: skipped as before.
    odd = container(header(99, 12, T0) + meta("BTC"))
    assert [type(r).__name__ for r in aq.read_orderlog(io.BytesIO(odd))] == ["Meta"]

    pd = pytest.importorskip("pandas")  # noqa: F841
    from alphaquick import frames

    named = tmp_path / "BTC_HLC_20261023.bin.lz4"  # an L2 file under an order-log name
    named.write_bytes(data)
    for read in (frames.orderlog_trades, frames.orderlog_orders):
        with pytest.raises(aq.FormatError, match="L2 depth & trades file"):
            read(named)


def have_pandas() -> bool:
    try:
        import pandas  # noqa: F401
        import pyarrow  # noqa: F401
    except ImportError:
        return False
    return True


def test_the_command_line_refuses_files_that_hold_nothing(tmp_path, capsys):
    l2_data = container(depth(T0, 100.0, 1.0, l2.BUY | l2.CLEAR | l2.END_OF_TRANSACTION))
    named = tmp_path / "BTC_HLC_20261023.bin.lz4"
    named.write_bytes(l2_data)
    to_parquet = [["to-parquet", "-o", str(tmp_path / "o")]] if have_pandas() else []
    for command in (["info"], ["book", "--at", "12:00"], ["positions"], ["dump"], *to_parquet):
        assert cli.main([command[0], str(named), *command[1:]]) == 1, command
        captured = capsys.readouterr()
        assert "L2 depth & trades file" in captured.err, command
        assert "0 orders resting" not in captured.out
    assert not list((tmp_path / "o").glob("*.parquet")) if (tmp_path / "o").exists() else True

    # No byte at all, and the 4-byte header alone: no records, under either kind of name.
    for name in ("ETH_HLC_20261023.bin.lz4", "ETH_HYPERLIQUID_20261023.bin.lz4"):
        for content in (b"", struct.pack("<i", 65536)):
            empty = tmp_path / name
            empty.write_bytes(content)
            for command in (["info"], ["book"], ["dump"], ["to-parquet", "-o", str(tmp_path / "e")]):  # refused before pandas is needed
                assert cli.main([command[0], str(empty), *command[1:]]) == 1, (name, len(content), command)
                assert "the file holds no records" in capsys.readouterr().err
    assert not (tmp_path / "e").exists() or not list((tmp_path / "e").iterdir())

    # Cut before the first record: an error, not zeros with a warning.
    for name, data in (("SOL_HLC_20261023.bin.lz4", capture().getvalue()), ("SOL_HYPERLIQUID_20261023.bin.lz4", l2_data)):
        cut = tmp_path / name
        cut.write_bytes(data[:10])
        for command in (["info"], ["book"]):
            assert cli.main([command[0], str(cut)]) == 1, (name, command)
            assert "the file ends inside a frame" in capsys.readouterr().err

    # An order-log name on a file of records that are neither format's: no META record.
    odd = tmp_path / "DOGE_HLC_20261023.bin.lz4"
    odd.write_bytes(container(header(99, 12, T0)))
    assert cli.main(["info", str(odd)]) == 1
    assert "no META record" in capsys.readouterr().err


def test_the_command_line_names_a_continuity_file(tmp_path, capsys):
    sidecar = tmp_path / "BTC_HYPERLIQUID_20261023.continuity.jsonl"
    sidecar.write_text(json.dumps({"kind": "seed", "reason": "day_roll", "received_at_ms": 1}) + "\n")
    for command in ("info", "book", "dump", "to-parquet"):
        assert cli.main([command, str(sidecar)]) == 1
        err = capsys.readouterr().err
        assert "is a continuity file" in err and "cut short" not in err


def test_a_record_with_a_time_out_of_range_is_reported_as_damage(tmp_path, capsys):
    path = tmp_path / "BTC_HYPERLIQUID_20261023.bin.lz4"
    path.write_bytes(container(depth(2**63 - 1, 100.0, 1.0, l2.BUY | l2.CLEAR | l2.END_OF_TRANSACTION)))
    assert cli.main(["dump", str(path)]) == 1
    assert "the file is damaged" in capsys.readouterr().err
    assert cli.main(["info", str(path)]) == 1
    assert "the file is damaged" in capsys.readouterr().err


def test_a_replay_that_stopped_at_an_error_does_not_end_quietly():
    data = container(
        meta("BTC"),
        user(1, 0xAA) + block(500, T0 + 10) + order(ol.Status.OPEN, 1, ol.BID, 100.0, 1.0, 1, time=T0 + 10),
        block(501, T0 + 20) + order(ol.Status.OPEN, 2, ol.ASK, 101.0, 1.0, 1, time=T0 + 20),
    )
    replay = aq.Replay(io.BytesIO(data[:-7]))  # cut inside the last frame
    with pytest.raises(aq.TruncatedFileError):
        replay.run()
    assert replay.block.number == 500 and len(replay.book) == 1 and not replay.at_end
    # Read on, by run() or by a loop: the same error, and the file still has not ended.
    with pytest.raises(aq.TruncatedFileError):
        replay.run()
    with pytest.raises(aq.TruncatedFileError):
        for _ in replay:
            pass
    assert not replay.at_end
    whole = aq.Replay(io.BytesIO(data)).run()
    assert whole.at_end and whole.block.number == 501


def test_wallet_file_lines_without_what_they_must_hold(tmp_path, capsys):
    blob = lz4.frame.compress(b'{"type": "meta", "date": 20261124}\n{"perp": {"": "1"}}\n')
    with pytest.raises(aq.FormatError, match="no address"):
        wallets.load(io.BytesIO(blob))
    path = tmp_path / "WALLETS_HLC_20261124.jsonl.lz4"
    path.write_bytes(blob)
    assert cli.main(["info", str(path)]) == 0  # a meta line without the snapshot height
    assert "the exchange snapshot of block ? at ?" in capsys.readouterr().out


def test_a_sample_download_cut_short_says_so(tmp_path, monkeypatch):
    entry = samples.SAMPLES["l2-btc-hyperliquid-continuity"]

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(samples.urllib.request, "urlopen", lambda request, timeout=None: Response(b"x" * 100))
    with pytest.raises(samples.SampleError, match=f"cut short \\(100 of {entry.size:,} bytes\\)"):
        samples.fetch(entry.name, tmp_path)
    assert not list(tmp_path.rglob("*.part")) and not list(tmp_path.rglob("*.jsonl"))

    def broken(request, timeout=None):
        raise samples.http.client.IncompleteRead(b"", 10)

    monkeypatch.setattr(samples.urllib.request, "urlopen", broken)
    with pytest.raises(samples.SampleError, match="could not download"):
        samples.fetch(entry.name, tmp_path)

    def limited(request, timeout=None):
        raise samples.urllib.error.HTTPError(entry.url, 429, "Too Many Requests", None, None)

    monkeypatch.setattr(samples.urllib.request, "urlopen", limited)
    with pytest.raises(samples.SampleError, match="30 sample downloads an hour"):
        samples.fetch(entry.name, tmp_path)


def test_an_order_id_no_order_has_is_damage_not_a_type_error(tmp_path):
    pytest.importorskip("pandas")
    from alphaquick import frames
    from build import trade

    path = tmp_path / "BTC_HLC_20261023.bin.lz4"
    path.write_bytes(container(meta("BTC"), user(1, 0xAA) + block(500, T0 + 10)
                               + trade(ol.BID, 100.0, 1.0, 2**63 + 5, 7, 1, 1, time=T0 + 10)))
    with pytest.raises(aq.FormatError, match="order id above"):
        frames.orderlog_trades(path)


def test_the_first_of_several_gaps_is_kept_until_the_book_is_fresh():
    book = aq.L2Book()
    book.apply(l2.DepthUpdate(T0, 100 * 10**8, 10**8, l2.BUY | l2.CLEAR | l2.END_OF_TRANSACTION))
    first, second = l2.Gap(T0 + 10, "disconnect"), l2.Gap(T0 + 20, "sequence")
    book.apply(first)
    book.apply(second)
    assert not book.known and book.gap is first
    book.apply(l2.DepthUpdate(T0 + 30, 100 * 10**8, 10**8, l2.BUY | l2.CLEAR | l2.END_OF_TRANSACTION))
    assert book.known and book.gap is None
    book.apply_gap(second)
    assert book.gap is second
    book.apply_gap()  # no detail given: the first gap stays
    assert book.gap is second
