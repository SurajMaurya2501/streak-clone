"""Vectorized indicator calculations used by backtests, scans, and technicals."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from ta.momentum import RSIIndicator, StochasticOscillator, WilliamsRIndicator
from ta.trend import ADXIndicator, AroonIndicator, CCIIndicator, EMAIndicator, IchimokuIndicator, MACD, SMAIndicator, WMAIndicator
from ta.volume import AccDistIndexIndicator, ForceIndexIndicator, OnBalanceVolumeIndicator
from ta.volatility import AverageTrueRange, BollingerBands

from models import ConstantOperand, FundamentalOperand, IndicatorOperand, MathOperand, Operand, PriceOperand, operand_key


def _series_or_nan(frame: pd.DataFrame) -> pd.Series:
    return pd.Series(np.nan, index=frame.index, dtype=float)


def sma(close: pd.Series, period: int) -> pd.Series:
    return SMAIndicator(close=close, window=period, fillna=False).sma_indicator()


def ema(close: pd.Series, period: int) -> pd.Series:
    return EMAIndicator(close=close, window=period, fillna=False).ema_indicator()


def wma(close: pd.Series, period: int) -> pd.Series:
    return WMAIndicator(close=close, window=period, fillna=False).wma()


def source_series(frame: pd.DataFrame, source: str | None, default: str = "close") -> pd.Series:
    source_name = (source or "").upper()
    if source_name == "RANGE":
        return frame["high"].astype(float) - frame["low"].astype(float)
    if source_name == "HL2":
        return (frame["high"].astype(float) + frame["low"].astype(float)) / 2.0
    if source_name == "HLC3":
        return (frame["high"].astype(float) + frame["low"].astype(float) + frame["close"].astype(float)) / 3.0
    if source_name == "OHLC4":
        return (
            frame["open"].astype(float)
            + frame["high"].astype(float)
            + frame["low"].astype(float)
            + frame["close"].astype(float)
        ) / 4.0
    column = (source or default).lower()
    if column not in frame.columns:
        column = default
    return frame[column].astype(float)


def rsi(close: pd.Series, period: int) -> pd.Series:
    return RSIIndicator(close=close, window=period, fillna=False).rsi()


def macd_frame(close: pd.Series, fast: int, slow: int, signal: int) -> pd.DataFrame:
    indicator = MACD(close=close, window_slow=slow, window_fast=fast, window_sign=signal, fillna=False)
    return pd.DataFrame(
        {
            "macd": indicator.macd(),
            "signal": indicator.macd_signal(),
            "hist": indicator.macd_diff(),
        },
        index=close.index,
    )


def bollinger_frame(close: pd.Series, period: int, std_dev: float) -> pd.DataFrame:
    indicator = BollingerBands(close=close, window=period, window_dev=std_dev, fillna=False)
    return pd.DataFrame(
        {
            "upper": indicator.bollinger_hband(),
            "mid": indicator.bollinger_mavg(),
            "lower": indicator.bollinger_lband(),
        },
        index=close.index,
    )


def supertrend_frame(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    period: int = 10,
    multiplier: float = 3.0,
) -> pd.DataFrame:
    atr = AverageTrueRange(high=high, low=low, close=close, window=period, fillna=False).average_true_range()
    hl2 = (high + low) / 2.0
    basic_upper = hl2 + multiplier * atr
    basic_lower = hl2 - multiplier * atr

    final_upper = basic_upper.copy()
    final_lower = basic_lower.copy()
    direction = pd.Series(1, index=close.index, dtype=int)
    line = pd.Series(np.nan, index=close.index, dtype=float)

    for i in range(1, len(close)):
        prev_upper = final_upper.iloc[i - 1]
        prev_lower = final_lower.iloc[i - 1]
        if pd.isna(basic_upper.iloc[i]) or pd.isna(prev_upper):
            continue
        final_upper.iloc[i] = (
            basic_upper.iloc[i]
            if basic_upper.iloc[i] < prev_upper or close.iloc[i - 1] > prev_upper
            else prev_upper
        )
        final_lower.iloc[i] = (
            basic_lower.iloc[i]
            if basic_lower.iloc[i] > prev_lower or close.iloc[i - 1] < prev_lower
            else prev_lower
        )
        prev_dir = direction.iloc[i - 1]
        if prev_dir == 1:
            direction.iloc[i] = -1 if close.iloc[i] < final_lower.iloc[i] else 1
        else:
            direction.iloc[i] = 1 if close.iloc[i] > final_upper.iloc[i] else -1
        line.iloc[i] = final_lower.iloc[i] if direction.iloc[i] == 1 else final_upper.iloc[i]

    if len(close):
        line.iloc[0] = basic_lower.iloc[0] if not pd.isna(basic_lower.iloc[0]) else np.nan
    return pd.DataFrame({"value": line, "direction": direction.astype(float)}, index=close.index)


def classic_pivots(high: float, low: float, close: float) -> dict[str, float]:
    pivot = (high + low + close) / 3.0
    return {
        "pivot": pivot,
        "r1": 2 * pivot - low,
        "s1": 2 * pivot - high,
        "r2": pivot + (high - low),
        "s2": pivot - (high - low),
        "r3": high + 2 * (pivot - low),
        "s3": low - 2 * (high - pivot),
    }


class IndicatorCache:
    """Compute each unique operand series once per candle frame."""

    def __init__(self, frame: pd.DataFrame, fundamentals: dict[str, float | None] | None = None) -> None:
        self.frame = frame
        self.fundamentals = fundamentals or {}
        self._cache: dict[str, pd.Series] = {}

    def series(self, operand: Operand) -> pd.Series:
        key = operand_key(operand)
        if key not in self._cache:
            values = self._compute(operand)
            offset = int(getattr(operand, "offset", 0) or 0)
            self._cache[key] = values.shift(offset) if offset else values
        return self._cache[key]

    def snapshot(self, operand: Operand) -> float | None:
        values = self.series(operand).dropna()
        if values.empty:
            return None
        return float(values.iloc[-1])

    def _compute(self, operand: Operand) -> pd.Series:
        frame = self.frame
        if isinstance(operand, ConstantOperand):
            return pd.Series(float(operand.value), index=frame.index, dtype=float)
        if isinstance(operand, PriceOperand):
            column = operand.name.lower()
            return frame[column].astype(float)
        if isinstance(operand, FundamentalOperand):
            value = self.fundamentals.get(operand.field)
            scalar = float(value) if value is not None else np.nan
            return pd.Series(scalar, index=frame.index, dtype=float)
        if isinstance(operand, MathOperand):
            left = self.series(operand.left)
            if operand.operator == "abs":
                return left.abs()
            if operand.operator == "ceil":
                return np.ceil(left)
            if operand.operator == "floor":
                return np.floor(left)
            if operand.operator == "square":
                return np.square(left)
            if operand.operator == "sqrt":
                return np.sqrt(left.clip(lower=0))
            if operand.operator == "log":
                safe = left.where(left > 0)
                return np.log(safe)
            if operand.operator == "log10":
                safe = left.where(left > 0)
                return np.log10(safe)
            if operand.right is None:
                if operand.operator == "round":
                    return left.round(0)
                raise ValueError("Math operand is missing the right-hand expression")
            right = self.series(operand.right)
            if operand.operator == "+":
                return left + right
            if operand.operator == "-":
                return left - right
            if operand.operator == "*":
                return left * right
            if operand.operator == "/":
                return left / right.replace(0, np.nan)
            if operand.operator in {"min", "least"}:
                return pd.concat([left, right], axis=1).min(axis=1)
            if operand.operator in {"max", "greatest"}:
                return pd.concat([left, right], axis=1).max(axis=1)
            if operand.operator == "round":
                precision = int(right.iloc[-1]) if right.notna().any() else 0
                return left.round(precision)
            raise ValueError(f"Unsupported math operator {operand.operator}")
        return self._indicator(operand)

    def _indicator(self, operand: IndicatorOperand) -> pd.Series:
        close = self.frame["close"].astype(float)
        high = self.frame["high"].astype(float)
        low = self.frame["low"].astype(float)
        volume = self.frame["volume"].astype(float)

        if operand.name == "SMA":
            return sma(source_series(self.frame, operand.source, "close"), int(operand.period or 20))
        if operand.name == "EMA":
            return ema(source_series(self.frame, operand.source, "close"), int(operand.period or 20))
        if operand.name == "WMA":
            return wma(source_series(self.frame, operand.source, "close"), int(operand.period or 20))
        if operand.name == "TMA":
            src = source_series(self.frame, operand.source, "close")
            period = int(operand.period or 20)
            return src.rolling(period).mean().rolling(period).mean()
        if operand.name == "RMA":
            src = source_series(self.frame, operand.source, "close")
            period = int(operand.period or 20)
            return src.ewm(alpha=1.0 / period, adjust=False).mean()
        if operand.name == "TEMA":
            src = source_series(self.frame, operand.source, "close")
            period = int(operand.period or 20)
            e1 = src.ewm(span=period, adjust=False).mean()
            e2 = e1.ewm(span=period, adjust=False).mean()
            e3 = e2.ewm(span=period, adjust=False).mean()
            return 3 * (e1 - e2) + e3
        if operand.name == "HMA":
            src = source_series(self.frame, operand.source, "close")
            period = int(operand.period or 20)
            half = max(1, period // 2)
            sqrt_p = max(1, int(np.sqrt(period)))
            base = (2 * wma(src, half)) - wma(src, period)
            return wma(base, sqrt_p)
        if operand.name == "VWMA":
            src = source_series(self.frame, operand.source, "close")
            period = int(operand.period or 20)
            vol = volume.replace(0, np.nan)
            return (src * volume).rolling(period).sum() / vol.rolling(period).sum()
        if operand.name == "STD":
            return source_series(self.frame, operand.source, "close").rolling(int(operand.period or 20)).std()
        if operand.name == "SUM":
            return source_series(self.frame, operand.source, "close").rolling(int(operand.period or 20)).sum()
        if operand.name == "RSI":
            return rsi(close, int(operand.period or 14))
        if operand.name == "VOLUME":
            return volume
        if operand.name == "VOLUME_SMA":
            return sma(volume, int(operand.period or 20))
        if operand.name == "MACD":
            data = macd_frame(close, int(operand.fast or 12), int(operand.slow or 26), int(operand.signal or 9))
            field = operand.field if operand.field in data.columns else "macd"
            return data[field]
        if operand.name == "BBANDS":
            data = bollinger_frame(close, int(operand.period or 20), float(operand.std_dev or 2.0))
            field = operand.field if operand.field in data.columns else "mid"
            return data[field]
        if operand.name == "SUPERTREND":
            data = supertrend_frame(
                high,
                low,
                close,
                int(operand.period or 10),
                float(operand.multiplier or 3.0),
            )
            field = "direction" if operand.field == "direction" else "value"
            return data[field]
        if operand.name == "ADX":
            return ADXIndicator(high=high, low=low, close=close, window=int(operand.period or 14), fillna=False).adx()
        if operand.name == "ATR":
            return AverageTrueRange(high=high, low=low, close=close, window=int(operand.period or 14), fillna=False).average_true_range()
        if operand.name == "STOCH":
            stoch = StochasticOscillator(high=high, low=low, close=close, window=int(operand.period or 14), smooth_window=3, fillna=False)
            return stoch.stoch_signal() if operand.field == "d" else stoch.stoch()
        if operand.name == "WILLR":
            return WilliamsRIndicator(high=high, low=low, close=close, lbp=int(operand.period or 14), fillna=False).williams_r()
        if operand.name == "CCI":
            return CCIIndicator(high=high, low=low, close=close, window=int(operand.period or 20), fillna=False).cci()
        if operand.name == "VWAP":
            typical = (high + low + close) / 3.0
            period = int(operand.period or 20)
            vol = volume.replace(0, np.nan)
            return (typical * volume).rolling(period).sum() / vol.rolling(period).sum()
        if operand.name == "HL2":
            return (high + low) / 2.0
        if operand.name == "HLC3":
            return (high + low + close) / 3.0
        if operand.name == "OHLC4":
            return (self.frame["open"].astype(float) + high + low + close) / 4.0
        if operand.name == "MAX":
            return source_series(self.frame, operand.source, "high").rolling(int(operand.period or 20)).max()
        if operand.name == "MIN":
            return source_series(self.frame, operand.source, "low").rolling(int(operand.period or 20)).min()
        if operand.name == "RANGE":
            return high - low
        if operand.name == "BODY":
            return (close - self.frame["open"].astype(float)).abs()
        if operand.name == "PCT_CHANGE":
            return close.pct_change(int(operand.period or 1)) * 100.0
        if operand.name == "BODY_PCT":
            candle_range = (high - low).replace(0, np.nan)
            body = (close - self.frame["open"].astype(float)).abs()
            return (body / candle_range) * 100.0
        if operand.name == "OBV":
            return OnBalanceVolumeIndicator(close=close, volume=volume, fillna=False).on_balance_volume()
        if operand.name == "ACC_DIST":
            return AccDistIndexIndicator(high=high, low=low, close=close, volume=volume, fillna=False).acc_dist_index()
        if operand.name == "FORCE_INDEX":
            return ForceIndexIndicator(close=close, volume=volume, window=int(operand.period or 13), fillna=False).force_index()
        if operand.name in {"AROON_UP", "AROON_DOWN", "AROON_OSC"}:
            ar = AroonIndicator(high=high, low=low, window=int(operand.period or 14), fillna=False)
            if operand.name == "AROON_UP":
                return ar.aroon_up()
            if operand.name == "AROON_DOWN":
                return ar.aroon_down()
            return ar.aroon_indicator()
        if operand.name in {"ICHIMOKU_BASE", "ICHIMOKU_CONVERSION", "ICHIMOKU_SPAN_A", "ICHIMOKU_SPAN_B", "ICHIMOKU_CLOUD_TOP", "ICHIMOKU_CLOUD_BOTTOM"}:
            ichi = IchimokuIndicator(high=high, low=low, window1=9, window2=26, window3=52, visual=False, fillna=False)
            conversion = ichi.ichimoku_conversion_line()
            base = ichi.ichimoku_base_line()
            span_a = ichi.ichimoku_a()
            span_b = ichi.ichimoku_b()
            if operand.name == "ICHIMOKU_CONVERSION":
                return conversion
            if operand.name == "ICHIMOKU_BASE":
                return base
            if operand.name == "ICHIMOKU_SPAN_A":
                return span_a
            if operand.name == "ICHIMOKU_SPAN_B":
                return span_b
            if operand.name == "ICHIMOKU_CLOUD_TOP":
                return pd.concat([span_a, span_b], axis=1).max(axis=1)
            return pd.concat([span_a, span_b], axis=1).min(axis=1)
        if operand.name == "BB_PCT":
            bb = bollinger_frame(close, int(operand.period or 20), float(operand.std_dev or 2.0))
            width = (bb["upper"] - bb["lower"]).replace(0, np.nan)
            return (close - bb["lower"]) / width
        if operand.name == "GREEN_CANDLE":
            return (close > self.frame["open"].astype(float)).astype(float)
        if operand.name == "RED_CANDLE":
            return (close < self.frame["open"].astype(float)).astype(float)
        if operand.name == "DOJI":
            candle_range = (high - low).replace(0, np.nan)
            body = (close - self.frame["open"].astype(float)).abs()
            return ((body / candle_range) <= 0.1).astype(float)
        if operand.name == "GRAVESTONE_DOJI":
            candle_range = (high - low).replace(0, np.nan)
            body = (close - self.frame["open"].astype(float)).abs()
            upper = high - self.frame[["open", "close"]].max(axis=1).astype(float)
            lower = self.frame[["open", "close"]].min(axis=1).astype(float) - low
            return ((body / candle_range <= 0.1) & (upper / candle_range >= 0.6) & (lower / candle_range <= 0.15)).astype(float)
        if operand.name == "HAMMER":
            candle_range = (high - low).replace(0, np.nan)
            body = (close - self.frame["open"].astype(float)).abs()
            upper = high - self.frame[["open", "close"]].max(axis=1).astype(float)
            lower = self.frame[["open", "close"]].min(axis=1).astype(float) - low
            return ((lower >= body * 2) & (upper <= body) & (body / candle_range <= 0.45)).astype(float)
        if operand.name == "INVERTED_HAMMER":
            candle_range = (high - low).replace(0, np.nan)
            body = (close - self.frame["open"].astype(float)).abs()
            upper = high - self.frame[["open", "close"]].max(axis=1).astype(float)
            lower = self.frame[["open", "close"]].min(axis=1).astype(float) - low
            return ((upper >= body * 2) & (lower <= body) & (body / candle_range <= 0.45)).astype(float)
        if operand.name == "THREE_WHITE_SOLDIERS":
            green = close > self.frame["open"].astype(float)
            higher_close = close > close.shift(1)
            return (green & green.shift(1) & green.shift(2) & higher_close & higher_close.shift(1)).astype(float)
        if operand.name == "THREE_BLACK_CROWS":
            red = close < self.frame["open"].astype(float)
            lower_close = close < close.shift(1)
            return (red & red.shift(1) & red.shift(2) & lower_close & lower_close.shift(1)).astype(float)
        return _series_or_nan(self.frame)


def overlay_payload(frame: pd.DataFrame) -> dict[str, list[dict[str, Any]]]:
    """EMA / Supertrend overlays plus RSI pane values for the technicals chart."""
    close = frame["close"].astype(float)
    high = frame["high"].astype(float)
    low = frame["low"].astype(float)
    ema20 = ema(close, 20)
    ema50 = ema(close, 50)
    rsi14 = rsi(close, 14)
    st = supertrend_frame(high, low, close, 10, 3.0)

    def _points(series: pd.Series) -> list[dict[str, Any]]:
        points = []
        for ts, value in series.items():
            if pd.isna(value):
                continue
            stamp = pd.Timestamp(ts)
            points.append({"time": int(stamp.tz_convert("UTC").timestamp()) if stamp.tzinfo else int(stamp.timestamp()), "value": float(value)})
        return points

    return {
        "ema20": _points(ema20),
        "ema50": _points(ema50),
        "rsi": _points(rsi14),
        "supertrend": _points(st["value"]),
    }
