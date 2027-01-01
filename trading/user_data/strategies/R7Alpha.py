"""Round seven: new entry, exit and risk levers on top of the live HF2_ewo0.

Every class changes one lever only, so the comparison stays attributable.
The live config supplies stoploss -15%, ROI +2%, trailing 0.2% after +1.0%,
8 slots and 100 USDT stake. Config values win over strategy attributes, so
stop/trail/target levers live in JSON overlays, not in these classes.

  R7_h1ema50     entry only when the pair's own 1h close > 1h EMA50
  R7_h1ema200    entry only when the pair's own 1h close > 1h EMA200
  R7_btc200      entry only when BTC/USDT 1h close > 1h EMA200
  R7_hold8       close a losing trade after 8h
  R7_hold12      close a losing trade after 12h
  R7_block15     no new entries during the 15:00 UTC hour
  R7_cap2h       at most 2 new entries in any rolling 60 minutes
  R7_cap4d       at most 4 new entries in any rolling 24 hours
  R7_pair_cd4h   no re-entry on the same pair for 4h
  R7_atr         ATR-based hard stop (k x 5m ATR, 3%..15%), live-like trail
  R7_rsi25       deeper oversold filter (rsi_fast < 25 instead of 35)
"""

from datetime import timedelta

import talib.abstract as ta
from freqtrade.strategy import IntParameter, merge_informative_pair, stoploss_from_open

from HamuFaster2 import HF2_ewo0


class R7_h1_base(HF2_ewo0):
    """Pair's own 1h EMA50/EMA200, merged into the 5m dataframe."""

    startup_candle_count = 2600

    def informative_1h_indicators(self, dataframe, metadata):
        df = super().informative_1h_indicators(dataframe, metadata)
        df["ema_fast"] = ta.EMA(df, timeperiod=50)
        df["ema_slow"] = ta.EMA(df, timeperiod=200)
        return df


class R7_h1ema50(R7_h1_base):
    def populate_buy_trend(self, dataframe, metadata):
        df = super().populate_buy_trend(dataframe, metadata)
        df.loc[df["close_1h"] < df["ema_fast_1h"], "buy"] = 0
        return df


class R7_h1ema200(R7_h1_base):
    def populate_buy_trend(self, dataframe, metadata):
        df = super().populate_buy_trend(dataframe, metadata)
        df.loc[df["close_1h"] < df["ema_slow_1h"], "buy"] = 0
        return df


class R7_btc200(HF2_ewo0):
    """Entry only while BTC/USDT 1h is above its 1h EMA200."""

    startup_candle_count = 2600

    def informative_pairs(self):
        pairs = super().informative_pairs()
        if ("BTC/USDT", "1h") not in pairs:
            pairs.append(("BTC/USDT", "1h"))
        return pairs

    def populate_indicators(self, dataframe, metadata):
        df = super().populate_indicators(dataframe, metadata)
        btc = self.dp.get_pair_dataframe(pair="BTC/USDT", timeframe="1h").copy()
        btc["btc_up"] = (btc["close"] > ta.EMA(btc, timeperiod=200)).astype(int)
        df = merge_informative_pair(df, btc[["date", "btc_up"]], self.timeframe, "1h", ffill=True)
        return df

    def populate_buy_trend(self, dataframe, metadata):
        df = super().populate_buy_trend(dataframe, metadata)
        df.loc[df["btc_up_1h"] < 1, "buy"] = 0
        return df


def _held_hours(trade, current_time):
    try:
        return (current_time - trade.open_date_utc).total_seconds() / 3600.0
    except TypeError:
        from datetime import timezone
        return (current_time.replace(tzinfo=timezone.utc) - trade.open_date_utc).total_seconds() / 3600.0


class R7_hold8(HF2_ewo0):
    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if _held_hours(trade, current_time) >= 8 and current_profit <= 0:
            return "time_stop"
        return None


