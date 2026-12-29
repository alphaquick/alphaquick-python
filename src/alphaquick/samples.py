"""The free sample files: whole files anyone may download, with no account.

``fetch(name)`` downloads one into a cache folder (once) and returns its path::

    from alphaquick import samples
    path = samples.fetch("orderlog-hip4")
    # ~/.cache/alphaquick/samples/hyperliquid-orderlog/HIP4/2026-2027-UEFA-...-Arsenal_id1481_HLC_20261124.bin.lz4

The cache is ``$ALPHAQUICK_CACHE`` if set, otherwise ``~/.cache/alphaquick``;
a file goes under its folder on alphaquick.io, so an order-log file keeps its
market type's folder (``SPOT/``, ``HIP3/``, ``HIP4/``, ``PERPS/``), which
:func:`alphaquick.names.parse_orderlog_name` reads.
The full, current list of samples is on https://alphaquick.io/data and in the
site's Terminal (``data samples``). Downloads from ``/api/data/samples`` are
limited to 30 an hour per address; the cache means each file is fetched
once. The BTC order-log sample is 3.2 GB: fetch it only when you mean to.
"""

from __future__ import annotations

import hashlib
import http.client
import os
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import NamedTuple, Optional

from . import __version__

BASE_URL = "https://alphaquick.io"


class Sample(NamedTuple):
    name: str  #: the key to fetch it by
    path: str  #: its address on alphaquick.io
    filename: str
    size: int  #: bytes
    sha256: Optional[str]  #: pinned for every sample; with None only the size would be checked
    description: str

    @property
    def url(self) -> str:
        return BASE_URL + self.path

    @property
    def relative_path(self) -> str:
        """Where it goes in the cache, inside ``samples/``: its folder on alphaquick.io and its name
        (``hyperliquid-orderlog/SPOT/PURR_USDC_HLC_20261124.bin.lz4``)."""
        return self.path[len(_S) + 1:] if self.path.startswith(_S + "/") else self.filename


