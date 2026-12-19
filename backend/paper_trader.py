"""Simulated paper-trading deployments, mark-to-market, and alert logs."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from backtester import evaluate_rules, _pct_price, _pnl
from data_service import DataServiceError, get_ohlcv, resolve_symbol
from database import (
    PaperAlert,
    PaperDeployment,
    PaperPosition,
    PaperTrade,
    Strategy,
    init_db,
    session_scope,
    utcnow,
)
from indicators import IndicatorCache
from models import DeployRequest, StrategyDefinition
from strategies import load_definition

IST = ZoneInfo("Asia/Kolkata")
router = APIRouter(prefix="/api/paper", tags=["paper"])
LOOKBACK = {"1m": 5, "5m": 15, "15m": 30, "1h": 60, "1D": 180}


def _alert(session, deployment_id: int | None, message: str, level: str = "info", payload: dict | None = None) -> None:
    session.add(
        PaperAlert(
            deployment_id=deployment_id,
            level=level,
            message=message,
            payload_json=json.dumps(payload or {}),
            created_at=utcnow(),
        )
    )


def _latest_frame(symbol: str, timeframe: str) -> pd.DataFrame:
    end = datetime.now(IST)
    start = end - timedelta(days=LOOKBACK[timeframe])
    return get_ohlcv(symbol, timeframe, start=start, end=end, allow_network=True)


def _position_pnl(direction: str, qty: int, entry: float, last: float) -> float:
    if direction == "LONG":
        return (last - entry) * qty
    return (entry - last) * qty


def serialize_deployment(row: PaperDeployment) -> dict[str, Any]:
    open_positions = [pos for pos in row.positions if pos.is_open]
    closed_pnl = sum(trade.pnl for trade in row.trades)
    open_pnl = sum(pos.unrealized_pnl for pos in open_positions)
    return {
        "id": row.id,
        "strategy_id": row.strategy_id,
        "name": row.name,
        "status": row.status,
        "capital": row.capital,
        "started_at": row.started_at.isoformat(),
        "stopped_at": row.stopped_at.isoformat() if row.stopped_at else None,
        "open_positions": len(open_positions),
        "closed_trades": len(row.trades),
        "realized_pnl": round(closed_pnl, 2),
        "unrealized_pnl": round(open_pnl, 2),
        "total_pnl": round(closed_pnl + open_pnl, 2),
    }


def serialize_position(pos: PaperPosition) -> dict[str, Any]:
    return {
        "id": pos.id,
        "deployment_id": pos.deployment_id,
        "symbol": pos.symbol,
        "direction": pos.direction,
        "qty": pos.qty,
        "entry_price": pos.entry_price,
        "entry_ts": pos.entry_ts,
        "stop_loss": pos.stop_loss,
        "target": pos.target,
        "trailing_sl": pos.trailing_sl,
        "last_price": pos.last_price,
        "unrealized_pnl": round(pos.unrealized_pnl, 2),
        "is_open": pos.is_open,
    }


def serialize_trade(trade: PaperTrade) -> dict[str, Any]:
    return {
        "id": trade.id,
        "deployment_id": trade.deployment_id,
        "symbol": trade.symbol,
        "direction": trade.direction,
        "qty": trade.qty,
        "entry_ts": trade.entry_ts,
        "exit_ts": trade.exit_ts,
        "entry_price": trade.entry_price,
        "exit_price": trade.exit_price,
        "pnl": round(trade.pnl, 2),
        "brokerage": round(trade.brokerage, 2),
        "exit_reason": trade.exit_reason,
    }


def close_position(session, position: PaperPosition, price: float, reason: str, brokerage_pct: float) -> PaperTrade:
    brokerage = abs(price * position.qty) * (brokerage_pct / 100.0)
    # Entry brokerage is already reflected in cash via live MTM; store exit brokerage on the trade.
    pnl = _pnl(position.direction, position.qty, position.entry_price, price, brokerage)
    trade = PaperTrade(
        deployment_id=position.deployment_id,
        symbol=position.symbol,
        direction=position.direction,
        qty=position.qty,
        entry_ts=position.entry_ts,
        exit_ts=int(datetime.now(IST).timestamp()),
        entry_price=position.entry_price,
        exit_price=price,
        pnl=pnl,
        brokerage=brokerage,
        exit_reason=reason,
    )
    position.is_open = False
    position.last_price = price
    position.unrealized_pnl = 0.0
    session.add(trade)
    _alert(
        session,
        position.deployment_id,
        f"Closed {position.symbol} @ {price:.2f} ({reason}) PnL {pnl:.2f}",
        "warning" if pnl < 0 else "info",
        {"symbol": position.symbol, "pnl": pnl, "reason": reason},
    )
    return trade


def poll_deployment(deployment_id: int) -> dict[str, Any]:
    init_db()
    actions: list[str] = []
    with session_scope() as session:
        deployment = session.get(PaperDeployment, deployment_id)
        if deployment is None:
            raise HTTPException(status_code=404, detail="Deployment not found")
        if deployment.status != "active":
            return {"id": deployment_id, "status": deployment.status, "actions": ["skipped_inactive"]}
        strategy_row = session.get(Strategy, deployment.strategy_id)
        if strategy_row is None:
            raise HTTPException(status_code=404, detail="Strategy missing for deployment")
        strategy = StrategyDefinition.model_validate(json.loads(strategy_row.definition))
        brokerage_pct = strategy.risk.brokerage_pct

        open_by_symbol = {pos.symbol: pos for pos in deployment.positions if pos.is_open}

        for raw_symbol in strategy.symbols:
            symbol = resolve_symbol(raw_symbol).canonical
            try:
                frame = _latest_frame(symbol, strategy.timeframe)
            except DataServiceError as exc:
                _alert(session, deployment.id, f"Data error for {symbol}: {exc}", "error")
                continue
            if frame.empty:
                continue
            last = frame.iloc[-1]
            last_price = float(last["close"])
            high = float(last["high"])
            low = float(last["low"])
            cache = IndicatorCache(frame)
            entry_now = bool(evaluate_rules(cache, strategy.entry_rules).iloc[-1])
            exit_now = bool(evaluate_rules(cache, strategy.exit_rules).iloc[-1]) if strategy.exit_rules else False

            position = open_by_symbol.get(symbol)
            if position is not None:
                position.last_price = last_price
                position.unrealized_pnl = _position_pnl(position.direction, position.qty, position.entry_price, last_price)
                stop = position.stop_loss
                target = position.target
                if strategy.risk.trailing_sl_pct:
                    if position.direction == "LONG":
                        extreme = max(position.entry_price, high, position.last_price or high)
                        trail = extreme * (1 - strategy.risk.trailing_sl_pct / 100.0)
                        position.trailing_sl = trail
                        stop = max(stop or trail, trail)
                        position.stop_loss = stop
                    else:
                        extreme = min(position.entry_price, low, position.last_price or low)
                        trail = extreme * (1 + strategy.risk.trailing_sl_pct / 100.0)
                        position.trailing_sl = trail
                        stop = min(stop or trail, trail)
                        position.stop_loss = stop

                reason = None
                exit_price = last_price
                if position.direction == "LONG":
                    if stop is not None and low <= stop:
                        reason, exit_price = "stop_loss", stop
                    elif target is not None and high >= target:
                        reason, exit_price = "target", target
                else:
                    if stop is not None and high >= stop:
                        reason, exit_price = "stop_loss", stop
                    elif target is not None and low <= target:
                        reason, exit_price = "target", target
                if reason is None and exit_now:
                    reason = "exit_rule"
                if reason:
                    close_position(session, position, float(exit_price), reason, brokerage_pct)
                    actions.append(f"closed:{symbol}:{reason}")
                    continue

            if position is None and entry_now:
                qty = int(strategy.risk.capital_per_trade // last_price) if last_price > 0 else 0
                if qty <= 0:
                    continue
                stop = _pct_price(last_price, strategy.risk.stop_loss_pct, strategy.direction, "stop")
                target = _pct_price(last_price, strategy.risk.target_profit_pct, strategy.direction, "target")
                new_pos = PaperPosition(
                    deployment_id=deployment.id,
                    symbol=symbol,
                    direction=strategy.direction,
                    qty=qty,
                    entry_price=last_price,
                    entry_ts=int(datetime.now(IST).timestamp()),
                    stop_loss=stop,
                    target=target,
                    last_price=last_price,
                    unrealized_pnl=0.0,
                    is_open=True,
                )
                session.add(new_pos)
                _alert(
                    session,
                    deployment.id,
                    f"Opened {strategy.direction} {symbol} x{qty} @ {last_price:.2f}",
                    "info",
                    {"symbol": symbol, "qty": qty, "price": last_price},
                )
                actions.append(f"opened:{symbol}")

        session.flush()
        session.refresh(deployment)
        return {
            "id": deployment.id,
            "status": deployment.status,
            "actions": actions,
            "deployment": serialize_deployment(deployment),
        }


def poll_all() -> dict[str, Any]:
    init_db()
    with session_scope() as session:
        ids = list(
            session.execute(select(PaperDeployment.id).where(PaperDeployment.status == "active")).scalars()
        )
    results = [poll_deployment(item) for item in ids]
    return {"polled": len(results), "results": results}


@router.post("/deploy")
def api_deploy(payload: DeployRequest):
    init_db()
    strategy = load_definition(payload.strategy_id)
    with session_scope() as session:
        row = PaperDeployment(
            strategy_id=payload.strategy_id,
            name=payload.name or strategy.name,
            status="active",
            capital=payload.capital or strategy.risk.capital_per_trade,
            started_at=utcnow(),
        )
        session.add(row)
        session.flush()
        _alert(session, row.id, f"Deployed {row.name} to paper trading", "info")
        session.flush()
        data = serialize_deployment(row)
    return data


@router.get("/deployments")
def api_list_deployments():
    init_db()
    with session_scope() as session:
        rows = session.execute(select(PaperDeployment).order_by(PaperDeployment.started_at.desc())).scalars().all()
        payload = []
        for row in rows:
            item = serialize_deployment(row)
            item["positions"] = [serialize_position(pos) for pos in row.positions if pos.is_open]
            payload.append(item)
        return {"deployments": payload}


@router.get("/positions")
def api_positions():
    init_db()
    with session_scope() as session:
        rows = session.execute(select(PaperPosition).where(PaperPosition.is_open.is_(True))).scalars().all()
        return {"positions": [serialize_position(row) for row in rows]}


@router.get("/trades")
def api_trades():
    init_db()
    with session_scope() as session:
        rows = session.execute(select(PaperTrade).order_by(PaperTrade.exit_ts.desc())).scalars().all()
        return {"trades": [serialize_trade(row) for row in rows]}


@router.get("/alerts")
def api_alerts(limit: int = 50):
    init_db()
    with session_scope() as session:
        rows = session.execute(select(PaperAlert).order_by(PaperAlert.created_at.desc()).limit(limit)).scalars().all()
        return {
            "alerts": [
                {
                    "id": row.id,
                    "deployment_id": row.deployment_id,
                    "level": row.level,
                    "message": row.message,
                    "payload": json.loads(row.payload_json or "{}"),
                    "created_at": row.created_at.isoformat(),
                }
                for row in rows
            ]
        }


@router.post("/poll")
def api_poll():
    try:
        return poll_all()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/deployments/{deployment_id}/poll")
def api_poll_one(deployment_id: int):
    return poll_deployment(deployment_id)


@router.post("/positions/{position_id}/close")
def api_close_position(position_id: int):
    init_db()
    with session_scope() as session:
        position = session.get(PaperPosition, position_id)
        if position is None or not position.is_open:
            raise HTTPException(status_code=404, detail="Open position not found")
        deployment = session.get(PaperDeployment, position.deployment_id)
        strategy = StrategyDefinition.model_validate(json.loads(session.get(Strategy, deployment.strategy_id).definition))
        price = position.last_price or position.entry_price
        try:
            frame = _latest_frame(position.symbol, strategy.timeframe)
            if not frame.empty:
                price = float(frame["close"].iloc[-1])
        except DataServiceError:
            pass
        trade = close_position(session, position, float(price), "manual_close", strategy.risk.brokerage_pct)
        session.flush()
        return serialize_trade(trade)


@router.post("/deployments/{deployment_id}/kill")
def api_kill(deployment_id: int):
    init_db()
    with session_scope() as session:
        deployment = session.get(PaperDeployment, deployment_id)
        if deployment is None:
            raise HTTPException(status_code=404, detail="Deployment not found")
        strategy_row = session.get(Strategy, deployment.strategy_id)
        strategy = StrategyDefinition.model_validate(json.loads(strategy_row.definition)) if strategy_row else None
        brokerage = strategy.risk.brokerage_pct if strategy else 0.03
        for position in list(deployment.positions):
            if position.is_open:
                price = position.last_price or position.entry_price
                close_position(session, position, float(price), "kill_switch", brokerage)
        deployment.status = "stopped"
        deployment.stopped_at = utcnow()
        _alert(session, deployment.id, f"Kill switch activated for {deployment.name}", "warning")
        session.flush()
        return serialize_deployment(deployment)


@router.get("/dashboard")
def api_dashboard():
    init_db()
    with session_scope() as session:
        deployments = session.execute(select(PaperDeployment)).scalars().all()
        alerts = session.execute(select(PaperAlert).order_by(PaperAlert.created_at.desc()).limit(12)).scalars().all()
        active = [serialize_deployment(row) for row in deployments if row.status == "active"]
        total_pnl = sum(item["total_pnl"] for item in (serialize_deployment(row) for row in deployments))
        return {
            "active_deployments": len(active),
            "total_pnl": round(total_pnl, 2),
            "deployments": active,
            "alerts": [
                {
                    "id": row.id,
                    "level": row.level,
                    "message": row.message,
                    "created_at": row.created_at.isoformat(),
                }
                for row in alerts
            ],
        }