class R7_hold12(HF2_ewo0):
    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if _held_hours(trade, current_time) >= 12 and current_profit <= 0:
            return "time_stop"
        return None


class R7_block15(HF2_ewo0):
    """No new entries during the 15:00 UTC hour (US open)."""

    def populate_buy_trend(self, dataframe, metadata):
        df = super().populate_buy_trend(dataframe, metadata)
        df.loc[df["date"].dt.hour == 15, "buy"] = 0
        return df


class R7_cap2h(HF2_ewo0):
    """Global cap: at most 2 new entries in any rolling 60 minutes."""

    max_entries = 2
    window = timedelta(hours=1)

    def __init__(self, config):
        super().__init__(config)
        self._entry_times = []

    def confirm_trade_entry(self, pair, order_type, amount, rate, time_in_force,
                            current_time, entry_tag, side, **kwargs):
        if side != "long":
            return True
        cutoff = current_time - self.window
        self._entry_times = [t for t in self._entry_times if t > cutoff]
        if len(self._entry_times) >= self.max_entries:
            return False
        self._entry_times.append(current_time)
        return True


class R7_cap4d(R7_cap2h):
    """Global cap: at most 4 new entries in any rolling 24 hours."""

    max_entries = 4
    window = timedelta(hours=24)


class R7_pair_cd4h(HF2_ewo0):
    """No new entry on the same pair within 4h of the last entry."""

    def __init__(self, config):
        super().__init__(config)
        self._last_entry = {}

    def confirm_trade_entry(self, pair, order_type, amount, rate, time_in_force,
                            current_time, entry_tag, side, **kwargs):
        if side != "long":
            return True
        last = self._last_entry.get(pair)
        if last is not None and (current_time - last) < timedelta(hours=4):
            return False
        self._last_entry[pair] = current_time
        return True


class R7_atr(HF2_ewo0):
    """ATR hard stop that mimics the live trail inside custom_stoploss.

    Freqtrade ignores the config trailing stop when use_custom_stoploss is on,
    so the trail rule (start after +1.0%, trail 0.2% behind) is repeated here.
    """

    use_custom_stoploss = True
    atr_k = IntParameter(8, 40, default=20, space="sell", optimize=False)

    def populate_indicators(self, dataframe, metadata):
        df = super().populate_indicators(dataframe, metadata)
        df["atr"] = ta.ATR(df, timeperiod=14)
        return df

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        try:
            df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            sub = df[df["date"] <= trade.open_date_utc]
            atr = float(sub["atr"].iloc[-1]) if len(sub) else 0.0
        except Exception:
            return -0.15
        if not atr or atr != atr:
            return -0.15
        dist = min(max(self.atr_k.value * atr / trade.open_rate, 0.03), 0.15)
        target = -dist
        if current_profit > 0.01:
            target = max(target, current_profit - 0.002)
        return stoploss_from_open(target, current_profit)


class R7_rsi25(HF2_ewo0):
    """Deeper oversold filter: rsi_fast < 25 instead of < 35."""

    rsi_fast_max = IntParameter(15, 40, default=25, space="buy", optimize=False)

    def populate_buy_trend(self, dataframe, metadata):
        df = super().populate_buy_trend(dataframe, metadata)
        df.loc[df["rsi_fast"] >= self.rsi_fast_max.value, "buy"] = 0
        return df