_S = "/api/data/samples"
_OL = f"{_S}/hyperliquid-orderlog"
_L2 = f"{_S}/l2-depth-trades"
_ARSENAL = "2026-2027-UEFA-Champions-League-winner-Arsenal_id1481_HLC_20261124.bin.lz4"
SAMPLES: dict[str, Sample] = {s.name: s for s in (
    Sample("orderlog-purr", f"{_OL}/SPOT/PURR_USDC_HLC_20261124.bin.lz4", "PURR_USDC_HLC_20261124.bin.lz4",
           14_502_394, "639dc143f628053fd49c7b7d270e30a462f3ca099f33d50f571dc2645109acd2",
           "Order log: PURR/USDC (spot), 24 November 2026, whole day"),
    Sample("orderlog-hip4", f"{_OL}/HIP4/{_ARSENAL}", _ARSENAL,
           1_001_133, "43118d71970f574e7c427ce92ceb30dc1beb24e2cd5b2a9d1fe022caef269f91",
           "Order log: HIP-4 prediction market 2026/2027 UEFA Champions League winner - Arsenal, both books, "
           "24 November 2026"),
    Sample("orderlog-xyz-cl", f"{_OL}/HIP3/xyz_CL_HLC_20261124.bin.lz4", "xyz_CL_HLC_20261124.bin.lz4",
           468_189_420, "9af94839ad2389bb87a610d6673a0233233617de0a9ac950f63a1588cfbb3675",
           "Order log: xyz:CL (HIP-3 oil contract), 24 November 2026, whole day, with the 00:00 positions"),
    Sample("orderlog-btc", f"{_OL}/PERPS/BTC_HLC_20261124.bin.lz4", "BTC_HLC_20261124.bin.lz4",
           3_211_199_596, "3368fd38212bda60c5a1a39aad17b04e4d8e78ac030c874374857df78cbbb41a",
           "Order log: BTC perpetual, 24 November 2026, whole day, with the 00:00 positions"),
    Sample("orderlog-wallets", f"{_OL}/WALLETS_HLC_20261124.jsonl.lz4", "WALLETS_HLC_20261124.jsonl.lz4",
           7_435_377, "ae967afa2b08bfa2d35b346a6bcbbf8df4efb3ba05694c1a6551c2fea32a3219",
           "Order log: the wallet file of 24 November 2026, cut to the 53,004 accounts of the four order-log "
           "samples of that day (their fee rates, referrers and balances at 00:00)"),
    Sample("l2-btc-hyperliquid", f"{_L2}/BTC_HYPERLIQUID_20261127.bin.lz4", "BTC_HYPERLIQUID_20261127.bin.lz4",
           11_290_305, "ea5d504bec1e4e96dd01f8e81e20dae0c13d310e764ff6fb2868b76dc4e66679",
           "L2: Hyperliquid BTC perpetual, depth and trades, 27 November 2026, whole day"),
    Sample("l2-btc-hyperliquid-continuity", f"{_L2}/BTC_HYPERLIQUID_20261127.continuity.jsonl",
           "BTC_HYPERLIQUID_20261127.continuity.jsonl", 3_803,
           "97ec28ac6f3e2031f8609ebb64f94b0f087ef09d16cb6575104aa89718d7ce4f",
           "L2: the continuity file of l2-btc-hyperliquid (its seeds and gaps)"),
    Sample("l2-btc-hyperliquid-bbo", f"{_L2}/BTC_HYPERLIQUID_BBO_20261127.bin.lz4", "BTC_HYPERLIQUID_BBO_20261127.bin.lz4",
           16_097_262, "b6f14ece3b31e1d495ce09f3ecb51daeaa3ad35591da7ec81fef4b485b26203c",
           "L2: Hyperliquid BTC best bid and offer (bbo), 27 November 2026, whole day"),
    Sample("l2-btc-hyperliquid-bbo-continuity", f"{_L2}/BTC_HYPERLIQUID_BBO_20261127.continuity.jsonl",
           "BTC_HYPERLIQUID_BBO_20261127.continuity.jsonl", 4_398,
           "cd7e64e33c6a4966902358b367ebfc36dfbbfe7043d594869fc968988f0d8d70",
           "L2: the continuity file of l2-btc-hyperliquid-bbo"),
    Sample("l2-btc-okx", f"{_L2}/BTC-USDT-SWAP_OKX_20261127.bin.lz4", "BTC-USDT-SWAP_OKX_20261127.bin.lz4",
           84_180_420, "38c458494b330d3192be02b8b7e7fd86be960575f2b1cea151ea9efd97c35b06",
           "L2: OKX BTC-USDT-SWAP, depth and trades, 27 November 2026, whole day"),
    Sample("l2-btc-okx-continuity", f"{_L2}/BTC-USDT-SWAP_OKX_20261127.continuity.jsonl",
           "BTC-USDT-SWAP_OKX_20261127.continuity.jsonl", 632,
           "c39b5e4ec63478bd8c822b331e162fc66f7e8e4dded2bb27cd2a9ef886e58d21",
           "L2: the continuity file of l2-btc-okx"),
    Sample("l2-solusdt-binance", f"{_L2}/SOLUSDT_BINANCE_USDM_20261127.bin.lz4", "SOLUSDT_BINANCE_USDM_20261127.bin.lz4",
           216_196_062, "e4e1ff5643373400a9756fe7831cd936ab43502b2c351eb91d96d3fe8e368e91",
           "L2: Binance USD-M SOLUSDT, depth and trades, 27 November 2026, whole day"),
    Sample("l2-solusdt-binance-continuity", f"{_L2}/SOLUSDT_BINANCE_USDM_20261127.continuity.jsonl",
           "SOLUSDT_BINANCE_USDM_20261127.continuity.jsonl", 250,
           "80fe1a7e53199aa357699633dcd4df053f1441a4cd3738cfcc9e799f34d87b17",
           "L2: the continuity file of l2-solusdt-binance"),
    Sample("l2-solusdt-binance-bbo", f"{_L2}/SOLUSDT_BINANCE_BBO_USDM_20261127.bin.lz4",
           "SOLUSDT_BINANCE_BBO_USDM_20261127.bin.lz4", 128_623_866,
           "b0c7e93239063ef30b7f68ccb27ee8cbdc64b3a19fc98ba3d67365f722b15c6b",
           "L2: Binance USD-M SOLUSDT best bid and offer (bookTicker), 27 November 2026, whole day"),
    Sample("l2-solusdt-binance-bbo-continuity", f"{_L2}/SOLUSDT_BINANCE_BBO_USDM_20261127.continuity.jsonl",
           "SOLUSDT_BINANCE_BBO_USDM_20261127.continuity.jsonl", 255,
           "848a24404c27a9744cc45321fec927605272d69cf15253ffb4d14f3432cde028",
           "L2: the continuity file of l2-solusdt-binance-bbo"),
)}

