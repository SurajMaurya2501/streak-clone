"""Local market data engine: cached NSE OHLCV, basket sync, and option chains.

Fetch order for candles:
1. Serve a complete SQLite cache hit with no network I/O.
2. Otherwise fetch missing ranges from ``openchart``.
3. If OpenChart returns no bars (current NSE charting requires GET + encoded tokens),
   query the same public NSE charting endpoints directly.
4. Fall back to ``yfinance`` (``.NS`` / index tickers) on adapter failure.

Option chains prefer ``nse`` (NseIndiaApi) and fall back to ``nsepython``.
All remote calls are serialized behind per-source rate limiters.
"""
from __future__ import annotations

import base64
import json
import logging
import random
import threading
import time
import urllib.parse
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

import pandas as pd
from fastapi import APIRouter, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from database import (
    Candle,
    Instrument,
    OptionChainSnapshot,
    SyncLog,
    Watchlist,
    WatchlistSymbol,
    init_db,
    session_scope,
    utcnow,
)

logger = logging.getLogger("data_service")

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc

SUPPORTED_TIMEFRAMES = ("1m", "5m", "15m", "1h", "1D")
TIMEFRAME_ALIASES = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "1h": "1h",
    "60m": "1h",
    "1d": "1D",
    "1D": "1D",
    "d": "1D",
}
OPENCHART_INTERVAL = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h", "1D": "1d"}
NSE_CHART_INTERVAL = {
    "1m": ("I", 60),
    "5m": ("I", 300),
    "15m": ("I", 900),
    "1h": ("I", 3600),
    "1D": ("D", 1),
}
YF_INTERVAL = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "60m", "1D": "1d"}
NSE_CHART_HOSTS = (
    "https://charting.nseindia.com",
    "https://charting.nseindia.in",
)

# Conservative vendor history windows so chunked requests stay inside free limits.
YF_MAX_LOOKBACK_DAYS = {"1m": 7, "5m": 59, "15m": 59, "1h": 729, "1D": 3650}
CHUNK_DAYS = {"1m": 5, "5m": 20, "15m": 30, "1h": 60, "1D": 365}
STALE_AFTER = {
    "1m": timedelta(minutes=3),
    "5m": timedelta(minutes=10),
    "15m": timedelta(minutes=25),
    "1h": timedelta(hours=2),
    # Daily bars stay valid across weekends and short market holidays.
    "1D": timedelta(days=5),
}

INDEX_CANONICAL = {
    "NIFTY": "NIFTY 50",
    "NIFTY50": "NIFTY 50",
    "NIFTY 50": "NIFTY 50",
    "^NSEI": "NIFTY 50",
    "BANKNIFTY": "NIFTY BANK",
    "NIFTYBANK": "NIFTY BANK",
    "NIFTY BANK": "NIFTY BANK",
    "^NSEBANK": "NIFTY BANK",
    "FINNIFTY": "NIFTY FIN SERVICE",
    "NIFTY FIN SERVICE": "NIFTY FIN SERVICE",
    "^CNXFIN": "NIFTY FIN SERVICE",
    "MIDCPNIFTY": "NIFTY MID SELECT",
    "NIFTY MID SELECT": "NIFTY MID SELECT",
    "NIFTYIT": "NIFTY IT",
    "NIFTY IT": "NIFTY IT",
    "^CNXIT": "NIFTY IT",
    "NIFTYNEXT50": "NIFTY NEXT 50",
    "NIFTY NEXT 50": "NIFTY NEXT 50",
    "^NSMIDCP": "NIFTY NEXT 50",
}

YF_INDEX_TICKERS = {
    "NIFTY 50": "^NSEI",
    "NIFTY BANK": "^NSEBANK",
    "NIFTY FIN SERVICE": "^CNXFIN",
    "NIFTY MID SELECT": "^NSEMDCP50",
    "NIFTY IT": "^CNXIT",
    "NIFTY NEXT 50": "^NSMIDCP",
}

OPTION_INDEX_KEYS = {
    "NIFTY 50": "nifty",
    "NIFTY BANK": "banknifty",
    "NIFTY FIN SERVICE": "finnifty",
    "NIFTY IT": "niftyit",
}

DEFAULT_LOOKBACK_DAYS = {"1m": 5, "5m": 30, "15m": 60, "1h": 180, "1D": 365}
OPTION_CHAIN_TTL = timedelta(seconds=45)
MAX_RETRIES = 3


class DataServiceError(Exception):
    """Base error for market-data failures."""


class SymbolNotFoundError(DataServiceError):
    pass


class RateLimitError(DataServiceError):
    pass


class CacheMissError(DataServiceError):
    pass


@dataclass(frozen=True)
class ResolvedSymbol:
    canonical: str
    segment: str
    openchart_symbol: str
    yf_ticker: str
    is_index: bool
    option_key: str


class RateLimiter:
    """Serialize calls and enforce a minimum gap, with jitter after retries."""

    def __init__(self, min_interval: float) -> None:
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self.min_interval - (now - self._last)
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()


OPENCHART_LIMITER = RateLimiter(0.45)
YFINANCE_LIMITER = RateLimiter(0.55)
NSE_LIMITER = RateLimiter(0.40)
_PROVIDER_LOCK = threading.Lock()
_openchart_client = None
_nse_client = None
_charting_session = None
_charting_cookies_ready = False
_token_cache: dict[tuple[str, str], dict[str, str]] = {}


def normalize_timeframe(timeframe: str) -> str:
    key = (timeframe or "").strip()
    resolved = TIMEFRAME_ALIASES.get(key) or TIMEFRAME_ALIASES.get(key.lower())
    if resolved not in SUPPORTED_TIMEFRAMES:
        raise DataServiceError(
            f"Unsupported timeframe '{timeframe}'. Use one of: {', '.join(SUPPORTED_TIMEFRAMES)}"
        )
    return resolved


