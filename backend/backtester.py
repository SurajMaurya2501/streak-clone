"""Vectorized rule evaluation and next-bar trade simulation."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException

from data_service import DataServiceError, get_ohlcv, resolve_symbol
from database import BacktestRun, init_db, session_scope, utcnow
from indicators import IndicatorCache
from models import BacktestRequest, Condition, RuleGroup, StrategyDefinition
from strategies import load_definition, parse_definition

IST = ZoneInfo("Asia/Kolkata")
router = APIRouter(prefix="/api/backtest", tags=["backtest"])

DEFAULT_LOOKBACK = {"1m": 5, "5m": 30, "15m": 60, "1h": 180, "1D": 365}


def evaluate_condition(cache: IndicatorCache, condition: Condition) -> pd.Series:
    left = cache.series(condition.left_operand)
    right = cache.series(condition.right_operand)
    op = condition.operator
    if op == ">":
        signal = left > right
    elif op == "<":
        signal = left < right
    elif op == ">=":
        signal = left >= right
    elif op == "<=":
        signal = left <= right
    elif op == "CROSS_ABOVE":
        signal = (left > right) & (left.shift(1) <= right.shift(1))
    elif op == "CROSS_BELOW":
        signal = (left < right) & (left.shift(1) >= right.shift(1))
    else:
        raise ValueError(f"Unsupported operator {op}")
    return signal.fillna(False)


def evaluate_rules(cache: IndicatorCache, rules: RuleGroup | None) -> pd.Series:
    index = cache.frame.index
    if rules is None or not rules.conditions:
        return pd.Series(False, index=index)
    parts = [evaluate_condition(cache, condition) for condition in rules.conditions]
    stacked = pd.concat(parts, axis=1)
    if rules.logic == "OR":
        return stacked.any(axis=1)
    return stacked.all(axis=1)


def _pct_price(entry: float, pct: float, direction: str, kind: str) -> float:
    move = pct / 100.0
    if direction == "LONG":
        return entry * (1 - move) if kind == "stop" else entry * (1 + move)
    return entry * (1 + move) if kind == "stop" else entry * (1 - move)


def _pnl(direction: str, qty: int, entry: float, exit_price: float, brokerage: float) -> float:
    gross = (exit_price - entry) * qty if direction == "LONG" else (entry - exit_price) * qty
    return gross - brokerage


def simulate_symbol(frame: pd.DataFrame, strategy: StrategyDefinition, symbol: str) -> dict[str, Any]:
    if frame.empty or len(frame) < 5:
        raise DataServiceError(f"Not enough candles to backtest {symbol}")

    cache = IndicatorCache(frame)
    entry_signal = evaluate_rules(cache, strategy.entry_rules)
    exit_signal = evaluate_rules(cache, strategy.exit_rules)
    risk = strategy.risk
    direction = strategy.direction

    cash = float(risk.capital_per_trade)
    equity_points: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    markers: list[dict[str, Any]] = []

    position: dict[str, Any] | None = None
    peak = cash

    opens = frame["open"].to_numpy(dtype=float)
    highs = frame["high"].to_numpy(dtype=float)
    lows = frame["low"].to_numpy(dtype=float)
    closes = frame["close"].to_numpy(dtype=float)
    index = frame.index

    for i in range(len(frame)):
        ts = index[i]
        unix = int(pd.Timestamp(ts).tz_convert("UTC").timestamp()) if pd.Timestamp(ts).tzinfo else int(pd.Timestamp(ts).timestamp())

        # Execute previous bar's close signals at this bar's open to avoid look-ahead.
        if i > 0 and position is None and bool(entry_signal.iloc[i - 1]):
            entry_price = float(opens[i])
            qty = int(risk.capital_per_trade // entry_price) if entry_price > 0 else 0
            if qty > 0:
                brokerage = abs(entry_price * qty) * (risk.brokerage_pct / 100.0)
                cash -= brokerage
                stop = _pct_price(entry_price, risk.stop_loss_pct, direction, "stop")
                target = _pct_price(entry_price, risk.target_profit_pct, direction, "target")
                position = {
                    "entry_idx": i,
                    "entry_ts": unix,
                    "entry_time": pd.Timestamp(ts).isoformat(),
                    "entry_price": entry_price,
                    "qty": qty,
                    "stop": stop,
                    "target": target,
                    "extreme": entry_price,
                    "entry_brokerage": brokerage,
                }
                markers.append(
                    {
                        "time": unix,
                        "position": "belowBar" if direction == "LONG" else "aboveBar",
                        "color": "#16a34a" if direction == "LONG" else "#dc2626",
                        "shape": "arrowUp" if direction == "LONG" else "arrowDown",
                        "text": "BUY" if direction == "LONG" else "SELL",
                    }
                )

        if position is not None:
            high = float(highs[i])
            low = float(lows[i])
            exit_price = None
            exit_reason = None

            if direction == "LONG":
                position["extreme"] = max(position["extreme"], high)
                trail = None
                if risk.trailing_sl_pct:
                    trail = position["extreme"] * (1 - risk.trailing_sl_pct / 100.0)
                    position["stop"] = max(position["stop"], trail)
                stop_hit = low <= position["stop"]
                target_hit = high >= position["target"]
            else:
                position["extreme"] = min(position["extreme"], low)
                trail = None
                if risk.trailing_sl_pct:
                    trail = position["extreme"] * (1 + risk.trailing_sl_pct / 100.0)
                    position["stop"] = min(position["stop"], trail)
                stop_hit = high >= position["stop"]
                target_hit = low <= position["target"]

            if stop_hit and target_hit:
                exit_price = position["stop"]
                exit_reason = "stop_loss"
            elif stop_hit:
                exit_price = position["stop"]
                exit_reason = "trailing_stop" if risk.trailing_sl_pct and (
                    (direction == "LONG" and position["stop"] > _pct_price(position["entry_price"], risk.stop_loss_pct, direction, "stop") + 1e-9)
                    or (direction == "SHORT" and position["stop"] < _pct_price(position["entry_price"], risk.stop_loss_pct, direction, "stop") - 1e-9)
                ) else "stop_loss"
            elif target_hit:
                exit_price = position["target"]
                exit_reason = "target"
            elif i > 0 and bool(exit_signal.iloc[i - 1]) and i > position["entry_idx"]:
                exit_price = float(opens[i])
                exit_reason = "exit_rule"
            elif i == len(frame) - 1:
                exit_price = float(closes[i])
                exit_reason = "end_of_data"

            if exit_price is not None:
                qty = int(position["qty"])
                brokerage = abs(exit_price * qty) * (risk.brokerage_pct / 100.0)
                pnl = _pnl(direction, qty, position["entry_price"], exit_price, position["entry_brokerage"] + brokerage)
                cash += pnl + position["entry_brokerage"]  # entry brokerage already deducted; add back then subtract full pnl calc
                # cash currently has entry brokerage deducted. _pnl already subtracts both brokerages.
                # Recreate cash from capital + realized pnls instead after loop; here keep MTM simple.
                cash = float(risk.capital_per_trade) + sum(t["pnl"] for t in trades) + pnl
                trade = {
                    "symbol": symbol,
                    "direction": direction,
                    "entry_time": position["entry_time"],
                    "exit_time": pd.Timestamp(ts).isoformat(),
                    "entry_ts": position["entry_ts"],
                    "exit_ts": unix,
                    "entry_price": round(position["entry_price"], 4),
                    "exit_price": round(float(exit_price), 4),
                    "qty": qty,
                    "pnl": round(float(pnl), 2),
                    "brokerage": round(float(position["entry_brokerage"] + brokerage), 2),
                    "exit_reason": exit_reason,
                }
                trades.append(trade)
                markers.append(
                    {
                        "time": unix,
                        "position": "aboveBar" if direction == "LONG" else "belowBar",
                        "color": "#2563eb",
                        "shape": "arrowDown" if direction == "LONG" else "arrowUp",
                        "text": "EXIT",
                    }
                )
                position = None

        mtm = cash
        if position is not None:
            last = float(closes[i])
            unreal = (
                (last - position["entry_price"]) * position["qty"]
                if direction == "LONG"
                else (position["entry_price"] - last) * position["qty"]
            )
            mtm = float(risk.capital_per_trade) + sum(t["pnl"] for t in trades) + unreal - position["entry_brokerage"]
        peak = max(peak, mtm)
        drawdown = 0.0 if peak <= 0 else ((peak - mtm) / peak) * 100.0
        equity_points.append(
            {
                "timestamp": pd.Timestamp(ts).isoformat(),
                "time": unix,
                "equity": round(float(mtm), 2),
                "drawdown": round(float(drawdown), 4),
            }
        )

    metrics = compute_metrics(trades, equity_points, float(risk.capital_per_trade))
    candles = [
        {
            "time": int(pd.Timestamp(ts).tz_convert("UTC").timestamp()) if pd.Timestamp(ts).tzinfo else int(pd.Timestamp(ts).timestamp()),
            "timestamp": pd.Timestamp(ts).isoformat(),
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "volume": float(row["volume"]),
        }
        for ts, row in frame.iterrows()
    ]
    return {
        "symbol": symbol,
        "metrics": metrics,
        "equity_curve": equity_points,
        "trades": trades,
        "candles": candles,
        "markers": markers,
    }


def compute_metrics(trades: list[dict[str, Any]], equity: list[dict[str, Any]], capital: float) -> dict[str, Any]:
    pnls = [float(trade["pnl"]) for trade in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    net = float(sum(pnls)) if pnls else 0.0
    gross_profit = float(sum(wins)) if wins else 0.0
    gross_loss = abs(float(sum(losses))) if losses else 0.0
    max_dd = max((point["drawdown"] for point in equity), default=0.0)
    return {
        "net_pnl": round(net, 2),
        "return_pct": round((net / capital) * 100.0, 2) if capital else 0.0,
        "win_rate": round((len(wins) / len(pnls)) * 100.0, 2) if pnls else 0.0,
        "total_trades": len(pnls),
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "max_drawdown_pct": round(float(max_dd), 2),
        "profit_factor": round(gross_profit / gross_loss, 2) if gross_loss else (round(gross_profit, 2) if gross_profit else 0.0),
        "max_gain": round(max(pnls), 2) if pnls else 0.0,
        "max_loss": round(min(pnls), 2) if pnls else 0.0,
        "avg_gain": round(float(np.mean(wins)), 2) if wins else 0.0,
        "avg_loss": round(float(np.mean(losses)), 2) if losses else 0.0,
        "ending_equity": round(capital + net, 2),
        "starting_capital": capital,
    }


def run_backtest(
    strategy: StrategyDefinition,
    symbol: str | None = None,
    start: str | None = None,
    end: str | None = None,
    lookback_days: int | None = None,
    strategy_id: int | None = None,
) -> dict[str, Any]:
    init_db()
    symbols = [resolve_symbol(symbol).canonical] if symbol else [resolve_symbol(item).canonical for item in strategy.symbols]
    lookback = lookback_days or DEFAULT_LOOKBACK[strategy.timeframe]
    end_dt = pd.Timestamp(end).to_pydatetime() if end else datetime.now(IST)
    start_dt = pd.Timestamp(start).to_pydatetime() if start else end_dt - timedelta(days=lookback)

    per_symbol = []
    all_trades: list[dict[str, Any]] = []
    combined_equity: list[dict[str, Any]] = []

    for item in symbols:
        frame = get_ohlcv(item, strategy.timeframe, start=start_dt, end=end_dt, allow_network=True)
        result = simulate_symbol(frame, strategy, item)
        per_symbol.append(result)
        all_trades.extend(result["trades"])

    primary = per_symbol[0]
    if len(per_symbol) == 1:
        metrics = primary["metrics"]
        equity = primary["equity_curve"]
        trades = primary["trades"]
        candles = primary["candles"]
        markers = primary["markers"]
    else:
        capital = strategy.risk.capital_per_trade * len(per_symbol)
        # Align equity by timestamp using the first symbol's timeline as a base, summing MTM.
        equity_map: dict[str, dict[str, Any]] = {}
        for result in per_symbol:
            for point in result["equity_curve"]:
                bucket = equity_map.setdefault(
                    point["timestamp"],
                    {"timestamp": point["timestamp"], "time": point["time"], "equity": 0.0, "drawdown": 0.0},
                )
                bucket["equity"] += point["equity"]
        combined_equity = [equity_map[key] for key in sorted(equity_map)]
        peak = 0.0
        for point in combined_equity:
            peak = max(peak, point["equity"])
            point["drawdown"] = 0.0 if peak <= 0 else round(((peak - point["equity"]) / peak) * 100.0, 4)
            point["equity"] = round(point["equity"], 2)
        metrics = compute_metrics(all_trades, combined_equity, capital)
        equity = combined_equity
        trades = sorted(all_trades, key=lambda trade: trade["entry_ts"])
        candles = primary["candles"]
        markers = primary["markers"]

    payload = {
        "strategy_id": strategy_id,
        "strategy_name": strategy.name,
        "symbol": symbols[0],
        "symbols": symbols,
        "timeframe": strategy.timeframe,
        "direction": strategy.direction,
        "metrics": metrics,
        "equity_curve": equity,
        "trades": trades,
        "candles": candles,
        "markers": markers,
        "per_symbol": [
            {"symbol": item["symbol"], "metrics": item["metrics"], "trade_count": len(item["trades"])}
            for item in per_symbol
        ],
    }

    with session_scope() as session:
        row = BacktestRun(
            strategy_id=strategy_id,
            symbol=symbols[0],
            timeframe=strategy.timeframe,
            start_ts=int(pd.Timestamp(start_dt).timestamp()) if start_dt else None,
            end_ts=int(pd.Timestamp(end_dt).timestamp()) if end_dt else None,
            metrics_json=json.dumps(metrics),
            equity_json=json.dumps(equity),
            trades_json=json.dumps(
                {
                    "trades": trades,
                    "candles": candles,
                    "markers": markers,
                    "per_symbol": payload["per_symbol"],
                    "symbols": symbols,
                    "strategy_name": strategy.name,
                    "direction": strategy.direction,
                }
            ),
            created_at=utcnow(),
        )
        session.add(row)
        session.flush()
        payload["id"] = row.id
        payload["created_at"] = row.created_at.isoformat()
    return payload


def load_backtest(backtest_id: int) -> dict[str, Any]:
    init_db()
    with session_scope() as session:
        row = session.get(BacktestRun, backtest_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Backtest not found")
        extra = json.loads(row.trades_json or "{}")
        trades = extra.get("trades", extra if isinstance(extra, list) else [])
        return {
            "id": row.id,
            "strategy_id": row.strategy_id,
            "strategy_name": extra.get("strategy_name"),
            "symbol": row.symbol,
            "symbols": extra.get("symbols", [row.symbol]),
            "timeframe": row.timeframe,
            "direction": extra.get("direction"),
            "metrics": json.loads(row.metrics_json or "{}"),
            "equity_curve": json.loads(row.equity_json or "[]"),
            "trades": trades,
            "candles": extra.get("candles", []),
            "markers": extra.get("markers", []),
            "per_symbol": extra.get("per_symbol", []),
            "created_at": row.created_at.isoformat(),
        }


@router.post("/run")
def api_run_backtest(payload: BacktestRequest):
    try:
        strategy_id = payload.strategy_id
        if payload.definition is not None:
            strategy = parse_definition(payload.definition)
        elif strategy_id is not None:
            strategy = load_definition(strategy_id)
        else:
            raise HTTPException(status_code=400, detail="Provide strategy_id or definition")
        return run_backtest(
            strategy,
            symbol=payload.symbol,
            start=payload.start,
            end=payload.end,
            lookback_days=payload.lookback_days,
            strategy_id=strategy_id,
        )
    except HTTPException:
        raise
    except DataServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{backtest_id}")
def api_get_backtest(backtest_id: int):
    return load_backtest(backtest_id)
