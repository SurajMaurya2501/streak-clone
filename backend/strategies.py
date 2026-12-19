"""Strategy persistence, validation, templates, and CRUD endpoints."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from data_service import resolve_symbol
from database import Strategy, init_db, session_scope, utcnow
from models import (
    ConstantOperand,
    IndicatorOperand,
    PriceOperand,
    RiskConfig,
    RuleGroup,
    StrategyCreate,
    StrategyDefinition,
    StrategyOut,
    StrategyUpdate,
    Condition,
    dump_strategy,
)

router = APIRouter(prefix="/api/strategies", tags=["strategies"])


TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "ema-crossover",
        "label": "EMA Crossover",
        "definition": {
            "name": "EMA Crossover",
            "symbols": ["RELIANCE"],
            "timeframe": "1D",
            "direction": "LONG",
            "entry_rules": {
                "logic": "AND",
                "conditions": [
                    {
                        "left_operand": {"type": "indicator", "name": "EMA", "period": 9},
                        "operator": "CROSS_ABOVE",
                        "right_operand": {"type": "indicator", "name": "EMA", "period": 21},
                    }
                ],
            },
            "exit_rules": {
                "logic": "AND",
                "conditions": [
                    {
                        "left_operand": {"type": "indicator", "name": "EMA", "period": 9},
                        "operator": "CROSS_BELOW",
                        "right_operand": {"type": "indicator", "name": "EMA", "period": 21},
                    }
                ],
            },
            "risk": {
                "stop_loss_pct": 2.0,
                "target_profit_pct": 4.0,
                "trailing_sl_pct": 1.5,
                "capital_per_trade": 100000,
                "brokerage_pct": 0.03,
            },
        },
    },
    {
        "id": "rsi-mean-reversion",
        "label": "RSI Mean Reversion",
        "definition": {
            "name": "RSI Mean Reversion",
            "symbols": ["TCS"],
            "timeframe": "1D",
            "direction": "LONG",
            "entry_rules": {
                "logic": "AND",
                "conditions": [
                    {
                        "left_operand": {"type": "indicator", "name": "RSI", "period": 14},
                        "operator": "CROSS_BELOW",
                        "right_operand": {"type": "constant", "value": 30},
                    }
                ],
            },
            "exit_rules": {
                "logic": "OR",
                "conditions": [
                    {
                        "left_operand": {"type": "indicator", "name": "RSI", "period": 14},
                        "operator": "CROSS_ABOVE",
                        "right_operand": {"type": "constant", "value": 55},
                    },
                    {
                        "left_operand": {"type": "indicator", "name": "RSI", "period": 14},
                        "operator": ">",
                        "right_operand": {"type": "constant", "value": 70},
                    },
                ],
            },
            "risk": {
                "stop_loss_pct": 3.0,
                "target_profit_pct": 5.0,
                "trailing_sl_pct": None,
                "capital_per_trade": 100000,
                "brokerage_pct": 0.03,
            },
        },
    },
    {
        "id": "supertrend-breakout",
        "label": "Supertrend Breakout",
        "definition": {
            "name": "Supertrend Breakout",
            "symbols": ["NIFTY"],
            "timeframe": "15m",
            "direction": "LONG",
            "entry_rules": {
                "logic": "AND",
                "conditions": [
                    {
                        "left_operand": {"type": "price", "name": "CLOSE"},
                        "operator": "CROSS_ABOVE",
                        "right_operand": {
                            "type": "indicator",
                            "name": "SUPERTREND",
                            "period": 10,
                            "multiplier": 3,
                        },
                    }
                ],
            },
            "exit_rules": {
                "logic": "AND",
                "conditions": [
                    {
                        "left_operand": {"type": "price", "name": "CLOSE"},
                        "operator": "CROSS_BELOW",
                        "right_operand": {
                            "type": "indicator",
                            "name": "SUPERTREND",
                            "period": 10,
                            "multiplier": 3,
                        },
                    }
                ],
            },
            "risk": {
                "stop_loss_pct": 1.5,
                "target_profit_pct": 3.0,
                "trailing_sl_pct": 1.0,
                "capital_per_trade": 100000,
                "brokerage_pct": 0.03,
            },
        },
    },
]


def _iso(value: datetime) -> str:
    return value.isoformat()


def parse_definition(payload: dict[str, Any] | StrategyDefinition) -> StrategyDefinition:
    definition = payload if isinstance(payload, StrategyDefinition) else StrategyDefinition.model_validate(payload)
    definition.symbols = [resolve_symbol(symbol).canonical for symbol in definition.symbols]
    return definition


def _to_out(row: Strategy) -> StrategyOut:
    return StrategyOut(
        id=row.id,
        name=row.name,
        definition=StrategyDefinition.model_validate(json.loads(row.definition)),
        created_at=_iso(row.created_at),
        updated_at=_iso(row.updated_at),
    )


def get_strategy(strategy_id: int) -> Strategy:
    init_db()
    with session_scope() as session:
        row = session.get(Strategy, strategy_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Strategy not found")
        session.expunge(row)
        return row


def load_definition(strategy_id: int) -> StrategyDefinition:
    row = get_strategy(strategy_id)
    return StrategyDefinition.model_validate(json.loads(row.definition))


def seed_templates() -> None:
    init_db()
    with session_scope() as session:
        existing = session.execute(select(Strategy)).scalars().first()
        if existing is not None:
            return
        now = utcnow()
        for template in TEMPLATES:
            definition = parse_definition(template["definition"])
            session.add(
                Strategy(
                    name=definition.name,
                    definition=json.dumps(dump_strategy(definition)),
                    created_at=now,
                    updated_at=now,
                )
            )


@router.get("/templates")
def list_templates():
    return {"templates": TEMPLATES}


@router.get("")
def list_strategies():
    init_db()
    seed_templates()
    with session_scope() as session:
        rows = session.execute(select(Strategy).order_by(Strategy.updated_at.desc())).scalars().all()
        return {"strategies": [_to_out(row).model_dump() for row in rows]}


@router.post("")
def create_strategy(payload: StrategyCreate):
    init_db()
    definition = parse_definition(payload)
    now = utcnow()
    with session_scope() as session:
        row = Strategy(
            name=definition.name,
            definition=json.dumps(dump_strategy(definition)),
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.flush()
        strategy_id = row.id
        created = _to_out(row).model_dump()
    created["id"] = strategy_id
    return created


@router.get("/{strategy_id}")
def read_strategy(strategy_id: int):
    seed_templates()
    return _to_out(get_strategy(strategy_id)).model_dump()


@router.put("/{strategy_id}")
def update_strategy(strategy_id: int, payload: StrategyUpdate):
    init_db()
    with session_scope() as session:
        row = session.get(Strategy, strategy_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Strategy not found")
        current = StrategyDefinition.model_validate(json.loads(row.definition)).model_dump()
        updates = payload.model_dump(exclude_unset=True)
        current.update(updates)
        definition = parse_definition(current)
        row.name = definition.name
        row.definition = json.dumps(dump_strategy(definition))
        row.updated_at = utcnow()
        session.flush()
        return _to_out(row).model_dump()


@router.delete("/{strategy_id}")
def delete_strategy(strategy_id: int):
    init_db()
    with session_scope() as session:
        row = session.get(Strategy, strategy_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Strategy not found")
        session.delete(row)
    return {"ok": True, "id": strategy_id}


# Keep imported names available for type checkers / notebooks.
_ = (ConstantOperand, IndicatorOperand, PriceOperand, RiskConfig, RuleGroup, Condition)
