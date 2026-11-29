"""Positions in perpetual files, the CLI's positions command, and the wallet file."""

import io
import json

import lz4.frame
import pytest

import alphaquick as aq
from alphaquick import cli, names, orderlog as ol, wallets

from build import P
from test_orderlog import B2, outcome_capture, perp_capture

WALLET_LINES = [
    {"type": "meta", "date": 20261124, "snapshot_height": 1232380000, "snapshot_time": "2026-11-23T23:20:16.227791599Z",
     "snapshot_time_ns": 1795476016227791599, "dexes": {"0": "", "1": "xyz"},
     "tokens": {"0": {"name": "USDC", "sz_decimals": 8, "wei_decimals": 8}}, "note": "a test"},
    {"a": "0x" + "00" * 20, "spot": {"USDC": ["299.693756", "0"]}, "referrer": "0x" + "5a" * 20},
    {"a": "0x" + "01" * 20, "perp": {"": "12.5", "xyz": "3"}, "positions": 2},
]


@pytest.fixture
def wallet_file(tmp_path):
    path = tmp_path / "20261124" / "WALLETS_HLC_20261124.jsonl.lz4"
    path.parent.mkdir()
    path.write_bytes(lz4.frame.compress("".join(json.dumps(line) + "\n" for line in WALLET_LINES).encode()))
    return path


@pytest.fixture
def perp_file(tmp_path):
    path = tmp_path / "PERPS" / "BTC_HLC_20261023.bin.lz4"
    path.parent.mkdir()
    path.write_bytes(perp_capture().getvalue())
    return path


def test_the_wallet_file(wallet_file):
    header = wallets.meta(wallet_file)
    assert (header["date"], header["snapshot_height"], header["dexes"]["1"]) == (20261124, 1232380000, "xyz")
    accounts = list(wallets.read(wallet_file))
    assert [w["a"][:4] for w in accounts] == ["0x00", "0x01"] and accounts[1]["perp"]["xyz"] == "3"
    meta, by_address = wallets.load(io.BytesIO(wallet_file.read_bytes()))
    assert meta == header and by_address["0x" + "00" * 20]["spot"]["USDC"] == ["299.693756", "0"]
    assert wallets.count(wallet_file) == 2
    assert names.parse_wallets_name(wallet_file) == "20261124" and names.file_kind(wallet_file) == "wallets"
    assert names.parse_wallets_name("WALLETS_HLC_2026112.jsonl.lz4") is None
    assert aq.detect(wallet_file) == "wallets"


def test_damaged_wallet_files(tmp_path, wallet_file):
    cut = tmp_path / "cut.jsonl.lz4"
    cut.write_bytes(wallet_file.read_bytes()[:-9])
    with pytest.raises(aq.FormatError, match="damaged or cut short"):
        list(wallets.read(cut))
    other = tmp_path / "other.jsonl.lz4"
    other.write_bytes(b"not lz4 at all")
    with pytest.raises(aq.FormatError, match="not a wallet file"):
        wallets.meta(other)


def test_cli_on_a_wallet_file(wallet_file, capsys):
    assert cli.main(["info", str(wallet_file)]) == 0
    out = capsys.readouterr().out
    assert "Wallets at the start of 20261124" in out and "block 1,232,380,000" in out and "2 accounts" in out
    assert cli.main(["dump", str(wallet_file), "--limit", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["a"] == "0x" + "00" * 20
    assert cli.main(["book", str(wallet_file)]) == 1
    assert "holds accounts, not a book" in capsys.readouterr().err


def test_cli_positions(perp_file, tmp_path, capsys):
    assert cli.main(["positions", str(perp_file), "--at", "00:00"]) == 0
    out = capsys.readouterr().out
    assert "2 open, 1 long and 1 short" in out and "long" in out and "0x" + "aa" * 20 in out
    assert cli.main(["positions", str(perp_file), "--at", "00:00:00.2", "--account", "0x" + "bb" * 20]) == 0
    out = capsys.readouterr().out
    assert "short" in out and "-30.00" in out  # realized: short 2 at 100, 1.5 bought back at 120
    assert cli.main(["positions", str(perp_file)]) == 0
    assert "warning: 1 fills started from a position other than the rebuilt one" in capsys.readouterr().out
    assert cli.main(["info", str(perp_file)]) == 0
    assert "positions: 2 at 00:00 UTC, 3 open at the end" in capsys.readouterr().out
    outcome = tmp_path / "HIP4" / "Fed-decision_id3600_HLC_20261023.bin.lz4"
    outcome.parent.mkdir()
    outcome.write_bytes(outcome_capture().getvalue())
    assert cli.main(["positions", str(outcome)]) == 1
    assert "perpetual files only" in capsys.readouterr().err


def test_positions_frame(perp_file):
    pytest.importorskip("pandas")
    from alphaquick import frames
    replay = ol.Replay(perp_file).run(until=B2)
    frame = frames.positions_frame(replay, mark=100 * P)
    assert frame["account"].tolist() == ["0x" + "aa" * 20, "0x" + "cc" * 20, "0x" + "bb" * 20]
    assert frame[["size", "entry_price", "realized", "unrealized"]].values.tolist()[0] == [1.5, 103.33333333, 25.0, -5.0]
    assert frame.iloc[0][["margin", "leverage", "start_size", "fills"]].tolist() == ["isolated", 5, 2.0, 2]
    exact = frames.positions_frame(replay, exact=True, open_only=False)
    assert str(exact["size"].dtype) == "Int64" and len(exact) == 3
    assert exact["entry_price"].tolist()[0] == 10_333_333_333
    assert exact["unrealized"].isna().all()  # the book has no bid: no mid, no unrealized PnL
