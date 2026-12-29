# Changelog

## 0.3.8 (2026-12-29)

The first release on PyPI: `pip install alphaquick`, or
`pip install "alphaquick[pandas]"` with pandas and pyarrow. The code is that
of 0.3.7 and reads every file the same way.

## 0.3.7 (2026-12-29)

A review against 109 published files of 27 days (May 2023 to December 2026,
every dataset): this package and the Rust crate agree on every one of them.
What it found:

- **A gap never comes before a depth update written before it.** `read_l2`
  with `continuity` placed a gap before the first record at or after the
  gap's time. In Hyperliquid L2 History a gap can carry the very time of the
  last book before it, so that last update was applied to a book already
  marked unknown, and `frames.l2_quotes` left its quote out (2 of 8 gaps in
  one file of 19 April 2026, 3 of 27 in one of 15 December 2026). A gap
  line's `ordinal` is the number of depth transactions written when the feed
  broke, and the seed that ends the gap has the next one, so no depth update
  lies between them: a gap now comes after every depth update before its
  seed, and before the first trade at or after its time (a gap line of the
  earlier node recorder, with `clear_ordinal`, still goes by time alone).
- **`HYPERLIQUID_SPOT`**, the venue code of the spot pairs of Hyperliquid L2
  History: `names.parse_l2_name("HYPE_USDC_HYPERLIQUID_SPOT_20261201.bin.lz4")`
  gave the symbol `HYPE_USDC_HYPERLIQUID` on a venue `SPOT`.
- `AccountPosition.day_pnl` is None for an account whose entry was not known
  at some time of the day (a perpetual file without POSITION records,
  published before 29 November 2026). It returned a number built on the
  position's whole value once the position had gone flat.
- Command line:
  - `--at` with an offset (`2026-11-24T13:00+01:00`) is converted to UTC. It
    was used as that moment but printed in its own offset under the label
    UTC. A value that is not a time is refused in plain words.
  - `alphaquick samples fetch NAME` prints the path alone on standard
    output; the progress line goes to standard error, so
    `path=$(alphaquick samples fetch NAME)` holds the path on the first run
    too.
  - `info` and `book` say when an L2 file holds trades only (such a file has
    no book and no continuity file; before, they asked to download one), when
    the file is from before 31 July 2026 (AlphaQuick's own recordings have no
    continuity file before that day), and `info` prints "none marked" for a
    file of the earlier recorder, which did not mark lost data (it printed
    "gaps: 0"). `info` counts seeds, not "snapshots start".
- Documentation corrected where it did not match the files:
  - the README's fee example passed `price * size` to `FeeModel.fee`, which
    takes the notional in USDC: `price * size / 10**16` for a record's
    integers. `FeeModel.of(spot=True)` and what a missing `hip3_multiplier`
    means are described;
  - the book of a `Replay` is the exchange's at the end of each block, not
    after every record (it can be crossed inside a block);
  - `at_end` after `book_at` and `run(until=…)` does not mean the file was
    cut short: a whole file of a quiet market also has nothing after the
    moment;
  - a continuity file comes only with a file that holds a book;
    AlphaQuick's own recordings have none before 31 July 2026 and mark gaps
    from 26 November 2026; Hyperliquid L2 History has one on every day and
    none of the limits of the earlier files. Gap reasons `shutdown`,
    `delisted` and `aws_recording_gap` are described;
  - every record of an order-log file carries the time of its block, a USER
    record too (the text said other records could carry other times);
  - system prints include auto-deleveraging and positions taken over by the
    liquidator, and the L2 view inside an order-log file, which every market
    file carries, includes them without a mark;
  - a 251 of a triggered order keeps the order's own flags and can be the
    unfilled rest of a market order; the labels `correction: …` of 250 to
    252 are this package's, not Hyperliquid's names, and most such records
    are regular events;
  - the earlier order-log file names were published until 26 November 2026;
    the day's `INSTRUMENTS` index is not among the files the catalogue
    offers;
  - the wallet file is the exchange's last snapshot before 00:00 UTC, which
    can be hours before midnight;
  - every sample has its SHA-256 pinned; the small samples the tests
    download are about 34 MB; blocks are 256 KiB at most.

