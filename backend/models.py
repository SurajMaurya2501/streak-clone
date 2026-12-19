"""Pydantic models for the no-code strategy schema and API payloads."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, Field, field_validator, model_validator

Timeframe = Literal["1m", "5m", "15m", "1h", "1D"]
ScanTimeframe = Literal["1m", "5m", "15m", "1h", "1D", "1W", "1M"]
Direction = Literal["LONG", "SHORT"]
LogicOp = Literal["AND", "OR"]
CompareOp = Literal[">", "<", ">=", "<=", "CROSS_ABOVE", "CROSS_BELOW"]
MathOp = Literal[
    "+",
    "-",
    "*",
    "/",
    "abs",
    "min",
    "max",
    "greatest",
    "least",
    "ceil",
    "floor",
    "round",
    "square",
    "sqrt",
    "log",
    "log10",
]
IndicatorName = Literal[
    "SMA",
    "EMA",
    "WMA",
    "RSI",
    "MACD",
    "SUPERTREND",
    "BBANDS",
    "VOLUME",
    "VOLUME_SMA",
    "ADX",
    "ATR",
    "STOCH",
    "WILLR",
    "CCI",
    "VWAP",
    "MAX",
    "MIN",
    "RANGE",
    "BODY",
    "PCT_CHANGE",
    "BODY_PCT",
    "HL2",
    "HLC3",
    "OHLC4",
    "TMA",
    "RMA",
    "TEMA",
    "HMA",
    "VWMA",
    "STD",
    "SUM",
    "OBV",
    "ACC_DIST",
    "FORCE_INDEX",
    "AROON_UP",
    "AROON_DOWN",
    "AROON_OSC",
    "ICHIMOKU_BASE",
    "ICHIMOKU_CONVERSION",
    "ICHIMOKU_SPAN_A",
    "ICHIMOKU_SPAN_B",
    "ICHIMOKU_CLOUD_TOP",
    "ICHIMOKU_CLOUD_BOTTOM",
    "BB_PCT",
    "GREEN_CANDLE",
    "RED_CANDLE",
    "DOJI",
    "GRAVESTONE_DOJI",
    "HAMMER",
    "INVERTED_HAMMER",
    "THREE_WHITE_SOLDIERS",
    "THREE_BLACK_CROWS",
]
PriceName = Literal["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]
IndicatorField = Literal[
    "value",
    "macd",
    "signal",
    "hist",
    "upper",
    "mid",
    "lower",
    "direction",
    "k",
    "d",
    "base",
    "conversion",
    "span_a",
    "span_b",
    "cloud_top",
    "cloud_bottom",
]
PriceSource = Literal["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME", "RANGE", "HL2", "HLC3", "OHLC4"]
FundamentalField = Literal[
    "EPS",
    "PE",
    "MARKET_CAP",
    "BOOK_VALUE",
    "PB",
    "DIVIDEND_YIELD",
    "REVENUE",
    "NET_INCOME",
    "REVENUE_YOY_PCT",
    "NET_INCOME_YOY_PCT",
]


class IndicatorOperand(BaseModel):
    type: Literal["indicator"] = "indicator"
    name: IndicatorName
    period: int | None = Field(default=None, ge=1, le=500)
    fast: int | None = Field(default=None, ge=1, le=200)
    slow: int | None = Field(default=None, ge=1, le=400)
    signal: int | None = Field(default=None, ge=1, le=100)
    multiplier: float | None = Field(default=None, ge=0.1, le=20)
    std_dev: float | None = Field(default=None, ge=0.1, le=10)
    field: IndicatorField = "value"
    source: PriceSource | None = None
    offset: int = Field(default=0, ge=0, le=250)

    @model_validator(mode="after")
    def apply_defaults(self) -> "IndicatorOperand":
        if self.name in {"SMA", "EMA", "WMA", "TMA", "RMA", "TEMA", "HMA", "VWMA", "STD", "SUM", "RSI", "VOLUME_SMA"} and self.period is None:
            self.period = 14 if self.name == "RSI" else 20
        if self.name == "MACD":
            self.fast = self.fast or 12
            self.slow = self.slow or 26
            self.signal = self.signal or 9
            if self.field == "value":
                self.field = "macd"
        if self.name == "SUPERTREND":
            self.period = self.period or 10
            self.multiplier = self.multiplier or 3.0
        if self.name == "BBANDS":
            self.period = self.period or 20
            self.std_dev = self.std_dev or 2.0
            if self.field == "value":
                self.field = "mid"
        if self.name in {"ADX", "ATR", "STOCH", "WILLR", "CCI", "FORCE_INDEX", "AROON_UP", "AROON_DOWN", "AROON_OSC"} and self.period is None:
            self.period = 20 if self.name == "CCI" else 14
        if self.name == "STOCH" and self.field == "value":
            self.field = "k"
        if self.name == "VWAP" and self.period is None:
            self.period = 20
        if self.name in {"MAX", "MIN"}:
            self.period = self.period or 20
            self.source = self.source or ("HIGH" if self.name == "MAX" else "LOW")
        if self.name == "PCT_CHANGE" and self.period is None:
            self.period = 1
        if self.name in {"ICHIMOKU_BASE", "ICHIMOKU_CONVERSION", "ICHIMOKU_SPAN_A", "ICHIMOKU_SPAN_B", "ICHIMOKU_CLOUD_TOP", "ICHIMOKU_CLOUD_BOTTOM"}:
            if self.period is None:
                self.period = 9
        return self


class PriceOperand(BaseModel):
    type: Literal["price"] = "price"
    name: PriceName
    offset: int = Field(default=0, ge=0, le=250)


class ConstantOperand(BaseModel):
    type: Literal["constant"] = "constant"
    value: float


class FundamentalOperand(BaseModel):
    type: Literal["fundamental"] = "fundamental"
    field: FundamentalField


class MathOperand(BaseModel):
    """Nested arithmetic expression, matching Chartink +, -, *, / and abs()."""

    type: Literal["math"] = "math"
    left: "Operand"
    operator: MathOp
    right: "Operand | None" = None
    offset: int = Field(default=0, ge=0, le=250)

    @model_validator(mode="after")
    def require_right_for_binary(self) -> "MathOperand":
        if self.operator != "abs" and self.right is None:
            raise ValueError("Binary math operators require a right operand")
        return self


Operand = Annotated[
    Union[IndicatorOperand, PriceOperand, ConstantOperand, FundamentalOperand, MathOperand],
    Field(discriminator="type"),
]


class Condition(BaseModel):
    left_operand: Operand
    operator: CompareOp
    right_operand: Operand


class RuleGroup(BaseModel):
    logic: LogicOp = "AND"
    conditions: list[Condition] = Field(min_length=1)


class RiskConfig(BaseModel):
    stop_loss_pct: float = Field(gt=0, le=50)
    target_profit_pct: float = Field(gt=0, le=100)
    trailing_sl_pct: float | None = Field(default=None, gt=0, le=50)
    capital_per_trade: float = Field(gt=0)
    brokerage_pct: float = Field(ge=0, le=5)


class StrategyDefinition(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    symbols: list[str] = Field(min_length=1)
    timeframe: Timeframe
    direction: Direction
    entry_rules: RuleGroup
    exit_rules: RuleGroup | None = None
    risk: RiskConfig

    @field_validator("symbols")
    @classmethod
    def normalize_symbols(cls, symbols: list[str]) -> list[str]:
        cleaned = []
        seen: set[str] = set()
        for item in symbols:
            token = item.strip()
            if token and token.upper() not in seen:
                cleaned.append(token)
                seen.add(token.upper())
        if not cleaned:
            raise ValueError("At least one symbol is required")
        return cleaned

    @field_validator("timeframe", mode="before")
    @classmethod
    def normalize_tf(cls, value: str) -> str:
        mapping = {"1d": "1D", "1D": "1D", "d": "1D", "60m": "1h"}
        return mapping.get(str(value), str(value))


class StrategyCreate(StrategyDefinition):
    pass


class StrategyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    symbols: list[str] | None = None
    timeframe: Timeframe | None = None
    direction: Direction | None = None
    entry_rules: RuleGroup | None = None
    exit_rules: RuleGroup | None = None
    risk: RiskConfig | None = None


class StrategyOut(BaseModel):
    id: int
    name: str
    definition: StrategyDefinition
    created_at: str
    updated_at: str


class BacktestRequest(BaseModel):
    strategy_id: int | None = None
    definition: StrategyDefinition | None = None
    symbol: str | None = None
    start: str | None = None
    end: str | None = None
    lookback_days: int | None = Field(default=None, ge=5, le=3650)

    @model_validator(mode="after")
    def require_source(self) -> "BacktestRequest":
        if self.strategy_id is None and self.definition is None:
            raise ValueError("Provide strategy_id or an ad-hoc definition")
        return self


class ScanDefinition(BaseModel):
    name: str = Field(default="Custom scan", min_length=1, max_length=128)
    timeframe: ScanTimeframe = "1D"
    filters: RuleGroup


class ScanRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list)
    basket: str | None = None
    watchlist_id: int | None = None
    strategy_id: int | None = None
    definition: StrategyDefinition | None = None
    scan: ScanDefinition | None = None
    timeframe: ScanTimeframe | None = None

    @model_validator(mode="after")
    def require_rules(self) -> "ScanRequest":
        if self.strategy_id is None and self.definition is None and self.scan is None:
            raise ValueError("Provide strategy_id, definition, or scan filters")
        return self


class SavedScanCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    scan: ScanDefinition


class ChartMatchConfigUpdate(BaseModel):
    root_path: str = Field(min_length=1, max_length=1024)
    recursive: bool = True
    local_only: bool = True
    max_candidates: int = Field(default=50000, ge=100, le=500000)


class ChartMatchConfigOut(ChartMatchConfigUpdate):
    updated_at: str | None = None
    is_index_ready: bool = False
    indexed_file_count: int = 0
    indexed_at: str | None = None
    indexed_root_path: str | None = None


class ChartMatchIndexRequest(BaseModel):
    rebuild: bool = False


class ChartMatchIndexStats(BaseModel):
    total_indexed: int
    added: int
    updated: int
    removed: int
    skipped: int
    is_index_ready: bool = False
    indexed_file_count: int = 0
    indexed_at: str | None = None


class ChartMatchResultRow(BaseModel):
    image_id: int | None = None
    file_path: str
    file_name: str
    score: float
    distance: float
    width: int | None = None
    height: int | None = None
    mtime_ns: int


class ChartMatchQueryResponse(BaseModel):
    query_file: str
    top_k: int
    min_score: float
    indexed_images: int
    matches: list[ChartMatchResultRow]
    message: str | None = None


class DeployRequest(BaseModel):
    strategy_id: int
    name: str | None = None
    capital: float | None = Field(default=None, gt=0)


def operand_key(operand: Operand) -> str:
    if isinstance(operand, ConstantOperand):
        return f"const:{operand.value}"
    if isinstance(operand, PriceOperand):
        return f"price:{operand.name}:{operand.offset}"
    if isinstance(operand, FundamentalOperand):
        return f"fundamental:{operand.field}"
    if isinstance(operand, MathOperand):
        right = operand_key(operand.right) if operand.right is not None else ""
        return f"math:{operand.operator}:{operand_key(operand.left)}:{right}:{operand.offset}"
    parts = [
        operand.name,
        str(operand.period or ""),
        str(operand.fast or ""),
        str(operand.slow or ""),
        str(operand.signal or ""),
        str(operand.multiplier or ""),
        str(operand.std_dev or ""),
        operand.field,
        str(operand.source or ""),
        str(operand.offset or 0),
    ]
    return "ind:" + ":".join(parts)


def dump_strategy(definition: StrategyDefinition) -> dict[str, Any]:
    return definition.model_dump(mode="json")


MathOperand.model_rebuild()
Condition.model_rebuild()
RuleGroup.model_rebuild()
StrategyDefinition.model_rebuild()
ScanDefinition.model_rebuild()