#: The suffix of the name of an L2 sample's continuity file: ``l2-btc-okx`` -> ``l2-btc-okx-continuity``.
CONTINUITY = "-continuity"


class SampleError(RuntimeError):
    """A sample could not be downloaded, or what arrived is not the file expected."""


def cache_dir() -> Path:
    """Where samples are kept: ``$ALPHAQUICK_CACHE`` or ``~/.cache/alphaquick``."""
    return Path(os.environ.get("ALPHAQUICK_CACHE") or Path.home() / ".cache" / "alphaquick")


def _digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _valid(path: Path, sample: Sample) -> bool:
    if not path.is_file() or path.stat().st_size != sample.size:
        return False
    return sample.sha256 is None or _digest(path) == sample.sha256


def fetch(name: str, directory: Optional[os.PathLike] = None, *, quiet: bool = True, sidecar: bool = True) -> Path:
    """Download a sample once and return its path. ``name`` is a key of :data:`SAMPLES`.

    An L2 sample comes with its continuity file (``<name>-continuity``), which
    is fetched next to it, so that ``continuity="auto"``, :func:`alphaquick.frames.l2_quotes`
    and the command line know the gaps in the feed; ``sidecar=False`` leaves it.
    ``quiet=False`` prints a line on standard error for each file downloaded.
    """
    try:
        sample = SAMPLES[name]
    except KeyError:
        raise SampleError(f"no sample named {name!r}; one of: {', '.join(SAMPLES)}") from None
    folder = Path(directory) if directory is not None else cache_dir() / "samples"
    target = _fetch_one(sample, folder, quiet)
    companion = SAMPLES.get(name + CONTINUITY)
    if sidecar and companion is not None:
        _fetch_one(companion, folder, quiet)
    return target


def _fetch_one(sample: Sample, folder: Path, quiet: bool) -> Path:
    target = folder / sample.relative_path
    folder = target.parent
    if _valid(target, sample):
        return target
    folder.mkdir(parents=True, exist_ok=True)
    if not quiet:
        # to stderr: the command line prints the path alone on stdout, for $(alphaquick samples fetch NAME)
        print(f"downloading {sample.url} ({sample.size / 1024 ** 2:.1f} MB)", file=sys.stderr)
    request = urllib.request.Request(sample.url, headers={"User-Agent": f"alphaquick-python/{__version__}"})
    fd, tmp_name = tempfile.mkstemp(prefix=sample.filename + ".", suffix=".part", dir=folder)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out, urllib.request.urlopen(request, timeout=60) as response:
            shutil.copyfileobj(response, out, 1 << 20)
        got = tmp.stat().st_size
        if got < sample.size:
            raise SampleError(f"the download of {sample.filename} was cut short ({got:,} of {sample.size:,} bytes): "
                              "run it again")
        if not _valid(tmp, sample):
            raise SampleError(
                f"{sample.filename} did not arrive as expected (size or SHA-256 differ). The sample may have "
                "been replaced on alphaquick.io: update alphaquick, or download it by hand from " + sample.url)
        tmp.chmod(0o644)  # mkstemp makes it private to its owner; a downloaded sample is not secret
        os.replace(tmp, target)
    except (OSError, http.client.HTTPException) as error:  # HTTPException: the connection broke mid-download
        hint = ""
        if isinstance(error, urllib.error.HTTPError) and error.code == 429:
            hint = " (alphaquick.io allows 30 sample downloads an hour per address: try again later)"
        raise SampleError(f"could not download {sample.url}: {error or type(error).__name__}{hint}") from error
    finally:
        tmp.unlink(missing_ok=True)
    return target