## 0.3.6 (2026-12-24)

- **HIP-4 queue order is the exchange's.** At one price of an outcome market
  the orders placed as sells are ahead of the orders placed as buys of the
  other side's book (Hyperliquid's price-side-time priority), whatever their
  placement times. `OrderBook.queue(side, price)` lists both books in that
  order (it listed the first side's book only; `second_side=True` or `False`
  still keeps one book), `queue_position` counts every order ahead in it (it
  counted only the order's own book, which left out the sells ahead of a
  buy), `frames.book_frame` numbers `queue` across both books, and
  `alphaquick book --queue` prints one queue with each order as placed. On
  the outcome markets of 24 November and 23 December 2026 the makers each
  taker order filled were the front of this queue, apart from orders placed
  later in the same block than the taker.
- **Options and Deribit file names.** `names.parse_l2_name` and
  `split_l2_stem` know the venue codes of the L2 Options dataset
  (`DERIBIT_OPTIONS`, `BINANCE_OPTIONS`, `BYBIT_OPTIONS`, `OKX_OPTIONS`) and
  `DERIBIT`. Before, `BTC-25DEC26-100000-C_DERIBIT_OPTIONS_20261208.bin.lz4`
  read as the instrument `BTC-25DEC26-100000-C_DERIBIT` on a venue `OPTIONS`.

## 0.3.5 (2026-12-06)

- **Trading fees from the wallet file.** `alphaquick.fees`: `FeeModel.of(wallet)`
  takes an account's own rates from its line of the day's wallet file (the base
  schedule when it has none), its 4% referral discount, and a HIP-3 market's
  multiplier (`hip3_multiplier=0.2` for a market in growth mode, as xyz:CL was);
  `model.fee(notional, maker)` is what a fill cost. The rules were checked
  against the fees Hyperliquid reported for the same fills of 24 November 2026
  (BTC, xyz:CL, PURR/USDC). Builder fees and funding are not in the order log.
- **A free wallet file.** `samples.fetch("orderlog-wallets")`: the wallet file of
  24 November 2026 cut to the 53,004 accounts of that day's four order-log
  samples (7.4 MB).

## 0.3.4 (2026-12-01)

Files that are not what they are taken for are refused with a reason instead
of being read as an empty or a finished file.

- **Sizes are checked before memory is taken for them.** A frame or a block
  larger than 32 MiB (the writers make blocks of 64 KiB or 256 KiB) is a
  `FormatError`. Before, a length of up to 1 GiB was accepted: nine damaged
  bytes made the reader reserve a gigabyte, and a crafted 4 MB file expand
  to one.
- **An L2 file is not an order log without orders.** `read_orderlog`,
  `Replay` and the order-log frames raise `FormatError` on a file whose first
  record is a depth update or a trade (as the Rust crate does). Before they
  returned no record, so `alphaquick info` printed a day of zeros and
  `to-parquet` wrote an empty table.
- **A replay that stopped at an error keeps saying so.** After a
  `TruncatedFileError` (or any `FormatError`), `Replay.run` and iterating
  raise it again and `Replay.at_end` stays False. Before, reading on returned
  quietly with `at_end` True, as if the cut file had ended.
- `L2Book.gap` stays the first gap when several come before the next fresh
  book (`apply_gap` replaced it with the latest): it is when the book stopped
  being the venue's, and what `alphaquick book` and `info` name in their
  warning. The Rust crate already did this.