def _clean_token(symbol: str) -> str:
    token = (symbol or "").strip().upper()
    for suffix in (".NS", ".BO", "-EQ", ".NSE"):
        if token.endswith(suffix):
            token = token[: -len(suffix)]
    return token.replace("_", " ").strip()


def resolve_symbol(symbol: str) -> ResolvedSymbol:
    token = _clean_token(symbol)
    if not token:
        raise SymbolNotFoundError("Symbol is required")

    index_name = INDEX_CANONICAL.get(token) or INDEX_CANONICAL.get(token.replace(" ", ""))
    if index_name:
        return ResolvedSymbol(
            canonical=index_name,
            segment="IDX",
            openchart_symbol=index_name,
            yf_ticker=YF_INDEX_TICKERS[index_name],
            is_index=True,
            option_key=OPTION_INDEX_KEYS.get(index_name, index_name),
        )

    equity = token.replace(" ", "")
    return ResolvedSymbol(
        canonical=equity,
        segment="EQ",
        openchart_symbol=equity,
        yf_ticker=f"{equity}.NS",
        is_index=False,
        option_key=equity,
    )


def _to_ist(value: datetime | pd.Timestamp | str | int | None, default: datetime) -> datetime:
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(int(value), tz=UTC).astimezone(IST)
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize(IST)
    else:
        ts = ts.tz_convert(IST)
    return ts.to_pydatetime()


def _unix_seconds(ts: pd.Timestamp | datetime) -> int:
    stamp = pd.Timestamp(ts)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize(IST)
    return int(stamp.tz_convert(UTC).timestamp())


def _now_ist() -> datetime:
    return datetime.now(IST)


