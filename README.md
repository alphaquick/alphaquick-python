# alphaquick

Read [AlphaQuick](https://alphaquick.io) historical market data files in
Python: order book depth and trades, tick by tick, from Binance, Bybit, OKX,
Deribit, Hyperliquid, Lighter, Aster, Upbit, Bithumb and the dYdX archive
(L2), and the full Hyperliquid order log (L3), in which every order carries
the account that placed it. Each file holds one instrument for one UTC day.

- **L2 depth & trades**: every depth update and trade of one instrument for a
  day, recorded by AlphaQuick from the exchange's own feed: spot, perpetuals
  and dated futures on Binance, Bybit, OKX, Deribit, Hyperliquid, Lighter,
  Aster, Upbit and Bithumb, and dYdX up to 26 October 2026. The listed
  options of Deribit, Binance, Bybit and OKX (L2 Options) and Hyperliquid L2
  History (Hyperliquid's book since April 2023, converted from the
  recordings Hyperliquid publishes itself) are in the same file format.
- **Hyperliquid order log** (Level 3): every order and every trade of one
  instrument for a day, with accounts and queue positions, and in a perpetual
  market's file every account's position. It covers perpetuals, HIP-3
  markets, spot and HIP-4 outcome (prediction) markets. Each day also has a
  wallet file: every account with a balance at the start of the day.

| Exchange | What the files hold |
|---|---|
| [Binance](https://alphaquick.io/datasets/binance) | USD-M and COIN-M futures and spot: the whole book and every trade; the top of the book (BBO) of every symbol; options |
| [Bybit](https://alphaquick.io/datasets/bybit) | Linear and inverse contracts, top 50 levels a side, and trades; options |
| [OKX](https://alphaquick.io/datasets/okx) | Spot, swaps and dated futures, top 5 levels a side, and trades; options |
| [Deribit](https://alphaquick.io/datasets/deribit) | Perpetuals, dated futures and options: the whole book in 100 ms batches, and every trade except block trades |
| [Hyperliquid](https://alphaquick.io/datasets/hyperliquid) | L2: main perpetuals and the `xyz` HIP-3 markets, top 20 levels a side, every trade, and the top of the book (BBO); Hyperliquid L2 History since April 2023, converted from Hyperliquid's own recordings |
| [Hyperliquid order log](https://alphaquick.io/datasets/hyperliquid-order-log) | L3: every order and trade of perpetuals, HIP-3, spot and HIP-4 markets, with the account behind each order, and a wallet file a day |
| [Lighter](https://alphaquick.io/datasets/lighter) | The whole book, and trades |
| [Aster](https://alphaquick.io/datasets/aster) | The whole book, and trades as the exchange aggregates them |
| [Upbit](https://alphaquick.io/datasets/upbit) | Spot markets in KRW, BTC and USDT: top 30 levels a side, and trades |
| [Bithumb](https://alphaquick.io/datasets/bithumb) | Spot markets in KRW and BTC: top 15 levels a side, and trades |
| [dYdX](https://alphaquick.io/datasets/dydx) | Archive, no longer recorded: 32 markets, the whole book and trades, May 2024 to October 2026 |

Every dataset, with the first and newest day of each feed:
[alphaquick.io/datasets](https://alphaquick.io/datasets). Free with no
account: the [free samples](https://docs.alphaquick.io/data/overview#free-samples)
(`alphaquick samples`, below), and one file of the newest whole day of every
feed, drawn anew each day
([how it works](https://docs.alphaquick.io/data/overview#the-newest-day-free-every-day);
the day's files are under `free_files_newest_day` in
[coverage.json](https://alphaquick.io/datasets/coverage.json)). File formats,
guides and the Data API: [docs.alphaquick.io](https://docs.alphaquick.io).

The package reads the files, rebuilds the order book (price levels for L2;
individual orders in queue order for the order log) and turns them into
pandas DataFrames or Parquet. It also has a command-line tool for looking into
a file without writing code.

```bash
python3 -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install "alphaquick[pandas]"
alphaquick --version
```

Python 3.10 or later. The package is on
[PyPI](https://pypi.org/project/alphaquick/). The only required dependency is
`lz4`; `[pandas]` adds pandas and pyarrow for DataFrames and Parquet (plain
`pip install alphaquick` leaves them out). Install into a virtual
environment: the Python of Homebrew and of recent Linux distributions refuses
`pip install` outside one (`externally-managed-environment`).

To update, `pip install -U "alphaquick[pandas]"` (the
[changelog](https://github.com/alphaquick/alphaquick-python/blob/main/CHANGELOG.md)
says what changed); `alphaquick --version` or `alphaquick.__version__` says
which version you have. Every release is also a
[tag](https://github.com/alphaquick/alphaquick-python/tags) of this
repository, and pip can install one from there:
`pip install "alphaquick[pandas] @ git+https://github.com/alphaquick/alphaquick-python@v0.3.8"`.

## Try it without an account

The free sample files need no account. List them, fetch one, look inside:

```console
$ alphaquick samples
$ alphaquick samples fetch orderlog-hip4
~/.cache/alphaquick/samples/hyperliquid-orderlog/HIP4/2026-2027-UEFA-Champions-League-winner-Arsenal_id1481_HLC_20261124.bin.lz4
$ alphaquick info ~/.cache/alphaquick/samples/hyperliquid-orderlog/HIP4/2026-2027-UEFA-Champions-League-winner-Arsenal_id1481_HLC_20261124.bin.lz4
2026-2027-UEFA-Champions-League-winner-Arsenal_id1481_HLC_20261124.bin.lz4  (1.0 MB)
Order log: 2026/2027 UEFA Champions League winner — Arsenal (outcome), day 20261124, starts from block 1,232,413,170
HIP-4 outcome market 1481, question: 2026/2027 UEFA Champions League winner
  sides: Yes / No; prices are Yes's, as shares of 1
102 orders resting at 00:00 UTC, 15,106 blocks, 22,462 order events, 1,748 trades, 84 accounts
blocks from 2026-11-23 23:59:59.949468 to 2026-11-24 23:59:51.289252 UTC
order events: open 10,132, canceled 8,296, iocCancelRejected 2,096, filled 1,833, insufficientSpotBalanceRejected 74, insufficientWeiCanceled 22
trades: first book 127, merge 733, mint 669, second book 209, system 10
book at the end: best bid 0.14827, best ask 0.14842, 42 bid / 34 ask orders
```

The samples (`alphaquick samples` lists them; each is cached under its folder
on alphaquick.io):

| Name | File | Size |
|---|---|---|
| `orderlog-purr` | `hyperliquid-orderlog/SPOT/PURR_USDC_HLC_20261124.bin.lz4`: PURR/USDC spot, 24 Nov 2026 | 15 MB |
| `orderlog-hip4` | `hyperliquid-orderlog/HIP4/2026-2027-UEFA-Champions-League-winner-Arsenal_id1481_HLC_20261124.bin.lz4`: a HIP-4 market, both books | 1 MB |
| `orderlog-xyz-cl` | `hyperliquid-orderlog/HIP3/xyz_CL_HLC_20261124.bin.lz4`: xyz:CL (HIP-3), with the 00:00 positions | 470 MB |
| `orderlog-wallets` | `hyperliquid-orderlog/WALLETS_HLC_20261124.jsonl.lz4`: the wallet file of the day, cut to the accounts of the four order-log samples | 7.4 MB |
| `orderlog-btc` | `hyperliquid-orderlog/PERPS/BTC_HLC_20261124.bin.lz4`: BTC perpetual, with the 00:00 positions | 3.2 GB |
| `l2-btc-hyperliquid` | `l2-depth-trades/BTC_HYPERLIQUID_20261127.bin.lz4` | 11 MB |
| `l2-btc-hyperliquid-bbo` | `l2-depth-trades/BTC_HYPERLIQUID_BBO_20261127.bin.lz4`: best bid and offer | 16 MB |
| `l2-btc-okx` | `l2-depth-trades/BTC-USDT-SWAP_OKX_20261127.bin.lz4` | 84 MB |
| `l2-solusdt-binance` | `l2-depth-trades/SOLUSDT_BINANCE_USDM_20261127.bin.lz4` | 216 MB |
| `l2-solusdt-binance-bbo` | `l2-depth-trades/SOLUSDT_BINANCE_BBO_USDM_20261127.bin.lz4`: best bid and offer | 129 MB |

Sizes in MB of 10⁶ bytes (`alphaquick samples` and `alphaquick info` count
MB of 1024 × 1024 bytes, as alphaquick.io does: 13.8 MB for PURR/USDC). Each
L2 sample comes with its [continuity file](https://docs.alphaquick.io/data/l2-depth-trades#continuity-file),
which `fetch` puts next to it (it is also a sample of its own,
`<name>-continuity`). Every sample has its SHA-256 pinned in
`alphaquick.samples`, and downloads are limited to 30 an hour per address.
The first run of anything on `orderlog-xyz-cl` downloads 470 MB: it is the
smallest whole day of a perpetual market, with its positions, among them.
`fetch` prints the path alone on standard output (the progress line goes to
standard error), so `path=$(alphaquick samples fetch orderlog-hip4)` works.

They are also on [alphaquick.io/data](https://alphaquick.io/data) under
**Free samples**. The
full catalogue needs a subscription; see
[Market data downloads](https://docs.alphaquick.io/data/overview).

## Command line

```console
$ alphaquick info FILE                           # what the file holds
$ alphaquick book FILE --at 12:00 --queue 3      # the book at 12:00 UTC, with the queue at the best prices (warns inside a gap)
$ alphaquick positions FILE --at 12:00 --top 5   # perpetual order log: the largest positions at 12:00 UTC
$ alphaquick dump FILE --type trade --limit 5    # records as JSON lines, for any other tool
$ alphaquick to-parquet FILE -o out/ --orders    # trades (and order events, or L2 quotes) as Parquet
$ alphaquick samples [fetch NAME]                # the free samples
```

```console
$ alphaquick book xyz_CL_HLC_20261124.bin.lz4 --at 12:00 --levels 3 --queue 2
book at 2026-11-24 12:00:00.000000 UTC
 orders         bid size            bid | ask            ask size         orders
      5           32.536         80.388 | 80.389         0.519            1
      1           58.823         80.385 | 80.394         6.126            1
      2           34.879         80.384 | 80.395         0.502            1

queue at the best bid 80.388, front first:
    1.          6.499  0x793660578d2628b0ec7e0e2b5c75a4847ae80706  oid 615098304050
    2.          6.499  0x0b1ace05eb9ef1c3a1951b763700ecad24f27741  oid 615098304159

queue at the best ask 80.389, front first:
    1.          0.519  0xc0943e39f4e58ce10719a10c685879fd6c5fcd68  oid 614956892429
```

```console
$ alphaquick positions xyz_CL_HLC_20261124.bin.lz4 --at 12:00 --top 3
positions at 2026-11-24 11:59:59.962536 UTC (block 1,233,015,943): 2,247 open, 1,559 long and 688 short; mid 80.3885
side               size          entry       unrealized   realized today  account
short       120,000.008    92.80740993     1,490,269.29             0.00  0xebe126adabe1a8f08d3ce53b45e7cc994ca14070
short        88,177.143    80.71939864        29,177.70        68,394.02  0x46921f6961bdb411b756c9712f6bdb58fbd9164f
short        87,999.994    88.41433313       706,273.27             0.00  0xc5682e404f3d68ea4b461f0a22dfe8d7155de86a
```

`alphaquick info` also reads a day's wallet file (`WALLETS_HLC_<day>.jsonl.lz4`)
and `alphaquick dump` gives its account lines (the first line, which
describes the file, is what `info` shows; `--type` and `--l2` do not apply
to it).

`--at` takes a UTC time on the file's day (`12:00`, `12:00:30.5`) or a full
date and time (`2026-11-24T12:00`); one that ends with an offset
(`2026-11-24T13:00+01:00`) is converted to UTC. `info` on an L2 file counts
its seeds (the fresh copies of the book) and the gaps of its continuity
file, and says so when the file has none of its own: a file of trades alone
has no book and no continuity file.

## In Python

Prices, sizes and positions are integers × 10⁸ (`alphaquick.SCALE`), with no
float rounding. (AlphaQuick's own L2 recordings up to 2026-11-25 hold prices
and sizes to 6 decimal places only; Hyperliquid L2 History keeps the venue's
digits on every day.) Record times are .NET ticks (100 ns since 0001-01-01
UTC); `aq.ticks_to_datetime` converts them.

### L2 depth & trades

```python
import alphaquick as aq
from alphaquick import l2

book = aq.L2Book()
for event in aq.read_l2("BTC_HYPERLIQUID_20261127.bin.lz4", continuity="auto"):
    if type(event) is l2.Trade:
        print(event.datetime, event.price / aq.SCALE, event.volume / aq.SCALE, event.side)
    else:
        book.apply(event)          # volume is the new size at the level; 0 removes it; a Gap marks the book unknown
        if book.consistent and book.known:   # the end of a batch, and not inside a gap: the book is the venue's
            bid, ask = book.best_bid(), book.best_ask()
```

A trade's `side` is the aggressor, 1 buy or 2 sell (LIGHTER files up to
2026-11-25 have 1 on every trade). `trade_id` is the trade's number in the file
(1, 2, …), given by the recorder, not the venue's id; in files up to 2026-11-25
it starts again at 1 after a restart of the recorder, so it can repeat.

**Gaps.** Next to a file that holds a book, `<name>.continuity.jsonl` records
every fresh start of the book (`seed`) and every break in the venue's feed
(`gap`: a disconnect, a sequence gap, …). After a gap no depth is written for
the instrument until the next seed, an update with the `CLEAR` flag; trades go
on. `aq.read_continuity(path)` reads the lines. With `continuity="auto"` (the
file next to the data file) or a path, `read_l2` yields each gap as an
`l2.Gap` event: after every depth update written before it, before the first
trade at or after its time, and never after the `CLEAR` update that ends it.
`L2Book.apply` then sets `book.known` to False until that update. Use
`book.consistent and book.known`. A gap's `reason` is `disconnect`,
`sequence`, `unparsable`, `shutdown` (the recorder was stopped for an
update), `delisted` (the venue no longer lists the instrument: no data was
lost) or, in Hyperliquid L2 History, `aws_recording_gap` (a break in the
recording Hyperliquid publishes).

Not every file has a continuity file, and not every loss is marked:

- A file of trades alone has none (the HIP-3 and spot files of Hyperliquid L2
  History, for example), nor have AlphaQuick's own recordings of days before
  31 July 2026, whose files hold no `CLEAR` either: their book starts empty
  and fills as levels change.
- AlphaQuick's own recordings mark gaps from 26 November 2026. Earlier files
  have seed lines only, even where data is missing, so `book.known` stays
  True in them (`alphaquick info` says "none marked").
- A recorder that stopped without closing its files leaves no gap line: a
  `snapshot` seed after the first line of a file can mean a restart, with the
  book unknown from the last record before it.

`l2.book_at(path, aq.datetime_to_ticks(moment))` gives the book at a moment
(it reads the continuity file next to `path` by default; check `book.known`).
Only depth updates decide where it stops, so a trade stamped a little later
does not cut the book short. When the file has no depth update after the
moment, `book.at_end` is True and the book is as of `book.time`, which can be
well before the moment: the book did not change again that day, or the file
is a preview or was cut short.

Known issues of AlphaQuick's own recordings up to 2026-11-25, besides the
6 decimal places: trades can be repeated (the recent trades a venue sends
when a connection opens were recorded again after each reconnect, on
`HYPERLIQUID`, `DYDX`, `UPBIT`, `BITHUMB` and `LIGHTER`), and `BITHUMB` depth
updates from 29 June 2026 carry no usable time (it decodes to a date far
outside the day; trade times are right), so `book_at` cannot place a moment
in those files: apply the records in file order. In a pandas frame such a
time comes out as an unrelated date, because a nanosecond timestamp holds
only the years 1677 to 2262.
[The full list](https://docs.alphaquick.io/data/l2-depth-trades#known-issues-in-files-up-to-25-november-2026).

`aq.L2Book(uncross=True)` drops the levels a new level crosses, as Depth
Replay does. It is there for BINANCE_USDM and ASTER files up to 2026-11-25:
the earlier recorder did not check the venue's sequence or take fresh
snapshots, so those files hold levels that were never removed. `uncross`
hides the crossed part near the best prices; stale levels deeper in the book
remain. Files from 2026-11-26 are sequence-checked.

### Order log: the book, queues and accounts

```python
from datetime import datetime, timezone

import alphaquick as aq
from alphaquick import orderlog as ol

replay = aq.Replay("xyz_CL_HLC_20261124.bin.lz4")
noon = aq.datetime_to_ticks(datetime(2026, 11, 24, 12, tzinfo=timezone.utc))
replay.run(until=noon)                      # the book as it stood at 12:00 UTC

book = replay.book
best = book.best_bid()
for place, order in enumerate(book.queue(ol.BID, best)):
    print(place, order.size / aq.SCALE, replay.address(order.user_id), order.oid)
print(book.depth(ol.ASK, 5))                # [(price, total size, number of orders), ...]
```

Iterating a `Replay` yields every record after it has been applied, so you can
watch the book change:

```python
replay = aq.Replay(path)
for record in replay:
    if type(record) is ol.Order and record.oid == my_oid:
        print(record.status_name, replay.book.queue_position(my_oid))  # (orders ahead, size ahead)
    elif type(record) is ol.Trade:
        maker = replay.address(record.maker_user_id)
```

The book is the exchange's at the end of each block. While a block's records
are being applied it is a state on the way there and can be crossed (in the
PURR/USDC sample after 3,861 of its 578,620 records, and at the end of none
of its 155,638 blocks): to sample the book, read it when a `Block` record is
yielded (the block before it is then complete), or after
`replay.run(until=…)`.

`aq.read_orderlog(path)` yields the records without keeping a book: `Meta`,
`Block`, `User`, `SnapOrder`, `Position`, `Order`, `Trade` and `Outcome`. The status, time
in force and order type codes are in `ol.Status`, `ol.Tif` and `ol.OrderType`;
`ol.status_name(code)` gives Hyperliquid's name (for 250 to 252, which the
converter writes, a label of this package), and `ol.REMOVING_STATUSES` and
`ol.REJECT_STATUSES` say which statuses take an order off the book and which
are rejections. Apply the records in file order (`Replay` does): within a
block the format puts opens, rejects and triggers first, then the trades,
then the reduce-only resizes, then the removals.

Statuses 250–252 are written by the converter and change the book like any
other event; their flags say why. 251 with `ol.ORDER_REBUILT` is an order of
a system account (Hyperliquidity), whose placement the node never logs,
written in the block it was placed in; 251 with neither that flag nor the
one below (the order's own flags, such as `ol.ORDER_TRIGGER`, stay) is a
triggered stop or take-profit order that starts resting, as a limit order at
its price or the unfilled rest of a market order. 252 with `ol.ORDER_RO_CAP` is
the exchange shrinking a reduce-only order to the account's position, written
after the block's trades with the size after them. 250, 251 or 252 with
`ol.ORDER_SNAPSHOT_FIX` is a correction against an exchange snapshot, in a
`Block` of its own. Only those last are corrections, and they are rare: the
names `ol.Status.CORRECTION_…` and the labels `correction: …` that
`status_name` gives for 250 to 252 are this package's, kept as they were.

`trade.is_system_print` marks a trade the exchange booked without a match in
the book: settlements, lending-pool liquidations, vault nettings,
auto-deleveraging, positions taken over by Hyperliquid's liquidator, HIP-4
outcome actions. Its counter-order was never in a book; it moves both
accounts' positions like any trade. Exchange candles do not count these
trades, so leave them out of volume and price statistics when you compare
with candles. The aggregated L2 view inside an order-log file
(`aq.read_l2(path)`) includes them without a mark.

Queue order is the order of placement (in a HIP-4 outcome market, sells
first: see below). It is exact except among orders at one price placed less
than 400 ms apart: there the exchange sorts post-only orders by the priority
fee their senders paid, which is not in the data.
Prices, sizes and which orders rest are exact.

Order types 6 to 8 are `ol.OrderType.TRAILING_STOP_MARKET`,
`TRAILING_STOP_LIMIT` (once triggered, a stop market or stop limit) and
`VAULT_CLOSE` (the exchange closing a position as an account leaves a vault:
a reduce-only Ioc order that never rests).

`Block.local_time_ns` equals the block time in current files (no receive time
is published). `Meta.dex` is 0 for the main perpetuals, the deployer's dex for
HIP-3 markets and 254 for spot pairs and HIP-4 outcome files.

### Order log: positions and PnL (perpetual markets)

A perpetual market's file (`PERPS/`, `HIP3/`) holds every account's position
at 00:00 UTC as `ol.Position` records (size, entry notional, margin mode,
leverage), and every trade carries both accounts' position before it. The
replay rolls each position through the fills with the exchange's entry rule
(`ol.position_fill`), so `replay.positions` is every account's position at
the moment the replay stands:

```python
from alphaquick import frames

replay = aq.Replay("xyz_CL_HLC_20261124.bin.lz4").run(until=noon)   # noon: as above
mid = replay.book.mid()                    # the files hold no mark price
held = sorted((p for p in replay.positions.values() if p.size), key=lambda p: -abs(p.size))
for p in held[:3]:
    print(replay.address(p.user_id), p.size / aq.SCALE, p.entry_price / aq.SCALE,
          p.unrealized(mid) / aq.SCALE, p.realized / aq.SCALE)
assert replay.position_mismatches == 0     # every fill's start position agrees with the rolled one
frames.positions_frame(replay)             # the same as a DataFrame, largest first

user_id = replay.user_id("0x46921f6961bdb411b756c9712f6bdb58fbd9164f")   # account ids are local to a file
p = replay.position(user_id)               # its position now: p.size, p.entry_price, p.realized, p.unrealized(mid)
```

Each `ol.AccountPosition` has `size`, `entry_price`, `entry_notional`,
`realized` (since 00:00), `unrealized(mark)`, `day_pnl(mark, start_mark)`
and `start_size`, integers × 10⁸ (`mark` too: there is no default, take
`replay.book.mid()`), and `margin` (a code), `leverage` and `fills` (plain
numbers). PnL is before fees and funding. On the free xyz:CL sample every fill agrees, and at the
end 2,188 positions are open, the largest a short of 120,000 at 92.8074.
Spot and HIP-4 files are not rolled (`replay.tracks_positions` is False):
there a trade's start position is the account's token balance. Perpetual
files published before 29 November 2026 have no POSITION records: an
account that held a position before its first fill has
`entry_known == False` until it goes flat or changes side, and no `day_pnl`
for that day (what it closed before then is not in `realized`).

### Wallets at the start of the day

`WALLETS_HLC_<day>.jsonl.lz4`, next to a day's folders, is one LZ4 frame of
JSON lines: every account with a balance at the start of the day, its
perpetual collateral, spot balances, sub-accounts, API agents, vaults,
referrer and fee rates. The values are the exchange's last snapshot of all
accounts before 00:00 UTC; the file's first line gives its time (23:20 UTC
the evening before for 24 November 2026, several hours before midnight on
some days).

```python
from alphaquick import wallets

header = wallets.meta("WALLETS_HLC_20261124.jsonl.lz4")   # the day, the snapshot, dexes, tokens
for wallet in wallets.read("WALLETS_HLC_20261124.jsonl.lz4"):
    usdc = wallet.get("spot", {}).get("USDC")              # [total, on hold], decimal strings
```

`wallets.load(path)` gives `(meta, {address: wallet})` for the whole file
(about 2.5 million accounts in November 2026) and `wallets.count(path)` the
number of accounts. A file cut short raises an error on the way.

What a fill cost in trading fees follows from the account's line
(`alphaquick.fees`): its own rates (`fee_rates`, the base schedule without
them), 4% off for a referred account, times the market's multiplier on a
HIP-3 market (0.2 in growth mode, as xyz:CL was):

```python
from alphaquick import fees

model = fees.FeeModel.of(wallet, hip3_multiplier=0.2)   # wallet: its line, or None
fee = model.fee(trade.price * trade.size / 10**16, maker=True)   # the notional in USDC; a rebate is negative
```

`fee` takes the notional in USDC, so a record's price and size (both × 10⁸)
are divided by 10¹⁶. `FeeModel.of(wallet, spot=True)` takes the account's
spot rates, for a spot pair's file. Without `hip3_multiplier` a fill is
counted at the main dex's rate, which no HIP-3 market charges.
Builder fees and funding are not in the files. See
https://docs.alphaquick.io/data/hyperliquid-order-log#trading-fees

### HIP-4 outcome (prediction) markets

A file with both books of an outcome market (`replay.meta.is_outcome`) is
written in the first side's terms: every price is the first side's ("Yes"), as
a share of 1, and an order of the second side's book is shown flipped at
`1 − price` with `ol.ORDER_SECOND_SIDE` set. `ol.as_placed(side, price, flags)`
undoes that. For each trade, `replay.last_trade_kind` says what it did:
`MINT` (a buy on each book created a pair), `MERGE` (a sell on each redeemed
one), `FIRST_BOOK` or `SECOND_BOOK` (tokens changed hands on one book), or
`SYSTEM` (a system print: a settlement or outcome action).
`replay.outcome` holds the market's name, its sides and, once settled, the
result (`replay.meta.coin` is `HIP4:<outcome id>`). Positions in a trade
(`maker_position`, `taker_position`) are in the token of each order's own book.

At one price in the first side's terms both books rest together, and the
exchange's queue order is price-side-time: the orders placed as sells are
ahead of the orders placed as buys, each group in the order of placement
(HIP-4: "the resting sell orders are sorted before all resting buy dual
orders"). At a bid that puts the second side's sells before the first side's
buys; at an ask, the first side's sells before the second side's buys.
`book.queue(side, price)` lists that queue (`second_side=True` or `False`
keeps one book's orders) and `book.queue_position(oid)` counts every order
ahead in it, of both books.

Outcome files are in the `HIP4/` folder of each day, named by the market's
title and outcome id (see below).

### File names and folders

Order-log files are published one folder per day and market type:

| Folder | File name | Example |
|---|---|---|
| `PERPS/` | `<COIN>_HLC_<day>.bin.lz4` | `BTC_HLC_20261124.bin.lz4`, `kPEPE_…` |
| `HIP3/` | `<dex>_<COIN>_HLC_<day>.bin.lz4` | `xyz_CL_…` is `xyz:CL` |
| `SPOT/` | `<BASE>_<QUOTE>_HLC_<day>.bin.lz4` | `HYPE_USDC_…` is `@107`; `PURR_USDC_…` is `PURR/USDC` |
| `HIP4/` | `<title>_id<outcome id>_HLC_<day>.bin.lz4` | `2026-2027-UEFA-Champions-League-winner-Arsenal_id1481_…` |

Next to the folders, `WALLETS_HLC_<day>.jsonl.lz4` is the wallet file
(`names.parse_wallets_name`, `names.file_kind` gives `"wallets"`).

A HIP-4 title is written with `22:50` as `2250`, `$` left out and every other
run of characters but letters, digits and dots inside numbers as `-`; it is
never shortened. The name is a label to read: the venue's own id is the coin
of the file's META record (`@107`, `xyz:NVDA`, `HIP4:37348`).

L2 files are `<INSTRUMENT>_<VENUE>_<day>.bin.lz4`; `names.parse_l2_name`
reads one, the venue codes of L2 Options (`DERIBIT_OPTIONS`, …) and of
Hyperliquid L2 History's spot pairs (`HYPE_USDC_HYPERLIQUID_SPOT_…`)
included. Hyperliquid L2 History names its perpetuals as AlphaQuick's own
recordings do (`BTC_HYPERLIQUID_<day>`): keep the two datasets in separate
folders.

`names.parse_orderlog_name` reads a name. In a path the folder says the type;
a bare name is read by its shape (`<title>_id<N>` an outcome, `<dex>_<COIN>`
with the dex in lower case a HIP-3 market, `<BASE>_<QUOTE>` a spot pair,
anything else a perpetual):

```python
from alphaquick import names

names.parse_orderlog_name("20261119/SPOT/HYPE_USDC_HLC_20261119.bin.lz4")
# OrderLogName(coin='HYPE/USDC', market='spot', day='20261119')
names.parse_orderlog_name("BTC-touches-60000-by-2026-12-01-0000-UTC_id37348_HLC_20261119.bin.lz4")
# OrderLogName(coin='HIP4:37348', market='outcome', day='20261119')
```

A spot pair reads as its tokens (`HYPE/USDC`), not the venue's `@107`, which
is the coin of the file's META. A market missing from the exchange's registry is
`outcome_id<N>`. Names the converter can write but no published day holds
read too: `<title>_id<N>_side<S>` (one side's book, `#<10N+S>`),
`SPOT/pair<N>`, and a venue id after a name two markets share
(`SPOT/HYPE_USDC_232` is `@232`).

### pandas and Parquet

```python
from alphaquick import frames

trades = frames.orderlog_trades(path)     # time, block, price, size, taker_side, maker, taker, oids, positions, system_print
orders = frames.orderlog_orders(path, include_rejects=False)
quotes = frames.l2_quotes(l2_path)        # best bid and ask after each consistent update
l2_trades = frames.l2_trades(l2_path)     # time, price, volume, side (the aggressor), trade_id
book = frames.book_frame(replay.book, replay.accounts)   # every resting order with its place in the queue
held = frames.positions_frame(replay)    # perpetual files: every open position, entry, realized and unrealized PnL
trades.to_parquet("trades.parquet")
```

Floats by default; `exact=True` keeps the integers × 10⁸. `l2_quotes` reads
the continuity file next to the data file: there are no rows inside a gap,
and the gap itself is a row with the quotes missing, so the last quote before
a gap is not carried through it (by `merge_asof`, for example). Its rows have
both sides; to carry the book's state forward, a side that empties included,
use `l2_quotes(l2_path, one_sided=True)`: a side without levels is a missing
price and size, and a column `known` tells the book's rows from the gaps'.

`replay.run(until=…)` always reads the file's first block, which holds the book
at 00:00 UTC, so a moment before the day gives the day-start book. When the
file has no block after the moment, `replay.at_end` is True and the book is as
of `replay.block`, which can be well before the moment: a file holds only the
blocks in which something happened to the instrument. A truncated
file (an interrupted download) raises `alphaquick.TruncatedFileError` after
yielding everything before the cut, and raises it again if the replay is read
on, so a cut file never passes for a finished one; `alphaquick info` and
`book` report what it holds, with a warning.

A file that is not what it is taken for is refused with a reason
(`alphaquick.FormatError`), not read as an empty day: an L2 file given to
`Replay` or `read_orderlog`, a frame or block larger than any writer makes
(32 MiB; the size is checked before memory is taken for it), and on the
command line a file with no records or a `.continuity.jsonl` file given as
data. The files carry no checksum of their own: the
[Data API](https://docs.alphaquick.io/data/api) gives each file's size, and
`samples.fetch` checks a sample's SHA-256.

## Speed

One core of an Apple-silicon laptop, Python 3.13, the free samples (sizes in
MB of 1024 x 1024 bytes, as on alphaquick.io):

| File | Size | Reading every record | Rebuilding the book (and the positions) |
|---|---|---|---|
| Order log, `xyz:CL`, 24 Nov 2026 | 447 MB | 11.5 s (22.7 million records) | 26.5 s, book and 3,058 accounts' positions; 34 MB of memory |
| L2, Hyperliquid `BTC`, 27 Nov 2026 | 10.8 MB | 0.3 s (815,000 records) | 0.7 s, with the gaps of its continuity file |

Time grows with the number of records; a day of BTC (3.2 GB of order log)
takes several minutes. Files are read one block at a time, so memory stays
small apart from the book and what you keep. The Rust crate below replays the
same xyz:CL file, positions included, in 2.3 s.

## The formats

Both formats share one container: an `int32` size hint, then length-prefixed
frames, each one raw LZ4 block (or stored bytes) in the framing of the
`K4os.Compression.LZ4` pickler. That is not the LZ4 *frame* format, so the
`lz4` command line tool cannot read these files; this package (or any LZ4
library's raw block decoder) can. The full specifications:

- [L2 depth & trades](https://docs.alphaquick.io/data/l2-depth-trades)
- [Hyperliquid order log](https://docs.alphaquick.io/data/hyperliquid-order-log)

The tests check the package against the numbers AlphaQuick's own replay tools
produce for the free samples: record counts, the final book, the queue at the
best price, for the HIP-4 sample every trade's kind and, for xyz:CL, every
position.

## Also

- [alphaquick-examples](https://github.com/alphaquick/alphaquick-examples):
  ready-to-run scripts (bars and spreads, the book at a moment, the queue
  position of an order, following an account, positions and PnL, maker and
  taker volume, a HIP-4 market's two books and chance, live feed clients).
- [alphaquick-rust](https://github.com/alphaquick/alphaquick-rust): the same
  readers as a Rust crate.
- [Documentation](https://docs.alphaquick.io/data/libraries) ·
  [Order-Log Replay in the browser](https://alphaquick.io/orderlog) ·
  [Datasets](https://alphaquick.io/datasets) ·
  [Data catalogue](https://alphaquick.io/data)

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e ".[pandas,test]"
.venv/bin/pytest                                   # unit tests; the sample tests run when the samples are cached
ALPHAQUICK_FETCH_SAMPLES=1 .venv/bin/pytest        # also downloads the small samples (about 34 MB)
ALPHAQUICK_FETCH_SAMPLES=all .venv/bin/pytest      # and the 470 MB xyz:CL order log, for the positions
```

A release is the version in `pyproject.toml` and `src/alphaquick/__init__.py`,
its entry in `CHANGELOG.md` and the tag `v<version>`. The
[Release workflow](https://github.com/alphaquick/alphaquick-python/blob/main/.github/workflows/release.yml), started by hand on that
tag, builds the package, tests the built wheel and uploads it to PyPI; it can
upload to TestPyPI first as a rehearsal.

MIT licence. The data itself is covered by your AlphaQuick plan's terms.