- Command line: a file with no records (0 bytes, or the 4-byte header alone)
  and a file cut before its first record are errors under every name (before,
  a file with a data file's name printed zeros and exit code 0); an
  order-log name on a file without a META record is an error; a
  `.continuity.jsonl` file given as data is named as what it is (before:
  "the file is cut short ... download the file again"); a record with a time
  out of range (a damaged file) is reported as damage instead of a traceback.
- `alphaquick book --at` says when the moment asked is before the file's
  first book update (L2: the ladder is empty for that reason) or before its
  first block (order log: the book shown is the one the file starts from).
- `samples.fetch` says when a download was cut short (bytes received of
  bytes expected), names the limit of 30 downloads an hour when the site
  answers 429, and reports a connection broken mid-download as a
  `SampleError`.
- `frames.orderlog_trades` raises `FormatError` on an order id above 2**63
  (a damaged file) instead of a `TypeError`.
- `wallets.load` raises `FormatError` on a line without an address (before:
  `KeyError`); `alphaquick info` reads a wallet file whose first line has no
  snapshot height.

## 0.3.3 (2026-12-01)

- `frames.l2_quotes(..., one_sided=True)`: a row also after an update that
  leaves a side of the book without levels, with that side's price and size
  missing, and a column `known` (False for a gap's row). Carried forward, the
  rows give the best prices at any moment; the default rows (both sides only)
  kept the last two-sided quote until the emptied side had a level again.
  Without the option the frame is as before.
- `L2Book.at_end` (set by `l2.book_at` and `l2.replay_into`) and
  `Replay.at_end`: True when the file ran out before the moment asked, so the
  book is the file's last (as of `book.time`, `replay.block`), not the
  moment's. `alphaquick book --at` says so when it happens (a preview cut
  short, for example) instead of printing the last book under the moment.

## 0.3.2 (2026-12-01)

- `samples.SAMPLES["orderlog-btc"]` (the 3.2 GB BTC order log of
  24 November 2026) has its SHA-256, so `samples.fetch` checks what arrives,
  as it does for every other sample (it was checked by size only).
- Tests: with `ALPHAQUICK_REQUIRE_SAMPLES=1` (`all` for the large ones too) a
  sample test whose file is missing fails instead of being skipped; CI sets it.

## 0.3.1 (2026-11-30)

- `Replay.user_id(address)`: the account id of an address in a file (ids are
  local to a file), for `Replay.position`, `OrderBook.orders_of` and the
  records' `user_id`.
- `frames.orderlog_trades` and `frames.orderlog_orders` no longer rebuild the
  book (only an outcome file's trades do, for their kind): the same rows in
  about half the time (xyz:CL of 24 November 2026: 14 s instead of 27 s).
- Every L2 sample now has its continuity file in `samples.SAMPLES`
  (`<name>-continuity`), and `samples.fetch` (and `alphaquick samples fetch`)
  of an L2 sample downloads it next to the data file (`sidecar=False` leaves
  it), so the gaps of the OKX and Binance samples are known. Downloaded
  samples are readable by all (0644), not only by their owner.
- `alphaquick info` and `alphaquick book` on an L2 file say when there is no
  continuity file next to it (the gaps in the feed are then not known);
  `book --queue` on an L2 file says that it has price levels only.
  `alphaquick dump --type` refuses a record type the file does not have
  (`trades` for `trade`, `depthupdate` without `--l2`) instead of printing
  nothing. `alphaquick samples` leaves the continuity files out of its list
  and says which unit its sizes are in.

## 0.3.0 (2026-11-29)

For the order-log files published from 29 November 2026 (positions at 00:00
in every perpetual market's file, a wallet file per day) and the free samples
of 24 and 27 November 2026.

Order log:

- **Positions.** New record `orderlog.Position` (kind 23, `KIND_POSITION`):
  an account's position at 00:00 in a perpetual market's file (`user_id`,
  `margin` (`MARGIN_CROSS`, `MARGIN_ISOLATED`, `MARGIN_UNKNOWN`), `leverage`,
  `size`, `entry_notional`, `iso_raw_usd`, `setting_ns`, `entry_price`,
  `is_isolated`). `Replay` follows every position through the day in `PERPS`
  and `HIP3` files: `Replay.positions` (user id -> `AccountPosition`),
  `Replay.position(user_id)`, `Replay.position_mismatches`,
  `Replay.tracks_positions`. `AccountPosition` has `size`, `entry_price`,
  `entry_notional`, `realized`, `unrealized(mark)`, `start_unrealized(mark)`,
  `day_pnl(mark, start_mark)`, `start_size`, `start_entry_notional`,
  `margin`, `leverage`, `fills` and `entry_known`; `orderlog.position_fill`
  is the exchange's entry rule. `OrderBook.mid()`. `frames.positions_frame`
  and the command `alphaquick positions FILE --at HH:MM[:SS] [--top N]
  [--account ADDRESS]` (unrealized PnL at the mid). On the free xyz:CL
  sample every fill's start position agrees with the rolled one, and 2,188
  positions are open at the end. Spot and HIP-4 files are not rolled: their
  start positions are token balances. `alphaquick info` prints the positions
  of a perpetual file.
- **System prints** have their own trade kind, `TradeKind.SYSTEM` (0.2.0:
  `UNKNOWN`); `frames.orderlog_trades` has `kind == "system"` for them, and
  `alphaquick info` counts them in every file.
- **Order types** 6 `TRAILING_STOP_MARKET`, 7 `TRAILING_STOP_LIMIT` and
  8 `VAULT_CLOSE`.
- **Wallet file**: `alphaquick.wallets` reads `WALLETS_HLC_<day>.jsonl.lz4`
  (`meta`, `read`, `load`, `count`); `names.parse_wallets_name`;
  `names.file_kind` and `detect` give `"wallets"`; `alphaquick info` and
  `dump` read it, and `book`, `positions` and `to-parquet` say what it is.
- **Names of the published layout**: one folder per market type in each day,
  `PERPS/BTC_…`, `HIP3/xyz_CL_…`, `SPOT/PURR_USDC_…` and
  `HIP4/<title>_id<outcome id>_…`. `names.parse_orderlog_name` lets the
  folder decide the type (`names.orderlog_coin(stem, folder)`,
  `names.ORDERLOG_FOLDERS`); `<title>_id<N>` is the outcome `HIP4:<N>` and
  may be longer than 80 characters (titles are never shortened);
  `outcome_id<N>` is a market without a title; `<title>_id<N>_side<S>` is
  one side's book (`#<10N+S>`); `SPOT/pair<N>` and a venue id after a name
  two markets share (`SPOT/HYPE_USDC_232`) read as `@<N>`. Spot files read
  as their tokens (`PURR/USDC`, `HYPE/USDC`). Names of the earlier layout
  read as before.

L2:

- Venue codes from 26 November 2026: `BINANCE_BBO_USDM`,
  `BINANCE_BBO_COINM`, `BINANCE_BBO_SPOT` and `HYPERLIQUID_BBO`, longest
  first (`HYPERLIQUID_bbo`, not a published code, is still read).

Samples and tests:

- `alphaquick.samples` lists the free samples of 24 November 2026
  (`orderlog-purr`, `orderlog-hip4` (now the Arsenal market),
  `orderlog-xyz-cl`, `orderlog-btc`) and of 27 November 2026
  (`l2-btc-hyperliquid` and `-continuity`, `l2-btc-hyperliquid-bbo`,
  `l2-btc-okx`, `l2-solusdt-binance`, `l2-solusdt-binance-bbo`), with sizes
  and SHA-256, cached under their folders (`Sample.relative_path`). The
  first-build ZEC sample and the files of 1 November and 23 October are no
  longer listed (the files of 1 November and 23 October stay downloadable at
  their addresses; the ZEC sample was withdrawn later).
- The sample tests read PURR/USDC, the Arsenal HIP-4 market and Hyperliquid
  BTC L2 with the gaps of its continuity file (`ALPHAQUICK_FETCH_SAMPLES=1`),
  and xyz:CL's positions (`ALPHAQUICK_FETCH_SAMPLES=all`).

## 0.2.0 (2026-11-25)

Reads the files of the current order-log converter (`hyperliquid/hlc_v2/`)
and the L2 continuity files.

Order log:

- Statuses 24 `vaultWithdrawalCanceled`, 26 `delistedCanceled` and 27
  `insufficientWeiCanceled` remove the order; 25 `perpMaxPositionRejected`
  and 28 `priorityAloReduceOnlyRejected` are rejections. `REMOVING_STATUSES`,
  `REJECT_STATUSES`, `Status` and `STATUS_NAMES` now match the converter for
  every code. Before, orders that ended with 27 stayed in the book (on
  17 November 2026 the PURR/USDC book was crossed after most blocks), and
  `frames.orderlog_orders(include_rejects=False)` kept 25 and 28.
- Order flags `ORDER_RO_CAP` (0x10), `ORDER_REBUILT` (0x20) and
  `ORDER_SNAPSHOT_FIX` (0x40), with what statuses 250-252 mean with each:
  most 251 and 252 records are regular events (rebuilt Hyperliquidity
  orders, triggered limit orders that start resting, reduce-only caps), not
  corrections.
- `Trade.direction` and `Trade.is_system_print` (direction 3: a trade booked
  without a match in the book, which exchange candles do not count), and a
  `system_print` column in `frames.orderlog_trades`.
- HIP-4 outcome files: the book keeps one queue per side book at each price
  (`OrderBook(outcome=True)`, set by `Replay`), so `queue_position` counts
  only orders of the same book. `queue(side, price, second_side=False)` picks
  the book; `frames.book_frame` gains a `second_side` column for such books,
  and `alphaquick book --queue` lists both queues.
- A file named `HIP4_<id>_HLC_<day>.bin.lz4` (no short name) is an outcome
  file, not the spot pair `HIP4/<id>`.
- Documented: `Block.local_time_ns` equals the block time; `Meta.dex` (254
  for spot and HIP-4, `DEX_SPOT`) and the `HIP4:<id>` coin; the 400 ms limit
  of queue order (priority fees); the `hip4/` folder.

L2:

- Gaps: `read_continuity`, and `read_l2(..., continuity=path | lines | "auto")`
  yields an `l2.Gap` event for each gap in the feed, before the first record
  at or after its time and never after the update with CLEAR that ends it.
  `L2Book.known` is False from a gap until that update (`L2Book.apply_gap`,
  or `apply` given a `Gap`); use `book.consistent and book.known`.
  `l2.book_at` and `frames.l2_quotes` read the continuity file next to the
  data file by default; `l2_quotes` writes no rows inside a gap and a row
  with the quotes missing at the gap (with `exact=True` its quote columns are
  now nullable `Int64`). `alphaquick book` warns when the moment asked is
  inside a gap, `alphaquick info` counts the gaps; both take `--continuity`.
- `l2.book_at` (and `alphaquick book`) decide where to stop on depth updates
  only: a trade stamped a little later no longer ends the book early.
  `l2.replay_into` applies events to a book up to a moment.
- The venue `HYPERLIQUID_bbo` in file names.
- Corrected: `trade_id` is the trade's number in the file, not the venue's id
  (it can repeat in files up to 2026-11-25); trade sides are 1 or 2 only;
  `uncross` is for BINANCE_USDM and ASTER files up to 2026-11-25, which hold
  levels never removed, and does not remove the stale levels deeper in the
  book; files up to 2026-11-25 hold prices and sizes to 6 decimal places.

## 0.1.0 (2026-11-23)

First release.

- Read both AlphaQuick file formats: the shared LZ4 container
  (`iter_blocks`, `iter_raw_records`), L2 depth & trades (`read_l2`) and the
  Hyperliquid order log (`read_orderlog`), with typed records.
- `L2Book`: the price-level book, with an optional uncross rule; `l2.book_at`.
- `OrderBook` and `Replay`: the order-level book with each price's queue,
  queue positions, accounts, the book at a moment (`Replay.run(until=...)`).
- HIP-4 outcome markets with both books: `OutcomeInfo`, `as_placed`, and the
  kind of each trade (mint, merge, first book, second book).
- File names (`names`), the free samples (`samples.fetch`), pandas and Parquet
  (`frames`), and the `alphaquick` command (`info`, `book`, `dump`,
  `to-parquet`, `samples`).