def _is_rate_limited(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(token in text for token in ("429", "rate limit", "too many requests", "quota"))


def _is_permanent_adapter_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(
        token in text
        for token in ("returned no candles", "401", "unauthorized", "403", "forbidden", "404")
    )


def _retry(operation, limiter: RateLimiter, label: str, attempts: int = MAX_RETRIES):
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        limiter.wait()
        try:
            return operation()
        except Exception as exc:  # noqa: BLE001 - adapters raise mixed HTTP/library errors
            last_error = exc
            rate_limited = _is_rate_limited(exc)
            wait_for = (1.2 * (2 ** (attempt - 1))) + random.uniform(0.05, 0.35)
            if rate_limited:
                wait_for = max(wait_for, 2.5 * attempt)
            logger.warning("%s failed (attempt %s/%s): %s", label, attempt, attempts, exc)
            if attempt == attempts or _is_permanent_adapter_error(exc):
                break
            time.sleep(wait_for)
    if last_error and _is_rate_limited(last_error):
        raise RateLimitError(f"{label} hit a rate limit: {last_error}") from last_error
    raise DataServiceError(f"{label} failed: {last_error}") from last_error


def _empty_ohlcv() -> pd.DataFrame:
    frame = pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    frame.index = pd.DatetimeIndex([], tz=IST, name="timestamp")
    return frame


def _standardize_ohlcv(frame: pd.DataFrame) -> pd.DataFrame:
    if frame is None or frame.empty:
        return _empty_ohlcv()

    data = frame.copy()
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = [str(col[0]) for col in data.columns]
    data.columns = [str(col).strip().lower().replace(" ", "_") for col in data.columns]
    if "close" in data.columns:
        data = data.drop(columns=[col for col in ("adj_close", "adjclose") if col in data.columns])
    data = data.loc[:, ~pd.Index(data.columns).duplicated()]
    rename = {
        "adj_close": "close",
        "adjclose": "close",
        "vol": "volume",
        "datetime": "timestamp",
        "date": "timestamp",
        "time": "timestamp",
    }
    data = data.rename(columns=rename)

    if isinstance(data.index, pd.DatetimeIndex):
        data = data.drop(columns=[col for col in ("timestamp", "time", "date", "datetime") if col in data.columns])
    elif "timestamp" in data.columns:
        data["timestamp"] = pd.to_datetime(data["timestamp"], utc=False)
        data = data.set_index("timestamp")
    else:
        data.index = pd.to_datetime(data.index, utc=False)

    if data.index.tz is None:
        data.index = data.index.tz_localize(IST)
    else:
        data.index = data.index.tz_convert(IST)
    data.index.name = "timestamp"

    required = ["open", "high", "low", "close"]
    missing = [col for col in required if col not in data.columns]
    if missing:
        raise DataServiceError(f"OHLCV payload missing columns: {missing}")
    if "volume" not in data.columns:
        data["volume"] = 0.0

    out = data[required + ["volume"]].apply(pd.to_numeric, errors="coerce")
    out = out.dropna(subset=required)
    out = out[~out.index.duplicated(keep="last")].sort_index()
    out["volume"] = out["volume"].fillna(0.0)
    return out


def _get_openchart():
    global _openchart_client
    with _PROVIDER_LOCK:
        if _openchart_client is None:
            try:
                from openchart import NSEData
            except ImportError as exc:
                raise DataServiceError("openchart is not installed") from exc
            _openchart_client = NSEData()
        return _openchart_client


def _get_nse_client():
    global _nse_client
    with _PROVIDER_LOCK:
        if _nse_client is None:
            try:
                from nse import NSE
            except ImportError as exc:
                raise DataServiceError("nse (NseIndiaApi) is not installed") from exc
            download_dir = str(Path(__file__).resolve().parent / "data")
            _nse_client = NSE(download_folder=download_dir)
        return _nse_client


def _daterange_chunks(start: datetime, end: datetime, days: int) -> Iterable[tuple[datetime, datetime]]:
    cursor = start
    step = timedelta(days=max(days, 1))
    while cursor < end:
        nxt = min(cursor + step, end)
        yield cursor, nxt
        cursor = nxt


def _openchart_search(resolved: ResolvedSymbol) -> dict[str, str] | None:
    client = _get_openchart()

    def _search():
        return client.search(resolved.openchart_symbol, segment=resolved.segment)

    try:
        result = _retry(_search, OPENCHART_LIMITER, f"openchart.search({resolved.canonical})")
    except DataServiceError:
        return None
    if result is None or getattr(result, "empty", True):
        return None

    rows = result.copy()
    rows.columns = [str(col).strip().lower() for col in rows.columns]
    symbol_col = "symbol" if "symbol" in rows.columns else rows.columns[0]
    target = resolved.openchart_symbol.upper()
    exact = rows[rows[symbol_col].astype(str).str.upper().isin({target, f"{target}-EQ", target.replace(" ", "")})]
    chosen = exact.iloc[0] if not exact.empty else rows.iloc[0]
    payload = {
        "symbol": str(chosen.get("symbol", resolved.openchart_symbol)),
        "scripcode": str(chosen.get("scripcode", "") or ""),
        "type": str(chosen.get("type", "Index" if resolved.is_index else "Equity")),
    }
    return payload


def fetch_openchart(resolved: ResolvedSymbol, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
    client = _get_openchart()
    interval = OPENCHART_INTERVAL[timeframe]
    frames: list[pd.DataFrame] = []
    meta = _openchart_search(resolved)

    for chunk_start, chunk_end in _daterange_chunks(start, end, CHUNK_DAYS[timeframe]):
        def _fetch(cs=chunk_start, ce=chunk_end):
            if meta and meta.get("scripcode"):
                return client.historical_direct(
                    token=meta["scripcode"],
                    symbol=meta["symbol"],
                    symbol_type=meta["type"],
                    start=cs.replace(tzinfo=None),
                    end=ce.replace(tzinfo=None),
                    interval=interval,
                )
            symbols_to_try = [resolved.openchart_symbol]
            if resolved.segment == "EQ":
                symbols_to_try.append(f"{resolved.openchart_symbol}-EQ")
            last = _empty_ohlcv()
            for candidate in symbols_to_try:
                last = client.historical(
                    candidate,
                    segment=resolved.segment,
                    start=cs.replace(tzinfo=None),
                    end=ce.replace(tzinfo=None),
                    interval=interval,
                )
                if last is not None and not last.empty:
                    return last
            return last

        raw = _retry(
            _fetch,
            OPENCHART_LIMITER,
            f"openchart.historical({resolved.canonical},{timeframe})",
            attempts=1,
        )
        frames.append(_standardize_ohlcv(raw))

    if not frames:
        return _empty_ohlcv()
    combined = pd.concat(frames)
    combined = combined[~combined.index.duplicated(keep="last")].sort_index()
    if combined.empty:
        raise DataServiceError(f"openchart returned no candles for {resolved.canonical} {timeframe}")
    return combined


def _encode_nse_token(token: str) -> str:
    raw = f"{token}-{datetime.now(IST).strftime('%d%m%Y')}"
    return urllib.parse.quote(base64.b64encode(raw.encode("utf-8")).decode("utf-8"))


def _get_charting_session():
    global _charting_session
    import requests

    with _PROVIDER_LOCK:
        if _charting_session is None:
            session = requests.Session()
            session.headers.update(
                {
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
                    ),
                    "Accept": "application/json, text/plain, */*",
                    "Accept-Language": "en-US,en;q=0.9",
                    "Referer": "https://charting.nseindia.com/",
                    "Origin": "https://charting.nseindia.com",
                }
            )
            _charting_session = session
        return _charting_session


def _charting_get(path: str, params: dict[str, Any]) -> dict[str, Any]:
    global _charting_cookies_ready
    session = _get_charting_session()
    last_error: Exception | None = None
    for host in NSE_CHART_HOSTS:
        try:
            if not _charting_cookies_ready:
                session.get(host + "/", timeout=10)
                _charting_cookies_ready = True
            response = session.get(host + path, params=params, timeout=15)
            if response.status_code == 429:
                raise RateLimitError(f"NSE charting rate-limited {path}")
            response.raise_for_status()
            payload = response.json()
            if isinstance(payload, dict):
                return payload
        except RateLimitError:
            raise
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            logger.warning("NSE charting %s%s failed: %s", host, path, exc)
    raise DataServiceError(f"NSE charting request failed for {path}: {last_error}")


def _charting_search(resolved: ResolvedSymbol) -> dict[str, str]:
    cache_key = (resolved.canonical, resolved.segment)
    cached = _token_cache.get(cache_key)
    if cached:
        return cached

    query = resolved.openchart_symbol
    payload = _retry(
        lambda: _charting_get("/v1/exchanges/symbolsDynamic", {"symbol": query, "segment": resolved.segment}),
        OPENCHART_LIMITER,
        f"nse.charting.search({resolved.canonical})",
    )
    rows = payload.get("data") or []
    if not rows:
        raise SymbolNotFoundError(f"No NSE charting match for {resolved.canonical}")

    target = resolved.openchart_symbol.upper()
    preferred = {target, f"{target}-EQ", target.replace(" ", "")}

    def _score(row: dict[str, Any]) -> tuple[int, int]:
        symbol = str(row.get("symbol", "")).upper()
        exact = 0 if symbol in preferred else 1
        series = 0 if symbol.endswith("-EQ") or resolved.is_index else 1
        return exact, series

    chosen = sorted(rows, key=_score)[0]
    meta = {
        "symbol": str(chosen.get("symbol") or resolved.openchart_symbol),
        "scripcode": str(chosen.get("scripcode") or ""),
        "type": str(chosen.get("type") or ("Index" if resolved.is_index else "Equity")),
    }
    if not meta["scripcode"]:
        raise SymbolNotFoundError(f"NSE charting returned no token for {resolved.canonical}")
    _token_cache[cache_key] = meta
    return meta


def _charting_rows_to_frame(rows: list[dict[str, Any]], timeframe: str) -> pd.DataFrame:
    if not rows:
        return _empty_ohlcv()
    frame = pd.DataFrame(rows)
    if "time" not in frame.columns:
        raise DataServiceError("NSE charting payload missing time column")
    # NSE encodes IST wall-clock values as UTC epoch milliseconds.
    stamps = pd.to_datetime(frame["time"], unit="ms", utc=True).dt.tz_localize(None).dt.tz_localize(IST)
    frame = frame.drop(columns=["time"]).set_index(stamps)
    frame.index.name = "timestamp"
    out = _standardize_ohlcv(frame)
    if timeframe != "1D" and not out.empty:
        session_open = datetime.strptime("09:15", "%H:%M").time()
        session_close = datetime.strptime("15:30", "%H:%M").time()
        times = out.index.tz_convert(IST).time
        out = out[(times >= session_open) & (times <= session_close)]
    return out


def fetch_nse_charting(resolved: ResolvedSymbol, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
    meta = _charting_search(resolved)
    chart_type, time_interval = NSE_CHART_INTERVAL[timeframe]
    frames: list[pd.DataFrame] = []

    for chunk_start, chunk_end in _daterange_chunks(start, end, CHUNK_DAYS[timeframe]):
        def _fetch(cs=chunk_start, ce=chunk_end):
            params = {
                "token": _encode_nse_token(meta["scripcode"]),
                "fromDate": int(cs.timestamp()),
                "toDate": int(ce.timestamp()),
                "symbol": meta["symbol"],
                "symbolType": meta["type"],
                "chartType": chart_type,
                "timeInterval": time_interval,
            }
            payload = _charting_get("/v1/charts/symbolHistoricalData", params)
            rows = payload.get("data") or []
            if not rows:
                # Token encoding is date-based; retry once with a fresh encoding.
                params["token"] = _encode_nse_token(meta["scripcode"])
                payload = _charting_get("/v1/charts/symbolHistoricalData", params)
                rows = payload.get("data") or []
            return rows

        rows = _retry(
            _fetch,
            OPENCHART_LIMITER,
            f"nse.charting.historical({resolved.canonical},{timeframe})",
        )
        frames.append(_charting_rows_to_frame(rows, timeframe))

    if not frames:
        return _empty_ohlcv()
    combined = pd.concat(frames)
    combined = combined[~combined.index.duplicated(keep="last")].sort_index()
    if combined.empty:
        raise DataServiceError(f"NSE charting returned no candles for {resolved.canonical} {timeframe}")
    return combined


def fetch_yfinance(resolved: ResolvedSymbol, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
    try:
        import yfinance as yf
    except ImportError as exc:
        raise DataServiceError("yfinance is not installed") from exc

    interval = YF_INTERVAL[timeframe]
    max_lookback = YF_MAX_LOOKBACK_DAYS[timeframe]
    earliest = _now_ist() - timedelta(days=max_lookback)
    clipped_start = max(start, earliest)
    if clipped_start >= end:
        raise DataServiceError(
            f"yfinance cannot serve {timeframe} history that far back for {resolved.canonical}"
        )

    frames: list[pd.DataFrame] = []
    ticker = yf.Ticker(resolved.yf_ticker)
    for chunk_start, chunk_end in _daterange_chunks(clipped_start, end, min(CHUNK_DAYS[timeframe], max_lookback)):
        def _fetch(cs=chunk_start, ce=chunk_end):
            # yfinance end is exclusive; add a day so the last session is included.
            return ticker.history(
                start=cs.date().isoformat(),
                end=(ce + timedelta(days=1)).date().isoformat(),
                interval=interval,
                auto_adjust=False,
                actions=False,
            )

        raw = _retry(_fetch, YFINANCE_LIMITER, f"yfinance.history({resolved.yf_ticker},{timeframe})")
        frames.append(_standardize_ohlcv(raw))

    if not frames:
        return _empty_ohlcv()
    combined = pd.concat(frames)
    combined = combined[~combined.index.duplicated(keep="last")].sort_index()
    combined = combined[(combined.index >= pd.Timestamp(clipped_start)) & (combined.index <= pd.Timestamp(end))]
    if combined.empty:
        raise DataServiceError(f"yfinance returned no candles for {resolved.yf_ticker} {timeframe}")
    return combined


def _persist_instrument(resolved: ResolvedSymbol, meta: dict[str, str] | None = None) -> None:
    with session_scope() as session:
        row = session.get(Instrument, resolved.canonical)
        if row is None:
            row = Instrument(symbol=resolved.canonical)
            session.add(row)
        row.name = resolved.canonical
        row.segment = resolved.segment
        row.openchart_symbol = resolved.openchart_symbol
        row.yf_ticker = resolved.yf_ticker
        if meta:
            row.scripcode = meta.get("scripcode") or row.scripcode
            row.symbol_type = meta.get("type") or row.symbol_type
        row.updated_at = utcnow()


def upsert_candles(symbol: str, timeframe: str, frame: pd.DataFrame, source: str) -> int:
    if frame is None or frame.empty:
        return 0
    rows = []
    now = utcnow()
    for ts, row in frame.iterrows():
        rows.append(
            {
                "symbol": symbol,
                "timeframe": timeframe,
                "ts": _unix_seconds(ts),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
                "source": source,
                "updated_at": now,
            }
        )
    if not rows:
        return 0

    with session_scope() as session:
        stmt = sqlite_insert(Candle).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol", "timeframe", "ts"],
            set_={
                "open": stmt.excluded.open,
                "high": stmt.excluded.high,
                "low": stmt.excluded.low,
                "close": stmt.excluded.close,
                "volume": stmt.excluded.volume,
                "source": stmt.excluded.source,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        session.execute(stmt)
    return len(rows)


def load_cached_candles(
    symbol: str,
    timeframe: str,
    start: datetime | None = None,
    end: datetime | None = None,
) -> pd.DataFrame:
    with session_scope() as session:
        stmt = select(Candle).where(Candle.symbol == symbol, Candle.timeframe == timeframe)
        if start is not None:
            stmt = stmt.where(Candle.ts >= _unix_seconds(start))
        if end is not None:
            stmt = stmt.where(Candle.ts <= _unix_seconds(end))
        stmt = stmt.order_by(Candle.ts.asc())
        records = [
            {
                "timestamp": datetime.fromtimestamp(item.ts, tz=UTC).astimezone(IST),
                "open": item.open,
                "high": item.high,
                "low": item.low,
                "close": item.close,
                "volume": item.volume,
            }
            for item in session.execute(stmt).scalars().all()
        ]

    if not records:
        return _empty_ohlcv()

    frame = pd.DataFrame(records)
    frame = frame.set_index("timestamp")
    frame.index = pd.DatetimeIndex(frame.index, tz=IST)
    return frame


def _cache_covers(frame: pd.DataFrame, start: datetime, end: datetime, timeframe: str) -> bool:
    if frame.empty:
        return False
    first = frame.index.min().to_pydatetime()
    last = frame.index.max().to_pydatetime()
    slack = {
        "1m": timedelta(minutes=2),
        "5m": timedelta(minutes=6),
        "15m": timedelta(minutes=16),
        "1h": timedelta(hours=1, minutes=5),
        "1D": timedelta(days=5),
    }[timeframe]
    return first <= start + slack and last >= end - slack


def _missing_ranges(
    cached: pd.DataFrame,
    start: datetime,
    end: datetime,
    timeframe: str,
) -> list[tuple[datetime, datetime]]:
    if cached.empty:
        return [(start, end)]

    ranges: list[tuple[datetime, datetime]] = []
    first = cached.index.min().to_pydatetime()
    last = cached.index.max().to_pydatetime()
    if first > start + timedelta(minutes=1):
        ranges.append((start, first))

    stale_cutoff = _now_ist() - STALE_AFTER[timeframe]
    refresh_from = last
    if end >= stale_cutoff:
        # Re-fetch a small overlap so the latest incomplete bar can be replaced.
        overlap = {
            "1m": timedelta(minutes=15),
            "5m": timedelta(hours=1),
            "15m": timedelta(hours=3),
            "1h": timedelta(hours=8),
            "1D": timedelta(days=5),
        }[timeframe]
        refresh_from = max(start, last - overlap)
        ranges.append((refresh_from, end))
    elif last < end - timedelta(minutes=1):
        ranges.append((last, end))
    return ranges


def get_ohlcv(
    symbol: str,
    timeframe: str = "1D",
    start: datetime | str | None = None,
    end: datetime | str | None = None,
    *,
    allow_network: bool = True,
    force_refresh: bool = False,
) -> pd.DataFrame:
    """Return OHLCV candles, preferring SQLite and filling gaps from remote adapters."""
    init_db()
    resolved = resolve_symbol(symbol)
    tf = normalize_timeframe(timeframe)
    end_dt = _to_ist(end, _now_ist())
    default_start = end_dt - timedelta(days=DEFAULT_LOOKBACK_DAYS[tf])
    start_dt = _to_ist(start, default_start)
    if start_dt >= end_dt:
        raise DataServiceError("start must be earlier than end")

    cached = load_cached_candles(resolved.canonical, tf, start_dt, end_dt)
    if not force_refresh and _cache_covers(cached, start_dt, end_dt, tf):
        last = cached.index.max().to_pydatetime()
        if last >= end_dt - STALE_AFTER[tf] or end_dt < _now_ist() - STALE_AFTER[tf]:
            return cached

    if not allow_network:
        if cached.empty:
            raise CacheMissError(
                f"No cached candles for {resolved.canonical} {tf}. Sync the symbol before offline use."
            )
        return cached

    ranges = [(start_dt, end_dt)] if force_refresh or cached.empty else _missing_ranges(cached, start_dt, end_dt, tf)
    source_used = "cache"
    last_error: Exception | None = None

    for range_start, range_end in ranges:
        fetched = _empty_ohlcv()
        try:
            fetched = fetch_openchart(resolved, tf, range_start, range_end)
            source_used = "openchart"
        except Exception as openchart_error:  # noqa: BLE001
            last_error = openchart_error
            logger.warning("openchart failed for %s %s: %s", resolved.canonical, tf, openchart_error)
            try:
                fetched = fetch_nse_charting(resolved, tf, range_start, range_end)
                source_used = "nse-charting"
            except Exception as charting_error:  # noqa: BLE001
                last_error = charting_error
                logger.warning("NSE charting fallback failed for %s %s: %s", resolved.canonical, tf, charting_error)
                try:
                    fetched = fetch_yfinance(resolved, tf, range_start, range_end)
                    source_used = "yfinance"
                except Exception as yf_error:  # noqa: BLE001
                    last_error = yf_error
                    logger.error("yfinance fallback failed for %s %s: %s", resolved.canonical, tf, yf_error)
                    fetched = _empty_ohlcv()

        if not fetched.empty:
            upsert_candles(resolved.canonical, tf, fetched, source_used)
            _persist_instrument(resolved)

    result = load_cached_candles(resolved.canonical, tf, start_dt, end_dt)
    if result.empty:
        raise DataServiceError(
            f"Unable to load {resolved.canonical} {tf}: {last_error or 'no data returned'}"
        )
    return result


def _watchlist_symbols(watchlist_id: int | None, watchlist_name: str | None) -> list[str]:
    with session_scope() as session:
        stmt = select(Watchlist)
        if watchlist_id is not None:
            stmt = stmt.where(Watchlist.id == watchlist_id)
        elif watchlist_name:
            stmt = stmt.where(Watchlist.name == watchlist_name)
        else:
            return []
        watchlist = session.execute(stmt).scalar_one_or_none()
        if watchlist is None:
            raise DataServiceError("Watchlist not found")
        rows = session.execute(
            select(WatchlistSymbol.symbol).where(WatchlistSymbol.watchlist_id == watchlist.id)
        ).scalars()
        return list(rows)


def sync_symbols(
    symbols: list[str],
    timeframes: list[str] | None = None,
    start: datetime | str | None = None,
    end: datetime | str | None = None,
    lookback_days: int | None = None,
) -> list[dict[str, Any]]:
    """Incrementally refresh latest candles for a basket. Failures stay isolated per symbol."""
    init_db()
    tfs = [normalize_timeframe(tf) for tf in (timeframes or ["1D"])]
    results: list[dict[str, Any]] = []

    for raw_symbol in symbols:
        try:
            resolved = resolve_symbol(raw_symbol)
        except DataServiceError as exc:
            results.append({"symbol": raw_symbol, "status": "error", "message": str(exc)})
            continue

        for tf in tfs:
            started = utcnow()
            end_dt = _to_ist(end, _now_ist())
            days = lookback_days or DEFAULT_LOOKBACK_DAYS[tf]
            start_dt = _to_ist(start, end_dt - timedelta(days=days))
            status = "ok"
            message = ""
            bars = 0
            source = ""
            try:
                before = load_cached_candles(resolved.canonical, tf)
                frame = get_ohlcv(
                    resolved.canonical,
                    tf,
                    start=start_dt,
                    end=end_dt,
                    allow_network=True,
                    force_refresh=False,
                )
                after_count = 0 if frame.empty else len(frame)
                bars = after_count
                if not before.empty and not frame.empty:
                    source = "cache+refresh"
                else:
                    source = "remote"
                message = f"{after_count} bars available"
            except Exception as exc:  # noqa: BLE001
                status = "error"
                message = str(exc)
                logger.exception("Sync failed for %s %s", resolved.canonical, tf)

            with session_scope() as session:
                session.add(
                    SyncLog(
                        symbol=resolved.canonical,
                        timeframe=tf,
                        status=status,
                        bars_upserted=bars,
                        source=source,
                        message=message,
                        started_at=started,
                        finished_at=utcnow(),
                    )
                )
            results.append(
                {
                    "symbol": resolved.canonical,
                    "timeframe": tf,
                    "status": status,
                    "bars": bars,
                    "source": source,
                    "message": message,
                }
            )
    return results


def _num(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _leg_from_nse(leg: dict[str, Any] | None) -> dict[str, float]:
    payload = leg or {}
    return {
        "oi": _num(payload.get("openInterest", payload.get("oi"))),
        "change_oi": _num(
            payload.get("changeinOpenInterest", payload.get("change_oi", payload.get("chg")))
        ),
        "volume": _num(payload.get("totalTradedVolume", payload.get("volume"))),
        "iv": _num(payload.get("impliedVolatility", payload.get("iv"))),
        "ltp": _num(payload.get("lastPrice", payload.get("last"))),
        "change": _num(payload.get("change", payload.get("chg"))),
    }


def _normalize_raw_chain(
    symbol: str,
    raw: dict[str, Any],
    expiry: str | None,
    source: str,
) -> dict[str, Any]:
    records = raw.get("records") or raw
    rows = records.get("data") or raw.get("data") or []
    expiry_dates = records.get("expiryDates") or raw.get("expiryDates") or []
    selected_expiry = expiry or (expiry_dates[0] if expiry_dates else "")
    underlying = _num(records.get("underlyingValue", raw.get("underlyingValue")))
    timestamp = records.get("timestamp") or raw.get("timestamp") or ""

    strikes: list[dict[str, Any]] = []
    total_ce_oi = 0.0
    total_pe_oi = 0.0

    for row in rows:
        row_expiry = row.get("expiryDate") or row.get("expiryDates") or selected_expiry
        if selected_expiry and row_expiry and str(row_expiry) != str(selected_expiry):
            continue
        ce = _leg_from_nse(row.get("CE") if isinstance(row.get("CE"), dict) else None)
        pe = _leg_from_nse(row.get("PE") if isinstance(row.get("PE"), dict) else None)
        if ce["oi"] == 0 and pe["oi"] == 0 and not row.get("CE") and not row.get("PE"):
            # nsepython compiled rows sometimes flatten CALLS_/PUTS_ columns.
            ce = {
                "oi": _num(row.get("CALLS_OI")),
                "change_oi": _num(row.get("CALLS_Chng in OI")),
                "volume": _num(row.get("CALLS_Volume")),
                "iv": _num(row.get("CALLS_IV")),
                "ltp": _num(row.get("CALLS_LTP")),
                "change": _num(row.get("CALLS_Net Chng")),
            }
            pe = {
                "oi": _num(row.get("PUTS_OI")),
                "change_oi": _num(row.get("PUTS_Chng in OI")),
                "volume": _num(row.get("PUTS_Volume")),
                "iv": _num(row.get("PUTS_IV")),
                "ltp": _num(row.get("PUTS_LTP")),
                "change": _num(row.get("PUTS_Net Chng")),
            }
        strike = _num(row.get("strikePrice", row.get("Strike Price")))
        if strike <= 0:
            continue
        pcr = round(pe["oi"] / ce["oi"], 4) if ce["oi"] else None
        total_ce_oi += ce["oi"]
        total_pe_oi += pe["oi"]
        strikes.append(
            {
                "strike": strike,
                "ce_oi": ce["oi"],
                "ce_change_oi": ce["change_oi"],
                "ce_volume": ce["volume"],
                "ce_iv": ce["iv"],
                "ce_ltp": ce["ltp"],
                "pe_oi": pe["oi"],
                "pe_change_oi": pe["change_oi"],
                "pe_volume": pe["volume"],
                "pe_iv": pe["iv"],
                "pe_ltp": pe["ltp"],
                "pcr": pcr,
            }
        )

    strikes.sort(key=lambda item: item["strike"])
    pcr = round(total_pe_oi / total_ce_oi, 4) if total_ce_oi else None
    atm = None
    if strikes and underlying:
        atm = min(strikes, key=lambda item: abs(item["strike"] - underlying))["strike"]

    return {
        "symbol": symbol,
        "expiry": selected_expiry,
        "expiry_dates": expiry_dates,
        "timestamp": timestamp,
        "underlying": underlying or None,
        "atm": atm,
        "pcr": pcr,
        "ce_oi_total": total_ce_oi,
        "pe_oi_total": total_pe_oi,
        "source": source,
        "strikes": strikes,
    }


def _parse_expiry(expiry: str | None) -> date | None:
    if not expiry:
        return None
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d-%b-%y"):
        try:
            return datetime.strptime(expiry, fmt).date()
        except ValueError:
            continue
    raise DataServiceError(f"Unrecognized expiry format '{expiry}'. Use DD-MMM-YYYY or YYYY-MM-DD.")


def _fetch_option_chain_nse(resolved: ResolvedSymbol, expiry: str | None) -> dict[str, Any]:
    client = _get_nse_client()
    expiry_date = _parse_expiry(expiry)

    def _fetch():
        return client.option_chain(resolved.option_key, expiry_date=expiry_date)

    raw = _retry(_fetch, NSE_LIMITER, f"nse.option_chain({resolved.option_key})")
    if not isinstance(raw, dict) or not raw:
        raise DataServiceError("NseIndiaApi returned an empty option chain")
    return _normalize_raw_chain(resolved.canonical, raw, expiry, "nse")


def _fetch_option_chain_nsepython(resolved: ResolvedSymbol, expiry: str | None) -> dict[str, Any]:
    try:
        from nsepython import option_chain
    except ImportError as exc:
        raise DataServiceError("nsepython is not installed") from exc

    nsepython_symbol = {
        "NIFTY 50": "NIFTY",
        "NIFTY BANK": "BANKNIFTY",
        "NIFTY FIN SERVICE": "FINNIFTY",
        "NIFTY IT": "NIFTYIT",
    }.get(resolved.canonical, resolved.canonical)

    def _fetch():
        return option_chain(nsepython_symbol)

    raw = _retry(_fetch, NSE_LIMITER, f"nsepython.option_chain({nsepython_symbol})")
    if not isinstance(raw, dict) or not raw:
        raise DataServiceError("nsepython returned an empty option chain")
    return _normalize_raw_chain(resolved.canonical, raw, expiry, "nsepython")


def _load_cached_chain(symbol: str, expiry: str) -> dict[str, Any] | None:
    with session_scope() as session:
        stmt = select(OptionChainSnapshot).where(OptionChainSnapshot.symbol == symbol)
        if expiry:
            stmt = stmt.where(OptionChainSnapshot.expiry == expiry)
        stmt = stmt.order_by(OptionChainSnapshot.fetched_at.desc())
        row = session.execute(stmt).scalars().first()
        if row is None:
            return None
        fetched = row.fetched_at
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=UTC)
        if utcnow() - fetched > OPTION_CHAIN_TTL:
            return None
        return json.loads(row.payload_json)


def _store_chain(payload: dict[str, Any]) -> None:
    expiry = payload.get("expiry") or ""
    with session_scope() as session:
        session.execute(
            delete(OptionChainSnapshot).where(
                OptionChainSnapshot.symbol == payload["symbol"],
                OptionChainSnapshot.expiry == expiry,
            )
        )
        session.add(
            OptionChainSnapshot(
                symbol=payload["symbol"],
                expiry=expiry,
                underlying=payload.get("underlying"),
                pcr=payload.get("pcr"),
                payload_json=json.dumps(payload),
                source=payload.get("source", ""),
                fetched_at=utcnow(),
            )
        )


def get_option_chain(
    symbol: str,
    expiry: str | None = None,
    *,
    allow_network: bool = True,
    force_refresh: bool = False,
) -> dict[str, Any]:
    init_db()
    resolved = resolve_symbol(symbol)
    cache_key_expiry = expiry or ""
    if not force_refresh:
        cached = _load_cached_chain(resolved.canonical, cache_key_expiry)
        if cached:
            cached["cached"] = True
            return cached

    if not allow_network:
        raise CacheMissError(f"No fresh option-chain cache for {resolved.canonical}")

    errors: list[str] = []
    for fetcher in (_fetch_option_chain_nse, _fetch_option_chain_nsepython):
        try:
            payload = fetcher(resolved, expiry)
            if payload.get("strikes"):
                payload["cached"] = False
                _store_chain(payload)
                return payload
            errors.append(f"{fetcher.__name__} returned no strikes")
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
            logger.warning("Option chain adapter failed for %s: %s", resolved.canonical, exc)

    raise DataServiceError(
        f"Unable to fetch option chain for {resolved.canonical}: {'; '.join(errors)}"
    )


def cache_status(symbol: str | None = None) -> list[dict[str, Any]]:
    init_db()
    with session_scope() as session:
        stmt = select(Candle.symbol, Candle.timeframe, Candle.ts).order_by(Candle.symbol, Candle.timeframe, Candle.ts)
        if symbol:
            stmt = stmt.where(Candle.symbol == resolve_symbol(symbol).canonical)
        rows = session.execute(stmt).all()

    grouped: dict[tuple[str, str], list[int]] = {}
    for item_symbol, timeframe, ts in rows:
        grouped.setdefault((item_symbol, timeframe), []).append(ts)

    summary = []
    for (item_symbol, timeframe), stamps in grouped.items():
        summary.append(
            {
                "symbol": item_symbol,
                "timeframe": timeframe,
                "bars": len(stamps),
                "start": datetime.fromtimestamp(min(stamps), tz=UTC).astimezone(IST).isoformat(),
                "end": datetime.fromtimestamp(max(stamps), tz=UTC).astimezone(IST).isoformat(),
            }
        )
    return summary


# ---------------------------------------------------------------------------
# FastAPI endpoints
# ---------------------------------------------------------------------------

router = APIRouter(prefix="/api/data", tags=["data"])


class SyncRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list)
    timeframes: list[str] = Field(default_factory=lambda: ["1D"])
    start: datetime | None = None
    end: datetime | None = None
    lookback_days: int | None = Field(default=None, ge=1, le=3650)
    watchlist_id: int | None = None
    watchlist_name: str | None = None


class WatchlistCreate(BaseModel):
    name: str
    description: str = ""
    symbols: list[str] = Field(default_factory=list)


def _frame_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    records = []
    for ts, row in frame.iterrows():
        records.append(
            {
                "timestamp": pd.Timestamp(ts).isoformat(),
                "time": _unix_seconds(ts),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
            }
        )
    return records


@router.get("/ohlcv")
def api_ohlcv(
    symbol: str = Query(..., min_length=1),
    timeframe: str = Query("1D"),
    start: datetime | None = None,
    end: datetime | None = None,
    allow_network: bool = True,
    force_refresh: bool = False,
):
    try:
        frame = get_ohlcv(
            symbol,
            timeframe,
            start=start,
            end=end,
            allow_network=allow_network,
            force_refresh=force_refresh,
        )
        resolved = resolve_symbol(symbol)
        return {
            "symbol": resolved.canonical,
            "timeframe": normalize_timeframe(timeframe),
            "count": int(len(frame)),
            "candles": _frame_records(frame),
        }
    except CacheMissError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SymbolNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except DataServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/sync")
def api_sync(payload: SyncRequest):
    try:
        symbols = list(payload.symbols)
        symbols.extend(_watchlist_symbols(payload.watchlist_id, payload.watchlist_name))
        unique = []
        seen = set()
        for item in symbols:
            key = item.strip().upper()
            if key and key not in seen:
                unique.append(item)
                seen.add(key)
        if not unique:
            raise HTTPException(status_code=400, detail="Provide symbols or a watchlist to sync")
        results = sync_symbols(
            unique,
            timeframes=payload.timeframes,
            start=payload.start,
            end=payload.end,
            lookback_days=payload.lookback_days,
        )
        failed = [row for row in results if row["status"] != "ok"]
        return {
            "requested": len(unique),
            "completed": len(results) - len(failed),
            "failed": len(failed),
            "results": results,
        }
    except DataServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/option-chain")
def api_option_chain(
    symbol: str = Query(..., min_length=1),
    expiry: str | None = None,
    allow_network: bool = True,
    force_refresh: bool = False,
):
    try:
        return get_option_chain(
            symbol,
            expiry=expiry,
            allow_network=allow_network,
            force_refresh=force_refresh,
        )
    except CacheMissError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except DataServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/cache")
def api_cache(symbol: str | None = None):
    try:
        return {"series": cache_status(symbol)}
    except DataServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/watchlists")
def api_create_watchlist(payload: WatchlistCreate):
    init_db()
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Watchlist name is required")
    try:
        resolved_symbols = [resolve_symbol(item).canonical for item in payload.symbols]
    except DataServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with session_scope() as session:
        existing = session.execute(select(Watchlist).where(Watchlist.name == name)).scalar_one_or_none()
        if existing:
            raise HTTPException(status_code=409, detail="Watchlist already exists")
        watchlist = Watchlist(name=name, description=payload.description)
        session.add(watchlist)
        session.flush()
        for symbol in dict.fromkeys(resolved_symbols):
            session.add(WatchlistSymbol(watchlist_id=watchlist.id, symbol=symbol))
        session.flush()
        watchlist_id = watchlist.id
    return {"id": watchlist_id, "name": name, "symbols": resolved_symbols}


@router.get("/watchlists")
def api_list_watchlists():
    init_db()
    with session_scope() as session:
        watchlists = session.execute(select(Watchlist).order_by(Watchlist.name)).scalars().all()
        payload = []
        for item in watchlists:
            symbols = [row.symbol for row in item.symbols]
            payload.append(
                {
                    "id": item.id,
                    "name": item.name,
                    "description": item.description,
                    "symbols": symbols,
                }
            )
        return {"watchlists": payload}


def create_app() -> FastAPI:
    init_db()
    app = FastAPI(
        title="Streak Clone Market Data",
        version="0.1.0",
        description="Local NSE OHLCV cache, basket sync, and option-chain endpoints.",
    )
    app.include_router(router)

    @app.get("/health")
    def health():
        return {"status": "ok", "db": "sqlite"}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run("data_service:app", host="127.0.0.1", port=8000, reload=False)
