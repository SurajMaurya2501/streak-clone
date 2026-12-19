"""Chartink-style rule scanner, ready-made screens, and multi-timeframe technicals."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from backtester import evaluate_condition, evaluate_rules
from data_service import DataServiceError, get_ohlcv, get_option_chain, resolve_symbol
from database import SavedScan, Watchlist, WatchlistSymbol, init_db, session_scope, utcnow
from indicators import IndicatorCache, bollinger_frame, classic_pivots, ema, macd_frame, overlay_payload, rsi, sma, supertrend_frame
from models import FundamentalOperand, MathOperand, Operand, RuleGroup, SavedScanCreate, ScanDefinition, ScanRequest, StrategyDefinition
from strategies import load_definition, parse_definition

IST = ZoneInfo("Asia/Kolkata")
router = APIRouter(tags=["scanner"])

NIFTY50 = [
    "RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY", "SBIN", "BHARTIARTL", "ITC",
    "LT", "HINDUNILVR", "KOTAKBANK", "AXISBANK", "BAJFINANCE", "ASIANPAINT", "MARUTI",
    "SUNPHARMA", "TITAN", "ULTRACEMCO", "NTPC", "POWERGRID", "M&M", "HCLTECH", "WIPRO",
    "TATASTEEL", "JSWSTEEL", "ADANIENT", "ADANIPORTS", "ONGC", "COALINDIA", "NESTLEIND",
    "BAJAJFINSV", "BAJAJ-AUTO", "TECHM", "TATAMOTORS", "HDFCLIFE", "SBILIFE", "BRITANNIA",
    "CIPLA", "DRREDDY", "EICHERMOT", "GRASIM", "HEROMOTOCO", "HINDALCO", "INDUSINDBK",
    "APOLLOHOSP", "BPCL", "DIVISLAB", "TATACONSUM", "SHRIRAMFIN", "BEL",
]
BANKNIFTY = [
    "HDFCBANK", "ICICIBANK", "SBIN", "KOTAKBANK", "AXISBANK", "INDUSINDBK", "BANKBARODA",
    "PNB", "FEDERALBNK", "IDFCFIRSTB", "AUBANK", "BANDHANBNK",
]
FNO = sorted(set(NIFTY50 + BANKNIFTY + [
    "DLF", "PFC", "RECLTD", "HAL", "IRCTC", "VEDL", "GAIL", "IOC", "CANBK", "TVSMOTOR",
    "SIEMENS", "PIDILITIND", "HAVELLS", "DABUR", "GODREJCP", "AMBUJACEM", "ICICIPRULI",
]))

BASKETS: dict[str, list[str]] = {
    "NIFTY50": NIFTY50,
    "NIFTY100": sorted(set(NIFTY50 + ["ZOMATO", "TRENT", "JIOFIN", "BAJAJHLDNG"])),
    "NIFTY200": sorted(set(NIFTY50 + FNO)),
    "NIFTY500": sorted(set(NIFTY50 + FNO)),
    "BANKNIFTY": BANKNIFTY,
    "NIFTY_AND_BANKNIFTY": sorted(set(NIFTY50 + BANKNIFTY)),
    "FNO": FNO,
    "ALL_INDICES": ["NIFTY", "BANKNIFTY", "FINNIFTY", "NIFTYIT", "NIFTYNEXT50", "MIDCPNIFTY"],
    "BROAD_INDICES": ["NIFTY", "NIFTYNEXT50", "MIDCPNIFTY", "NIFTYIT"],
    "INDICES": ["NIFTY", "BANKNIFTY", "FINNIFTY"],
    "MIDCAP50": ["TRENT", "INDIGO", "POLYCAB", "BSE", "PERSISTENT", "DIXON", "COFORGE", "MOTHERSON", "LODHA", "HDFCAMC"],
    "MIDCAP150": ["TRENT", "INDIGO", "POLYCAB", "BSE", "PERSISTENT", "DIXON", "COFORGE", "MOTHERSON", "LODHA", "HDFCAMC"],
    "MIDCAP_SELECT": ["TRENT", "BSE", "PERSISTENT", "COFORGE", "POLYCAB"],
    "SMALLCAP50": ["RVNL", "IRFC", "SUZLON", "NBCC", "NCC", "HUDCO", "IDBI", "PNBHOUSING", "MMTC", "RAILTEL"],
    "SMALLCAP100": ["RVNL", "IRFC", "SUZLON", "NBCC", "NCC", "HUDCO", "IDBI", "PNBHOUSING", "MMTC", "RAILTEL"],
    "SMALLCAP250": ["RVNL", "IRFC", "SUZLON", "NBCC", "NCC", "HUDCO", "IDBI", "PNBHOUSING", "MMTC", "RAILTEL"],
    "LIQUID": ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "ITC", "LT"],
    "IT": ["TCS", "INFY", "HCLTECH", "WIPRO", "TECHM", "LTIM", "PERSISTENT", "COFORGE"],
    "AUTO": ["MARUTI", "M&M", "TATAMOTORS", "BAJAJ-AUTO", "EICHERMOT", "HEROMOTOCO", "TVSMOTOR"],
    "PHARMA": ["SUNPHARMA", "CIPLA", "DRREDDY", "DIVISLAB", "AUROPHARMA", "LUPIN", "TORNTPHARM"],
    "METAL": ["TATASTEEL", "JSWSTEEL", "HINDALCO", "VEDL", "JINDALSTEL", "SAIL", "NMDC"],
    "ETFS": ["NIFTYBEES", "BANKBEES", "ITBEES", "GOLDBEES", "SILVERBEES", "MON100"],
    "GOLD_ETFS": ["GOLDBEES", "GOLD1", "KOTAKGOLD", "HDFCGOLD"],
    "SILVER_ETFS": ["SILVERBEES", "SILVER1", "KOTAKSILVR"],
    "GSEC_BONDS": ["SDL26BEES", "GILT5YBEES", "BHARATBOND"],
    "WATCHLIST": [],
}

SCAN_LOOKBACK = {"1m": 5, "5m": 20, "15m": 40, "1h": 90, "1D": 400, "1W": 900, "1M": 1800}
FUNDAMENTAL_CACHE_TTL = timedelta(hours=6)
FUNDAMENTAL_CACHE: dict[str, tuple[datetime, dict[str, float | None]]] = {}


def _cond(left: dict[str, Any], operator: str, right: dict[str, Any]) -> dict[str, Any]:
    return {"left_operand": left, "operator": operator, "right_operand": right}


def _price(name: str, offset: int = 0) -> dict[str, Any]:
    return {"type": "price", "name": name, "offset": offset}


def _const(value: float) -> dict[str, Any]:
    return {"type": "constant", "value": value}


def _ind(name: str, **kwargs: Any) -> dict[str, Any]:
    payload = {"type": "indicator", "name": name, **kwargs}
    return payload


PRESETS: list[dict[str, Any]] = [
    {
        "id": "rsi-oversold",
        "label": "RSI Oversold",
        "group": "Momentum",
        "scan": {"name": "RSI Oversold", "timeframe": "1D", "filters": {"logic": "AND", "conditions": [_cond(_ind("RSI", period=14), "<", _const(30))]}},
    },
    {
        "id": "rsi-overbought",
        "label": "RSI Overbought",
        "group": "Momentum",
        "scan": {"name": "RSI Overbought", "timeframe": "1D", "filters": {"logic": "AND", "conditions": [_cond(_ind("RSI", period=14), ">", _const(70))]}},
    },
    {
        "id": "rsi-ob-os",
        "label": "RSI Overbought or Oversold",
        "group": "Momentum",
        "scan": {
            "name": "RSI Overbought or Oversold",
            "timeframe": "1D",
            "filters": {
                "logic": "OR",
                "conditions": [_cond(_ind("RSI", period=14), ">", _const(70)), _cond(_ind("RSI", period=14), "<", _const(30))],
            },
        },
    },
    {
        "id": "macd-bull-cross",
        "label": "Bullish MACD Signal Cross",
        "group": "Momentum",
        "scan": {
            "name": "Bullish MACD Signal Cross",
            "timeframe": "1D",
            "filters": {"logic": "AND", "conditions": [_cond(_ind("MACD", field="macd"), "CROSS_ABOVE", _ind("MACD", field="signal"))]},
        },
    },
    {
        "id": "macd-bear-cross",
        "label": "Bearish MACD Signal Cross",
        "group": "Momentum",
        "scan": {
            "name": "Bearish MACD Signal Cross",
            "timeframe": "1D",
            "filters": {"logic": "AND", "conditions": [_cond(_ind("MACD", field="macd"), "CROSS_BELOW", _ind("MACD", field="signal"))]},
        },
    },
    {
        "id": "stoch-bull",
        "label": "Stochastic %K crossed above %D",
        "group": "Momentum",
        "scan": {
            "name": "Stochastic bullish cross",
            "timeframe": "1D",
            "filters": {"logic": "AND", "conditions": [_cond(_ind("STOCH", period=14, field="k"), "CROSS_ABOVE", _ind("STOCH", period=14, field="d"))]},
        },
    },
    {
        "id": "golden-cross",
        "label": "Golden Cross",
        "group": "Trend",
        "scan": {
            "name": "Golden Cross",
            "timeframe": "1D",
            "filters": {"logic": "AND", "conditions": [_cond(_ind("SMA", period=50), "CROSS_ABOVE", _ind("SMA", period=200))]},
        },
    },
    {
        "id": "death-cross",
        "label": "Death Cross",
        "group": "Trend",
        "scan": {
            "name": "Death Cross",
            "timeframe": "1D",
            "filters": {"logic": "AND", "conditions": [_cond(_ind("SMA", period=50), "CROSS_BELOW", _ind("SMA", period=200))]},
        },
    },
    {
        "id": "uptrend",
        "label": "Stocks in uptrend",
        "group": "Trend",
        "scan": {
            "name": "Uptrend",
            "timeframe": "1D",
            "filters": {
                "logic": "AND",
                "conditions": [
                    _cond(_price("CLOSE"), ">", _ind("SMA", period=50)),
                    _cond(_ind("SMA", period=50), ">", _ind("SMA", period=200)),
                ],
            },
        },
    },
    {
        "id": "downtrend",
        "label": "Stocks in downtrend",
        "group": "Trend",
        "scan": {
            "name": "Downtrend",
            "timeframe": "1D",
            "filters": {
                "logic": "AND",
                "conditions": [
                    _cond(_price("CLOSE"), "<", _ind("SMA", period=50)),
                    _cond(_ind("SMA", period=50), "<", _ind("SMA", period=200)),
                ],
            },
        },
    },
    {
        "id": "close-above-200",
        "label": "Close crossed above SMA 200",
        "group": "Trend",
        "scan": {
            "name": "Close crossed above SMA 200",
            "timeframe": "1D",
            "filters": {"logic": "AND", "conditions": [_cond(_price("CLOSE"), "CROSS_ABOVE", _ind("SMA", period=200))]},
        },
    },
    {
        "id": "supertrend-buy",
        "label": "Close crossed above Supertrend",
        "group": "Trend",
        "scan": {
            "name": "Supertrend buy",
            "timeframe": "1D",
            "filters": {"logic": "AND", "conditions": [_cond(_price("CLOSE"), "CROSS_ABOVE", _ind("SUPERTREND", period=10, multiplier=3))]},
        },
    },
    {
        "id": "gap-up",
        "label": "Gap up",
        "group": "Price action",
        "scan": {"name": "Gap up", "timeframe": "1D", "filters": {"logic": "AND", "conditions": [_cond(_price("OPEN"), ">", _price("HIGH", 1))]}},
    },
    {
        "id": "gap-down",
        "label": "Gap down",
        "group": "Price action",
        "scan": {"name": "Gap down", "timeframe": "1D", "filters": {"logic": "AND", "conditions": [_cond(_price("OPEN"), "<", _price("LOW", 1))]}},
    },
    {
        "id": "near-52w-high",
        "label": "Near 52-week high",
        "group": "Breakout",
        "scan": {
            "name": "Near 52-week high",
            "timeframe": "1D",
            "filters": {"logic": "AND", "conditions": [_cond(_price("CLOSE"), ">=", _ind("MAX", period=252, source="HIGH", offset=1))]},
        },
    },
    {
        "id": "near-52w-low",
        "label": "Near 52-week low",
        "group": "Breakout",
        "scan": {
            "name": "Near 52-week low",
            "timeframe": "1D",
            "filters": {"logic": "AND", "conditions": [_cond(_price("CLOSE"), "<=", _ind("MIN", period=252, source="LOW", offset=1))]},
        },
    },
    {
        "id": "volume-spike",
        "label": "Volume spike",
        "group": "Volume",
        "scan": {
            "name": "Volume spike",
            "timeframe": "1D",
            "filters": {
                "logic": "AND",
                "conditions": [
                    _cond(
                        _ind("VOLUME"),
                        ">",
                        {
                            "type": "math",
                            "operator": "*",
                            "left": _ind("VOLUME_SMA", period=20),
                            "right": _const(2),
                        },
                    )
                ],
            },
        },
    },
    {
        "id": "rising-volume",
        "label": "Price up with rising volume",
        "group": "Volume",
        "scan": {
            "name": "Rising price and volume",
            "timeframe": "1D",
            "filters": {
                "logic": "AND",
                "conditions": [
                    _cond(_price("CLOSE"), ">", _price("CLOSE", 1)),
                    _cond(_ind("VOLUME"), ">", _ind("VOLUME", offset=1)),
                ],
            },
        },
    },
    {
        "id": "nr7",
        "label": "NR7 narrow range",
        "group": "Price action",
        "scan": {
            "name": "NR7",
            "timeframe": "1D",
            "filters": {"logic": "AND", "conditions": [_cond(_ind("RANGE"), "<=", _ind("MIN", period=7, source="RANGE"))]},
        },
    },
    {
        "id": "inside-bar",
        "label": "Inside bar",
        "group": "Price action",
        "scan": {
            "name": "Inside bar",
            "timeframe": "1D",
            "filters": {
                "logic": "AND",
                "conditions": [
                    _cond(_price("HIGH"), "<", _price("HIGH", 1)),
                    _cond(_price("LOW"), ">", _price("LOW", 1)),
                ],
            },
        },
    },
    {
        "id": "open-high",
        "label": "Open = High",
        "group": "Intraday",
        "scan": {
            "name": "Open equals High",
            "timeframe": "1D",
            "filters": {
                "logic": "AND",
                "conditions": [_cond(_price("OPEN"), ">=", _price("HIGH")), _cond(_price("OPEN"), "<=", _price("HIGH"))],
            },
        },
    },
    {
        "id": "open-low",
        "label": "Open = Low",
        "group": "Intraday",
        "scan": {
            "name": "Open equals Low",
            "timeframe": "1D",
            "filters": {
                "logic": "AND",
                "conditions": [_cond(_price("OPEN"), ">=", _price("LOW")), _cond(_price("OPEN"), "<=", _price("LOW"))],
            },
        },
    },
    {
        "id": "doji",
        "label": "Doji",
        "group": "Candlestick",
        "scan": {
            "name": "Doji",
            "timeframe": "1D",
            "filters": {"logic": "AND", "conditions": [_cond(_ind("DOJI"), ">", _const(0.5))]},
        },
    },
    {
        "id": "hammer",
        "label": "Hammer",
        "group": "Candlestick",
        "scan": {"name": "Hammer", "timeframe": "1D", "filters": {"logic": "AND", "conditions": [_cond(_ind("HAMMER"), ">", _const(0.5))]}},
    },
    {
        "id": "inverted-hammer",
        "label": "Inverted Hammer",
        "group": "Candlestick",
        "scan": {"name": "Inverted Hammer", "timeframe": "1D", "filters": {"logic": "AND", "conditions": [_cond(_ind("INVERTED_HAMMER"), ">", _const(0.5))]}},
    },
    {
        "id": "gravestone-doji",
        "label": "Gravestone Doji",
        "group": "Candlestick",
        "scan": {"name": "Gravestone Doji", "timeframe": "1D", "filters": {"logic": "AND", "conditions": [_cond(_ind("GRAVESTONE_DOJI"), ">", _const(0.5))]}},
    },
    {
        "id": "three-black-crows",
        "label": "Three Black Crows",
        "group": "Candlestick",
        "scan": {"name": "Three Black Crows", "timeframe": "1D", "filters": {"logic": "AND", "conditions": [_cond(_ind("THREE_BLACK_CROWS"), ">", _const(0.5))]}},
    },
    {
        "id": "green-candle",
        "label": "Green Candle",
        "group": "Candlestick",
        "scan": {"name": "Green Candle", "timeframe": "15m", "filters": {"logic": "AND", "conditions": [_cond(_ind("GREEN_CANDLE"), ">", _const(0.5))]}},
    },
    {
        "id": "bullish-engulfing",
        "label": "Bullish engulfing",
        "group": "Candlestick",
        "scan": {
            "name": "Bullish engulfing",
            "timeframe": "1D",
            "filters": {
                "logic": "AND",
                "conditions": [
                    _cond(_price("CLOSE"), ">", _price("OPEN")),
                    _cond(_price("CLOSE", 1), "<", _price("OPEN", 1)),
                    _cond(_price("OPEN"), "<=", _price("CLOSE", 1)),
                    _cond(_price("CLOSE"), ">=", _price("OPEN", 1)),
                ],
            },
        },
    },
    {
        "id": "bearish-engulfing",
        "label": "Bearish engulfing",
        "group": "Candlestick",
        "scan": {
            "name": "Bearish engulfing",
            "timeframe": "1D",
            "filters": {
                "logic": "AND",
                "conditions": [
                    _cond(_price("CLOSE"), "<", _price("OPEN")),
                    _cond(_price("CLOSE", 1), ">", _price("OPEN", 1)),
                    _cond(_price("OPEN"), ">=", _price("CLOSE", 1)),
                    _cond(_price("CLOSE"), "<=", _price("OPEN", 1)),
                ],
            },
        },
    },
    {
        "id": "top-gainers",
        "label": "Top gainers (>2%)",
        "group": "Market",
        "scan": {"name": "Top gainers", "timeframe": "1D", "filters": {"logic": "AND", "conditions": [_cond(_ind("PCT_CHANGE", period=1), ">", _const(2))]}},
    },
    {
        "id": "top-losers",
        "label": "Top losers (<-2%)",
        "group": "Market",
        "scan": {"name": "Top losers", "timeframe": "1D", "filters": {"logic": "AND", "conditions": [_cond(_ind("PCT_CHANGE", period=1), "<", _const(-2))]}},
    },
    {
        "id": "bb-breakout",
        "label": "Close above upper Bollinger",
        "group": "Breakout",
        "scan": {
            "name": "Bollinger breakout",
            "timeframe": "1D",
            "filters": {"logic": "AND", "conditions": [_cond(_price("CLOSE"), ">", _ind("BBANDS", period=20, std_dev=2, field="upper"))]},
        },
    },
    {
        "id": "weekly-rsi",
        "label": "Weekly RSI oversold",
        "group": "Weekly / Monthly",
        "scan": {"name": "Weekly RSI oversold", "timeframe": "1W", "filters": {"logic": "AND", "conditions": [_cond(_ind("RSI", period=14), "<", _const(30))]}},
    },
]

class MagicFilterRequest(BaseModel):
    prompt: str = Field(min_length=2, max_length=256)
    timeframe: str | None = "1D"


def _fund(field: str) -> dict[str, Any]:
    return {"type": "fundamental", "field": field}


def _contains_any(text: str, tokens: list[str]) -> bool:
    return any(token in text for token in tokens)


def _parse_prompt_timeframe(prompt: str, fallback: str = "1D") -> tuple[str, str]:
    lower = prompt.lower()
    mapping = [
        ("15-min", "15m"),
        ("15 min", "15m"),
        ("5-min", "5m"),
        ("5 min", "5m"),
        ("1-hour", "1h"),
        ("1 hour", "1h"),
        ("hourly", "1h"),
        ("weekly", "1W"),
        ("monthly", "1M"),
        ("daily", "1D"),
    ]
    for token, tf in mapping:
        if token in lower:
            return tf, lower.replace(token, "").strip()
    return fallback, lower


def _magic_scan(prompt: str, timeframe_hint: str | None = "1D") -> ScanDefinition:
    timeframe, text = _parse_prompt_timeframe(prompt, timeframe_hint or "1D")
    conditions: list[dict[str, Any]] = []
    logic = "AND"
    if " or " in text:
        logic = "OR"

    up_match = re.search(r"up\s+(\d+(?:\.\d+)?)\s*%", text)
    if up_match:
        conditions.append(_cond(_ind("PCT_CHANGE", period=1), ">", _const(float(up_match.group(1)))))
    down_match = re.search(r"down\s+(\d+(?:\.\d+)?)\s*%", text)
    if down_match:
        conditions.append(_cond(_ind("PCT_CHANGE", period=1), "<", _const(-abs(float(down_match.group(1))))))

    if _contains_any(text, ["high volume", "volume spike"]):
        conditions.append(
            _cond(
                _ind("VOLUME"),
                ">",
                {"type": "math", "operator": "*", "left": _ind("VOLUME_SMA", period=20), "right": _const(1.8)},
            )
        )

    cons_red = re.search(r"consecutive\s+(\d+)\s+red candles", text)
    if cons_red:
        n = max(2, min(8, int(cons_red.group(1))))
        for idx in range(n):
            conditions.append(_cond(_ind("RED_CANDLE", offset=idx), ">", _const(0.5)))

    if "green candle" in text:
        conditions.append(_cond(_ind("GREEN_CANDLE"), ">", _const(0.5)))
    if "red candle" in text:
        conditions.append(_cond(_ind("RED_CANDLE"), ">", _const(0.5)))
    if "hammer" in text and "inverted" not in text:
        conditions.append(_cond(_ind("HAMMER"), ">", _const(0.5)))
    if "inverted hammer" in text:
        conditions.append(_cond(_ind("INVERTED_HAMMER"), ">", _const(0.5)))
    if "gravestone doji" in text:
        conditions.append(_cond(_ind("GRAVESTONE_DOJI"), ">", _const(0.5)))
    elif "doji" in text:
        conditions.append(_cond(_ind("DOJI"), ">", _const(0.5)))
    if "three black" in text or "three crows" in text:
        conditions.append(_cond(_ind("THREE_BLACK_CROWS"), ">", _const(0.5)))
    if "three white" in text or "three soldiers" in text:
        conditions.append(_cond(_ind("THREE_WHITE_SOLDIERS"), ">", _const(0.5)))

    if "52 week high" in text:
        conditions.append(_cond(_price("CLOSE"), ">=", _ind("MAX", period=252, source="HIGH", offset=1)))
    if "52 week low" in text:
        conditions.append(_cond(_price("CLOSE"), "<=", _ind("MIN", period=252, source="LOW", offset=1)))
    if "supertrend" in text:
        conditions.append(_cond(_price("CLOSE"), ">", _ind("SUPERTREND", period=10, multiplier=3.0)))
    if "macd positive" in text:
        conditions.append(_cond(_ind("MACD", field="hist"), ">", _const(0)))

    sma_uptrend = re.search(r"sma\s*(\d+)\s+in uptrend since last\s+(\d+)", text)
    if sma_uptrend:
        period = int(sma_uptrend.group(1))
        bars = int(sma_uptrend.group(2))
        conditions.append(_cond(_ind("SMA", period=period), ">", _ind("SMA", period=period, offset=bars)))

    eps_gt = re.search(r"eps\s+greater than\s+(-?\d+(?:\.\d+)?)", text)
    if eps_gt:
        conditions.append(_cond(_fund("EPS"), ">", _const(float(eps_gt.group(1)))))
    yoy_sales = re.search(r"yoy sales\s+greater than\s+(-?\d+(?:\.\d+)?)\s*%", text)
    if yoy_sales:
        conditions.append(_cond(_fund("REVENUE_YOY_PCT"), ">", _const(float(yoy_sales.group(1)))))

    if not conditions:
        raise ValueError(
            "Could not parse this prompt yet. Try phrases like: 'hammer', 'up 4% + high volume', 'consecutive 5 red candles on 5-min', 'EPS greater than 0'."
        )

    scan = {
        "name": prompt.strip()[:80],
        "timeframe": timeframe,
        "filters": {"logic": logic, "conditions": conditions},
    }
    return ScanDefinition.model_validate(scan)



def _watchlist_symbols(watchlist_id: int) -> list[str]:
    init_db()
    with session_scope() as session:
        watchlist = session.get(Watchlist, watchlist_id)
        if watchlist is None:
            raise HTTPException(status_code=404, detail="Watchlist not found")
        rows = session.execute(
            select(WatchlistSymbol.symbol).where(WatchlistSymbol.watchlist_id == watchlist_id)
        ).scalars()
        return list(rows)


def resolve_basket(payload: ScanRequest) -> list[str]:
    symbols = list(payload.symbols)
    if payload.basket:
        key = payload.basket.strip().upper()
        if key not in BASKETS:
            raise HTTPException(status_code=400, detail=f"Unknown basket '{payload.basket}'")
        symbols.extend(BASKETS[key])
    if payload.watchlist_id is not None:
        symbols.extend(_watchlist_symbols(payload.watchlist_id))
    unique: list[str] = []
    seen: set[str] = set()
    for item in symbols:
        canonical = resolve_symbol(item).canonical
        if canonical not in seen:
            unique.append(canonical)
            seen.add(canonical)
    if not unique:
        raise HTTPException(status_code=400, detail="Provide symbols, a basket, or a watchlist")
    return unique


def _pct_change(frame: pd.DataFrame) -> float:
    if len(frame) < 2:
        return 0.0
    prev = float(frame["close"].iloc[-2])
    last = float(frame["close"].iloc[-1])
    if prev == 0:
        return 0.0
    return round(((last - prev) / prev) * 100.0, 2)


def resample_ohlcv(frame: pd.DataFrame, rule: str) -> pd.DataFrame:
    if frame.empty:
        return frame
    grouped = frame.resample(rule).agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    )
    return grouped.dropna(subset=["open", "high", "low", "close"])


def load_scan_frame(symbol: str, timeframe: str) -> pd.DataFrame:
    end = datetime.now(IST)
    lookback = SCAN_LOOKBACK.get(timeframe, 400)
    start = end - timedelta(days=lookback)
    if timeframe in {"1W", "1M"}:
        daily = get_ohlcv(symbol, "1D", start=start, end=end, allow_network=True)
        return resample_ohlcv(daily, "W-FRI" if timeframe == "1W" else "ME")
    source_tf = timeframe if timeframe in {"1m", "5m", "15m", "1h", "1D"} else "1D"
    return get_ohlcv(symbol, source_tf, start=start, end=end, allow_network=True)


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        if isinstance(value, str) and not value.strip():
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _extract_yoy(series: pd.Series | None) -> float | None:
    if series is None or series.empty:
        return None
    clean = series.dropna()
    if len(clean) < 2:
        return None
    latest = float(clean.iloc[0])
    prev = float(clean.iloc[1])
    if prev == 0:
        return None
    return ((latest - prev) / abs(prev)) * 100.0


def fetch_fundamentals(symbol: str) -> dict[str, float | None]:
    now = datetime.now(IST)
    cached = FUNDAMENTAL_CACHE.get(symbol)
    if cached and now - cached[0] < FUNDAMENTAL_CACHE_TTL:
        return cached[1]

    payload: dict[str, float | None] = {
        "EPS": None,
        "PE": None,
        "MARKET_CAP": None,
        "BOOK_VALUE": None,
        "PB": None,
        "DIVIDEND_YIELD": None,
        "REVENUE": None,
        "NET_INCOME": None,
        "REVENUE_YOY_PCT": None,
        "NET_INCOME_YOY_PCT": None,
    }
    try:
        import yfinance as yf

        resolved = resolve_symbol(symbol)
        ticker = yf.Ticker(resolved.yf_ticker if not resolved.is_index else "^NSEI")
        info = ticker.info or {}
        payload["EPS"] = _as_float(info.get("trailingEps") or info.get("forwardEps"))
        payload["PE"] = _as_float(info.get("trailingPE") or info.get("forwardPE"))
        payload["MARKET_CAP"] = _as_float(info.get("marketCap"))
        payload["BOOK_VALUE"] = _as_float(info.get("bookValue"))
        payload["PB"] = _as_float(info.get("priceToBook"))
        dy = _as_float(info.get("dividendYield"))
        payload["DIVIDEND_YIELD"] = (dy * 100.0) if dy is not None and dy <= 1 else dy

        financials = ticker.financials
        if financials is not None and not financials.empty:
            revenue = financials.loc["Total Revenue"] if "Total Revenue" in financials.index else None
            net_income = financials.loc["Net Income"] if "Net Income" in financials.index else None
            if revenue is not None and not revenue.empty:
                payload["REVENUE"] = _as_float(revenue.iloc[0])
                payload["REVENUE_YOY_PCT"] = _extract_yoy(revenue)
            if net_income is not None and not net_income.empty:
                payload["NET_INCOME"] = _as_float(net_income.iloc[0])
                payload["NET_INCOME_YOY_PCT"] = _extract_yoy(net_income)
    except Exception:
        pass

    FUNDAMENTAL_CACHE[symbol] = (now, payload)
    return payload


def operand_uses_fundamentals(operand: Operand) -> bool:
    if isinstance(operand, FundamentalOperand):
        return True
    if isinstance(operand, MathOperand):
        return operand_uses_fundamentals(operand.left) or (
            operand.right is not None and operand_uses_fundamentals(operand.right)
        )
    return False


def rules_need_fundamentals(rules: RuleGroup) -> bool:
    for condition in rules.conditions:
        if operand_uses_fundamentals(condition.left_operand) or operand_uses_fundamentals(condition.right_operand):
            return True
    return False


def scan_symbol(symbol: str, rules: RuleGroup, timeframe: str, include_fundamentals: bool = False) -> dict[str, Any] | None:
    frame = load_scan_frame(symbol, timeframe)
    if frame.empty or len(frame) < 5:
        return None
    fundamentals = fetch_fundamentals(symbol) if include_fundamentals else None
    cache = IndicatorCache(frame, fundamentals=fundamentals)
    matched = bool(evaluate_rules(cache, rules).iloc[-1])
    triggered = []
    for condition in rules.conditions:
        left = cache.snapshot(condition.left_operand)
        right = cache.snapshot(condition.right_operand)
        triggered.append(
            {
                "left": left,
                "operator": condition.operator,
                "right": right,
                "passed": bool(evaluate_condition(cache, condition).iloc[-1]),
            }
        )
    last = frame.iloc[-1]
    close = frame["close"].astype(float)
    rsi14 = rsi(close, 14).dropna()
    sma20 = sma(close, 20).dropna()
    high_252 = float(frame["high"].astype(float).tail(252).max())
    low_252 = float(frame["low"].astype(float).tail(252).min())
    last_close = float(last["close"])
    return {
        "symbol": symbol,
        "matched": matched,
        "open": round(float(last["open"]), 2),
        "high": round(float(last["high"]), 2),
        "low": round(float(last["low"]), 2),
        "ltp": round(last_close, 2),
        "close": round(last_close, 2),
        "change_pct": _pct_change(frame),
        "volume": float(last["volume"]),
        "rsi": round(float(rsi14.iloc[-1]), 2) if not rsi14.empty else None,
        "sma20": round(float(sma20.iloc[-1]), 2) if not sma20.empty else None,
        "high_52w": round(high_252, 2),
        "low_52w": round(low_252, 2),
        "timestamp": pd.Timestamp(frame.index[-1]).isoformat(),
        "conditions": triggered,
        "fundamentals": fundamentals or {},
    }


def _score_label(value: float, buy_if_below: float | None = None, sell_if_above: float | None = None) -> str:
    if buy_if_below is not None and value < buy_if_below:
        return "BUY"
    if sell_if_above is not None and value > sell_if_above:
        return "SELL"
    return "NEUTRAL"


def technical_summary(frame: pd.DataFrame) -> dict[str, Any]:
    close = frame["close"].astype(float)
    high = frame["high"].astype(float)
    low = frame["low"].astype(float)
    last = float(close.iloc[-1])
    votes: list[dict[str, Any]] = []

    ma_windows = [("SMA", 20, sma(close, 20)), ("SMA", 50, sma(close, 50)), ("EMA", 20, ema(close, 20)), ("EMA", 50, ema(close, 50))]
    for name, period, series in ma_windows:
        value = float(series.dropna().iloc[-1]) if series.notna().any() else None
        if value is None:
            continue
        signal = "BUY" if last > value else "SELL"
        votes.append({"name": f"{name} {period}", "value": round(value, 2), "signal": signal})

    rsi14 = rsi(close, 14).dropna()
    if not rsi14.empty:
        value = float(rsi14.iloc[-1])
        signal = "BUY" if value < 30 else "SELL" if value > 70 else "NEUTRAL"
        votes.append({"name": "RSI 14", "value": round(value, 2), "signal": signal})

    macd = macd_frame(close, 12, 26, 9).dropna()
    if not macd.empty:
        hist = float(macd["hist"].iloc[-1])
        votes.append({"name": "MACD", "value": round(hist, 4), "signal": "BUY" if hist > 0 else "SELL"})

    st = supertrend_frame(high, low, close, 10, 3).dropna()
    if not st.empty:
        direction = float(st["direction"].iloc[-1])
        votes.append(
            {
                "name": "Supertrend",
                "value": round(float(st["value"].iloc[-1]), 2),
                "signal": "BUY" if direction > 0 else "SELL",
            }
        )

    bb = bollinger_frame(close, 20, 2).dropna()
    if not bb.empty:
        lower = float(bb["lower"].iloc[-1])
        upper = float(bb["upper"].iloc[-1])
        signal = "BUY" if last < lower else "SELL" if last > upper else "NEUTRAL"
        votes.append({"name": "Bollinger", "value": round(float(bb["mid"].iloc[-1]), 2), "signal": signal})

    buys = sum(1 for vote in votes if vote["signal"] == "BUY")
    sells = sum(1 for vote in votes if vote["signal"] == "SELL")
    neutrals = sum(1 for vote in votes if vote["signal"] == "NEUTRAL")
    if buys > sells + 1:
        gauge = "BUY"
    elif sells > buys + 1:
        gauge = "SELL"
    else:
        gauge = "NEUTRAL"
    score = 50 + int(((buys - sells) / max(len(votes), 1)) * 50)
    return {
        "gauge": gauge,
        "score": max(0, min(100, score)),
        "buys": buys,
        "sells": sells,
        "neutrals": neutrals,
        "votes": votes,
    }


def multi_timeframe_table(symbol: str) -> list[dict[str, Any]]:
    rows = []
    end = datetime.now(IST)
    for timeframe, days in (("15m", 20), ("1h", 60), ("1D", 250)):
        try:
            frame = get_ohlcv(symbol, timeframe, start=end - timedelta(days=days), end=end, allow_network=True)
        except DataServiceError:
            continue
        if frame.empty:
            continue
        close = frame["close"].astype(float)
        last = float(close.iloc[-1])
        sma20 = sma(close, 20).dropna()
        ema20 = ema(close, 20).dropna()
        rsi14 = rsi(close, 14).dropna()
        rows.append(
            {
                "timeframe": timeframe,
                "close": round(last, 2),
                "sma20": round(float(sma20.iloc[-1]), 2) if not sma20.empty else None,
                "ema20": round(float(ema20.iloc[-1]), 2) if not ema20.empty else None,
                "rsi14": round(float(rsi14.iloc[-1]), 2) if not rsi14.empty else None,
                "trend": "UP" if not ema20.empty and last >= float(ema20.iloc[-1]) else "DOWN",
            }
        )
    return rows


def resolve_scan_rules(payload: ScanRequest) -> tuple[str, str, RuleGroup]:
    if payload.scan is not None:
        scan = payload.scan
        return scan.name, payload.timeframe or scan.timeframe, scan.filters
    strategy = parse_definition(payload.definition) if payload.definition else load_definition(int(payload.strategy_id))
    return strategy.name, payload.timeframe or strategy.timeframe, strategy.entry_rules


@router.get("/api/scanner/baskets")
def list_baskets():
    return {"baskets": [{"id": key, "symbols": values, "count": len(values)} for key, values in BASKETS.items()]}


@router.get("/api/scanner/presets")
def list_presets():
    return {"presets": PRESETS}


@router.post("/api/scanner/magic")
def magic_filters(payload: MagicFilterRequest):
    try:
        scan = _magic_scan(payload.prompt, payload.timeframe)
        return {"scan": scan.model_dump()}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/scanner/saved")
def list_saved_scans():
    init_db()
    with session_scope() as session:
        rows = session.execute(select(SavedScan).order_by(SavedScan.updated_at.desc())).scalars().all()
        return {
            "scans": [
                {
                    "id": row.id,
                    "name": row.name,
                    "scan": json.loads(row.definition),
                    "updated_at": row.updated_at.isoformat(),
                }
                for row in rows
            ]
        }


@router.post("/api/scanner/saved")
def save_scan(payload: SavedScanCreate):
    init_db()
    now = utcnow()
    with session_scope() as session:
        row = SavedScan(name=payload.name.strip(), definition=payload.scan.model_dump_json(), created_at=now, updated_at=now)
        session.add(row)
        session.flush()
        return {"id": row.id, "name": row.name, "scan": payload.scan.model_dump()}


@router.delete("/api/scanner/saved/{scan_id}")
def delete_saved_scan(scan_id: int):
    init_db()
    with session_scope() as session:
        row = session.get(SavedScan, scan_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Saved scan not found")
        session.delete(row)
    return {"ok": True, "id": scan_id}


@router.post("/api/scanner/scan")
def api_scan(payload: ScanRequest):
    try:
        name, timeframe, rules = resolve_scan_rules(payload)
        symbols = resolve_basket(payload)
        include_fundamentals = rules_need_fundamentals(rules)
        matches = []
        scanned = []
        errors = []
        for symbol in symbols:
            try:
                row = scan_symbol(symbol, rules, timeframe, include_fundamentals=include_fundamentals)
                if row is None:
                    errors.append({"symbol": symbol, "message": "No candles"})
                    continue
                scanned.append(row)
                if row["matched"]:
                    matches.append(row)
            except Exception as exc:  # noqa: BLE001
                errors.append({"symbol": symbol, "message": str(exc)})
        matches.sort(key=lambda item: item["change_pct"], reverse=True)
        return {
            "timeframe": timeframe,
            "strategy": name,
            "scanned": len(scanned),
            "matched": len(matches),
            "results": matches,
            "all": scanned,
            "errors": errors,
        }
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/technicals/{symbol}")
def api_technicals(
    symbol: str,
    timeframe: str = Query("1D"),
    include_options: bool = Query(False),
):
    try:
        resolved = resolve_symbol(symbol)
        tf = timeframe if timeframe in {"1m", "5m", "15m", "1h", "1D"} else "1D"
        end = datetime.now(IST)
        frame = get_ohlcv(
            resolved.canonical,
            tf,
            start=end - timedelta(days=SCAN_LOOKBACK[tf] if tf != "1D" else 365),
            end=end,
            allow_network=True,
        )
        daily = frame if tf == "1D" else get_ohlcv(resolved.canonical, "1D", start=end - timedelta(days=30), end=end)
        pivots = None
        if len(daily) >= 2:
            prev = daily.iloc[-2]
            pivots = classic_pivots(float(prev["high"]), float(prev["low"]), float(prev["close"]))
            pivots = {key: round(value, 2) for key, value in pivots.items()}
        last = frame.iloc[-1]
        payload = {
            "symbol": resolved.canonical,
            "timeframe": tf,
            "ltp": round(float(last["close"]), 2),
            "change_pct": _pct_change(frame),
            "candles": [
                {
                    "time": int(pd.Timestamp(ts).tz_convert("UTC").timestamp()) if pd.Timestamp(ts).tzinfo else int(pd.Timestamp(ts).timestamp()),
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": float(row["volume"]),
                }
                for ts, row in frame.iterrows()
            ],
            "overlays": overlay_payload(frame),
            "summary": technical_summary(frame),
            "multi_timeframe": multi_timeframe_table(resolved.canonical),
            "pivots": pivots,
        }
        if include_options:
            try:
                payload["option_chain"] = get_option_chain(resolved.canonical)
            except Exception as exc:  # noqa: BLE001
                payload["option_chain_error"] = str(exc)
        return payload
    except DataServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