class R7_combo_base(HF2_ewo0):
    """Combination framework: one class, levers switched by class attributes."""

    cap_entries = 2          # max new entries in the window; 99 = no cap
    cap_window = timedelta(hours=1)
    btc_ema = 0              # 0 = off, else BTC 1h close must be above this EMA
    btc_ret24_min = None     # None = off, else require BTC 1h 24h return above this
    block_hour = -1          # -1 = off, else block entries in this UTC hour
    hold_hours = 0           # 0 = off, else close a losing trade after N hours
    startup_candle_count = 2600

    def __init__(self, config):
        super().__init__(config)
        self._entry_times = []

    def informative_pairs(self):
        pairs = super().informative_pairs()
        if (self.btc_ema or self.btc_ret24_min is not None) and ("BTC/USDT", "1h") not in pairs:
            pairs.append(("BTC/USDT", "1h"))
        return pairs

    def populate_indicators(self, dataframe, metadata):
        df = super().populate_indicators(dataframe, metadata)
        if self.btc_ema or self.btc_ret24_min is not None:
            btc = self.dp.get_pair_dataframe(pair="BTC/USDT", timeframe="1h").copy()
            cols = ["date"]
            if self.btc_ema:
                btc["btc_up"] = (
                    btc["close"] > ta.EMA(btc, timeperiod=self.btc_ema)
                ).astype(int)
                cols.append("btc_up")
            if self.btc_ret24_min is not None:
                btc["btc_ret24"] = btc["close"].pct_change(24)
                cols.append("btc_ret24")
            df = merge_informative_pair(
                df, btc[cols], self.timeframe, "1h", ffill=True
            )
        return df

    def populate_buy_trend(self, dataframe, metadata):
        df = super().populate_buy_trend(dataframe, metadata)
        if self.btc_ema:
            df.loc[df["btc_up_1h"] < 1, "buy"] = 0
        if self.btc_ret24_min is not None:
            df.loc[df["btc_ret24_1h"] < self.btc_ret24_min, "buy"] = 0
        if self.block_hour >= 0:
            df.loc[df["date"].dt.hour == self.block_hour, "buy"] = 0
        return df

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if self.hold_hours and _held_hours(trade, current_time) >= self.hold_hours and current_profit <= 0:
            return "time_stop"
        return None

    def confirm_trade_entry(self, pair, order_type, amount, rate, time_in_force,
                            current_time, entry_tag, side, **kwargs):
        if side != "long":
            return True
        cutoff = current_time - self.cap_window
        self._entry_times = [t for t in self._entry_times if t > cutoff]
        if len(self._entry_times) >= self.cap_entries:
            return False
        self._entry_times.append(current_time)
        return True


class R7_c2h_h8(R7_combo_base):
    hold_hours = 8


class R7_c2h_h4(R7_combo_base):
    hold_hours = 4


class R7_c2h_b200(R7_combo_base):
    btc_ema = 200


class R7_c2h_b15(R7_combo_base):
    block_hour = 15


class R7_c2h_h8_b200(R7_combo_base):
    hold_hours = 8
    btc_ema = 200


class R7_c2h_h8_b15(R7_combo_base):
    hold_hours = 8
    block_hour = 15


class R7_c2h_b200_b15(R7_combo_base):
    btc_ema = 200
    block_hour = 15


class R7_c2h_all(R7_combo_base):
    hold_hours = 8
    btc_ema = 200
    block_hour = 15


class R7_c1h(R7_combo_base):
    cap_entries = 1


class R7_c1h_h8(R7_combo_base):
    cap_entries = 1
    hold_hours = 8


class R7_h4(R7_combo_base):
    cap_entries = 99
    hold_hours = 4


class R7_bdrop1(R7_combo_base):
    cap_entries = 99
    btc_ret24_min = -0.01


class R7_c2h_bdrop1(R7_combo_base):
    btc_ret24_min = -0.01


class R7_c2h_bdrop2(R7_combo_base):
    btc_ret24_min = -0.02


class R7_c2h_h8_bdrop1(R7_combo_base):
    hold_hours = 8
    btc_ret24_min = -0.01


class R7_all_bdrop1(R7_combo_base):
    hold_hours = 8
    btc_ema = 200
    block_hour = 15
    btc_ret24_min = -0.01


class R7_hold6(HF2_ewo0):
    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if _held_hours(trade, current_time) >= 6 and current_profit <= 0:
            return "time_stop"
        return None


class R7_hold10(HF2_ewo0):
    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if _held_hours(trade, current_time) >= 10 and current_profit <= 0:
            return "time_stop"
        return None
