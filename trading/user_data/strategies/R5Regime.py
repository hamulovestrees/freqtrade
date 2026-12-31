"""Round five: only buy dips while the market itself (BTC, 1h) is trending up.

Live and out-of-sample backtest agree: the -15% stops cluster in the November
and early-December downtrend, where a dip under the 8-EMA is the start of a
bigger fall, not a bounce. The fast exit (take +1.0%, trail 0.2%) turns every
survivor into ~+1%, so the whole result depends on the stop-out rate. A filter
that skips entries while BTC is below its 1h EMA should cut that rate.

One lever only: the entry filter. Entries and exits are HF2_ewoM2 unchanged.
"""

import talib.abstract as ta
from freqtrade.strategy import IntParameter, merge_informative_pair

from HamuFaster import HF_base


class HF_btc_up(HF_base):
    """Block entries while BTC/USDT 1h close is below its 1h EMA."""

    btc_ema_period = IntParameter(20, 300, default=50, space="buy", optimize=False)

    def informative_pairs(self):
        pairs = super().informative_pairs()
        if ("BTC/USDT", "1h") not in pairs:
            pairs.append(("BTC/USDT", "1h"))
        return pairs

    def populate_indicators(self, dataframe, metadata):
        df = super().populate_indicators(dataframe, metadata)
        btc = self.dp.get_pair_dataframe(pair="BTC/USDT", timeframe="1h").copy()
        btc["btc_up"] = (btc["close"] > ta.EMA(btc, timeperiod=self.btc_ema_period.value)).astype(int)
        df = merge_informative_pair(df, btc[["date", "btc_up"]], self.timeframe, "1h", ffill=True)
        return df

    def populate_buy_trend(self, dataframe, metadata):
        df = super().populate_buy_trend(dataframe, metadata)
        df.loc[df["btc_up_1h"] < 1, "buy"] = 0
        return df


class HF_btc50(HF_btc_up):
    """BTC 1h above its 50-period EMA."""

    btc_ema_period = IntParameter(20, 300, default=50, space="buy", optimize=False)


class HF_btc200(HF_btc_up):
    """BTC 1h above its 200-period EMA."""

    btc_ema_period = IntParameter(20, 300, default=200, space="buy", optimize=False)
    startup_candle_count = 1000
