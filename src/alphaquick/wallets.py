"""The wallet file of an order-log day: every account with a balance at 00:00 UTC.

``WALLETS_HLC_<YYYYMMDD>.jsonl.lz4``, next to the day's folders, is one LZ4
frame of JSON lines (not the container of the ``.bin.lz4`` files). The first
line describes the file (``"type": "meta"``: the day, the exchange snapshot
the values are from, the perpetual dexes and the spot tokens); then one line
per account, in address order, with the fields that apply to it: ``a`` (the
address), ``perp`` (collateral per perpetual dex, ``""`` for the main one),
``positions`` (how many perpetual positions it holds), ``spot`` (``{token:
[total, on hold]}``), ``referrer``, ``fee_rates``, ``master``, ``subs``,
``agents``, ``vaults``, ``vault``, ``leads``. Amounts are decimal strings,
kept as they are.

    from alphaquick import wallets

    header = wallets.meta("WALLETS_HLC_20261124.jsonl.lz4")
    for wallet in wallets.read("WALLETS_HLC_20261124.jsonl.lz4"):
        if "USDC" in wallet.get("spot", {}):
            ...

The values are the exchange's last snapshot of all accounts before 00:00
UTC, the one the day's positions start from: the state at the start of the
day, not a ledger. See
https://docs.alphaquick.io/data/hyperliquid-order-log#wallets-at-the-start-of-the-day
"""

from __future__ import annotations

import io
import json
import os
from typing import IO, Iterator, Union

from ._container import FormatError

Source = Union[str, "os.PathLike[str]", IO[bytes]]

#: The first four bytes of an LZ4 frame.
LZ4_FRAME_MAGIC = b"\x04\x22\x4d\x18"


def _lines(source: Source) -> Iterator[bytes]:
    import lz4.frame

    if isinstance(source, (str, os.PathLike)):
        handle: IO[bytes] = open(source, "rb")
        close = True
    else:
        handle, close = source, False
    try:
        head = handle.read(4)
        if head != LZ4_FRAME_MAGIC:
            raise FormatError("not a wallet file: it does not start with an LZ4 frame "
                              "(WALLETS_HLC_<day>.jsonl.lz4 is one LZ4 frame of JSON lines)")
        stream = lz4.frame.LZ4FrameFile(io.BufferedReader(_Prefixed(head, handle)), "rb")  # type: ignore[arg-type]
        try:
            for line in stream:
                if line.strip():
                    yield line
        except (RuntimeError, EOFError) as error:  # how lz4 reports a damaged or cut-off frame
            raise FormatError(f"the wallet file is damaged or cut short: {error}") from None
        finally:
            stream.close()
    finally:
        if close:
            handle.close()


class _Prefixed(io.RawIOBase):
    """A byte stream with bytes already read put back in front."""

    def __init__(self, head: bytes, rest: IO[bytes]) -> None:
        self._head, self._rest = head, rest

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:  # type: ignore[no-untyped-def, override]
        if self._head:
            n = min(len(buffer), len(self._head))
            buffer[:n], self._head = self._head[:n], self._head[n:]
            return n
        data = self._rest.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)


def _parse(line: bytes) -> dict:
    try:
        value = json.loads(line)
    except ValueError as error:
        raise FormatError(f"a wallet file line is not JSON: {error}") from None
    if not isinstance(value, dict):
        raise FormatError("a wallet file line is not a JSON object")
    return value


def meta(source: Source) -> dict:
    """The first line of a wallet file: ``type`` ``"meta"``, ``date``, ``snapshot_height``,
    ``snapshot_time``, ``snapshot_time_ns``, ``dexes``, ``tokens``, ``note``."""
    for line in _lines(source):
        first = _parse(line)
        if first.get("type") != "meta":
            raise FormatError("the wallet file does not start with its meta line")
        return first
    raise FormatError("the wallet file is empty")


def read(source: Source) -> Iterator[dict]:
    """Yield every account of a wallet file, as a dict, in address order (the meta line is left out)."""
    lines = _lines(source)
    for index, line in enumerate(lines):
        wallet = _parse(line)
        if index == 0 and wallet.get("type") == "meta":
            continue
        yield wallet


def load(source: Source) -> tuple[dict, dict[str, dict]]:
    """``(meta, {address: wallet})`` for the whole file (about 2.5 million accounts: a few GB of memory)."""
    header: dict = {}
    wallets: dict[str, dict] = {}
    for index, line in enumerate(_lines(source)):
        wallet = _parse(line)
        if index == 0 and wallet.get("type") == "meta":
            header = wallet
        else:
            address = wallet.get("a")
            if not isinstance(address, str):
                raise FormatError(f"line {index + 1} of the wallet file has no address (\"a\")")
            wallets[address] = wallet
    return header, wallets


def count(source: Source) -> int:
    """How many accounts a wallet file holds (the lines after the meta line), without parsing them."""
    return max(sum(1 for _ in _lines(source)) - 1, 0)
