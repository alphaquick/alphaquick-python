"""What a fill cost in trading fees, from the account's rates in the day's wallet file.

Hyperliquid charges a fill its notional (price x size) times the account's taker
or maker rate. The wallet file's ``fee_rates`` hold an account's own rates
``[perp taker, perp maker, spot taker, spot maker]``, its staking and volume-tier
discounts applied; an account without them pays the base schedule. Then:

* a referred account (``referrer`` in the wallet file) pays 4% less, until its
  referral discount is used up (the file does not say whether it is: pass
  ``referral=False`` to count the full rate);
* a HIP-3 market charges the rate times its own multiplier: 2 with a deployer
  fee scale of 1, a tenth of that (0.2) while the market is in growth mode, as
  xyz:CL and most xyz markets were in November 2026. The order log does not
  carry it: Hyperliquid's ``meta`` for the dex shows each market's
  ``growthMode`` and ``deployerFeeScale`` as they are now.

Checked against the fees Hyperliquid reported for the same fills of
24 November 2026, 20 accounts per market: BTC 194 of 198 fills; xyz:CL the
whole day of 19 accounts, the 20th at the full rate (referral used up);
PURR/USDC 192 of 222 fills, 27 more at the full rate. Not included: builder
fees, which front ends charge on top (the order log does not show which orders
paid one), and funding. A spot buy pays its fee in the token bought; this
module gives every fee in USDC (the notional times the rate).

    from alphaquick import fees, wallets

    wallet = next(w for w in wallets.read("WALLETS_HLC_20261124.jsonl.lz4") if w["a"] == address)
    model = fees.FeeModel.of(wallet, hip3_multiplier=0.2)     # an xyz market
    fee = model.fee(price * size / 10**16, maker=True)        # USDC
"""

from __future__ import annotations

from typing import NamedTuple, Optional

#: The base schedule, before any discount: perpetual taker and maker.
BASE_PERP = (0.00045, 0.00015)
#: The base schedule: spot taker and maker.
BASE_SPOT = (0.0007, 0.0004)
#: A referred account's discount.
REFERRAL_DISCOUNT = 0.04
#: A HIP-3 market's multiplier in growth mode with a deployer fee scale of 1.
HIP3_GROWTH_MULTIPLIER = 0.2


class FeeModel(NamedTuple):
    """The rates of one account in one market. :meth:`rate` applies the
    referral discount and the market's multiplier."""

    taker: float
    maker: float
    referral: bool = False
    multiplier: float = 1.0
    #: ``"wallet"`` (the account's own rates), ``"base"`` (none of its own)
    source: str = "base"

    @classmethod
    def of(cls, wallet: Optional[dict], *, spot: bool = False, hip3_multiplier: Optional[float] = None,
           referral: bool = True) -> "FeeModel":
        """The model of an account from its wallet-file line (``None``: not in the
        file, the base schedule).

        ``spot=True`` takes the account's spot rates, for a spot pair's file;
        the default is the perpetual rates. ``hip3_multiplier`` is the
        market's multiplier for a HIP-3 market (see the module text): without
        it the fill is counted at the main dex's rate, which no HIP-3 market
        charges. ``referral=False`` leaves the referral discount out.
        """
        rates = (wallet or {}).get("fee_rates")
        if isinstance(rates, list) and len(rates) == 4:
            taker, maker = (rates[2], rates[3]) if spot else (rates[0], rates[1])
            source = "wallet"
        else:
            taker, maker = BASE_SPOT if spot else BASE_PERP
            source = "base"
        referred = referral and bool((wallet or {}).get("referrer"))
        return cls(float(taker), float(maker), referred, 1.0 if hip3_multiplier is None else float(hip3_multiplier), source)

    def rate(self, maker: bool) -> float:
        """The rate charged on a fill, discount and multiplier applied (negative: a rebate)."""
        base = self.maker if maker else self.taker
        return base * (1 - REFERRAL_DISCOUNT if self.referral else 1.0) * self.multiplier

    def fee(self, notional: float, maker: bool) -> float:
        """The fee of a fill of ``notional`` USDC; a rebate is negative."""
        return notional * self.rate(maker)
