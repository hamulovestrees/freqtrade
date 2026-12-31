"""Round six: exit and regime variants on top of the live HF2_ewo0.

The live 159 trades show three separate loss sources that HF2_ewo0 (EWO > 0
entry gate) does not touch:

  * open trades are never closed when the whole market turns down;
  * losers are held for days (10 stops held 105-216h) while winners finish in
    hours;
  * all 8 slots can fill with correlated alts at the same minute.

Each class changes one lever, so the comparison stays attributable:

  R6_btc50      entry blocked while BTC/USDT 1h is below its 1h EMA50
  R6_btcexit    exit an open trade when BTC/USDT 1h falls below its 1h EMA50
  R6_hold24     exit after 24h if the trade is not in profit
  R6_hold12     same at 12h

Everything else is HF2_ewo0 unchanged; stop and trail levers are config
overlays, not subclasses, because config wins over strategy attributes.
"""

from freqtrade.strategy import IntParameter, merge_informative_pair
import talib.abstract as ta

from HamuFaster2 import HF2_ewo0


class R6_btc_base(HF2_ewo0):
    """Shared BTC/USDT 1h trend column, merged like R5Regime.py does."""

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


class R6_btc50(R6_btc_base):
    """Entry filter: only buy dips while BTC 1h is above its EMA50."""

    def populate_buy_trend(self, dataframe, metadata):
        df = super().populate_buy_trend(dataframe, metadata)
        df.loc[df["btc_up_1h"] < 1, "buy"] = 0
        return df


class R6_btcexit(R6_btc_base):
    """Exit filter: close the trade when BTC 1h drops below its EMA50."""

    def populate_buy_trend(self, dataframe, metadata):
        return super().populate_buy_trend(dataframe, metadata)

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if df is None or len(df) == 0:
            return None
        try:
            df = df[df["date"] <= current_time]
        except TypeError:
            from datetime import timezone
            df = df[df["date"] <= current_time.replace(tzinfo=timezone.utc)]
        if len(df) == 0:
            return None
        row = df.iloc[-1]
        if "btc_up_1h" in row and row["btc_up_1h"] < 1:
            return "btc_down"
        return None


def _held_hours(trade, current_time):
    try:
        return (current_time - trade.open_date_utc).total_seconds() / 3600.0
    except TypeError:
        from datetime import timezone
        return (current_time.replace(tzinfo=timezone.utc) - trade.open_date_utc).total_seconds() / 3600.0


class R6_hold24(HF2_ewo0):
    """Time stop: after 24h, close the trade if it is not in profit."""

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if _held_hours(trade, current_time) >= 24 and current_profit <= 0:
            return "time_stop"
        return None


class R6_hold12(HF2_ewo0):
    """Time stop at 12h."""

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if _held_hours(trade, current_time) >= 12 and current_profit <= 0:
            return "time_stop"
        return None


class R6_btc50_exit(R6_btc50):
    """Both BTC levers: enter only while BTC 1h > EMA50, exit when it turns down."""

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if df is None or len(df) == 0:
            return None
        try:
            df = df[df["date"] <= current_time]
        except TypeError:
            from datetime import timezone
            df = df[df["date"] <= current_time.replace(tzinfo=timezone.utc)]
        if len(df) == 0:
            return None
        row = df.iloc[-1]
        if "btc_up_1h" in row and row["btc_up_1h"] < 1:
            return "btc_down"
        return None


class R6_btc50_hold24(R6_btc50):
    """BTC 1h entry gate plus the 24h time stop."""

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if _held_hours(trade, current_time) >= 24 and current_profit <= 0:
            return "time_stop"
        return None
