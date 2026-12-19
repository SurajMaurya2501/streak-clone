import type {
  CompareOp,
  Condition,
  IndicatorName,
  MathOp,
  Operand,
  StrategyDefinition,
} from "./types";

export const TIMEFRAMES = ["1m", "5m", "15m", "1h", "1D"] as const;
export const SCAN_TIMEFRAMES = ["5m", "15m", "1h", "1D", "1W", "1M"] as const;
export const OFFSETS = [
  { value: 0, label: "Latest" },
  { value: 1, label: "1 bar ago" },
  { value: 2, label: "2 bars ago" },
  { value: 3, label: "3 bars ago" },
  { value: 5, label: "5 bars ago" },
  { value: 10, label: "10 bars ago" },
];
export const MATH_OPS: { value: MathOp; label: string }[] = [
  { value: "+", label: "Add (+)" },
  { value: "-", label: "Subtract (−)" },
  { value: "*", label: "Multiply (×)" },
  { value: "/", label: "Divide (÷)" },
  { value: "abs", label: "Absolute (abs)" },
  { value: "min", label: "Min (a,b)" },
  { value: "max", label: "Max (a,b)" },
  { value: "greatest", label: "Greatest (a,b)" },
  { value: "least", label: "Least (a,b)" },
  { value: "ceil", label: "Ceil (a)" },
  { value: "floor", label: "Floor (a)" },
  { value: "round", label: "Round (a,n)" },
  { value: "square", label: "Square (a)" },
  { value: "sqrt", label: "Sqrt (a)" },
  { value: "log", label: "Log (a)" },
  { value: "log10", label: "Log10 (a)" },
];
export const OPERATORS: { value: CompareOp; label: string }[] = [
  { value: ">", label: "Greater than" },
  { value: "<", label: "Less than" },
  { value: ">=", label: "Greater or equal" },
  { value: "<=", label: "Less or equal" },
  { value: "CROSS_ABOVE", label: "Crosses above" },
  { value: "CROSS_BELOW", label: "Crosses below" },
];
export const INDICATORS: IndicatorName[] = [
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
  "BODY_PCT",
  "PCT_CHANGE",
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
];

export function defaultOperand(kind: Operand["type"] = "indicator"): Operand {
  if (kind === "price") return { type: "price", name: "CLOSE", offset: 0 };
  if (kind === "constant") return { type: "constant", value: 30 };
  if (kind === "fundamental") return { type: "fundamental", field: "EPS" };
  if (kind === "math") {
    return {
      type: "math",
      operator: "*",
      left: { type: "price", name: "CLOSE", offset: 0 },
      right: { type: "constant", value: 1.05 },
      offset: 0,
    };
  }
  return { type: "indicator", name: "EMA", period: 9, field: "value" };
}

export function defaultCondition(operator: CompareOp = "CROSS_ABOVE"): Condition {
  return {
    left_operand: { type: "indicator", name: "EMA", period: 9, field: "value" },
    operator,
    right_operand: { type: "indicator", name: "EMA", period: 21, field: "value" },
  };
}

export function emptyStrategy(): StrategyDefinition {
  return {
    name: "Untitled strategy",
    symbols: ["RELIANCE"],
    timeframe: "1D",
    direction: "LONG",
    entry_rules: { logic: "AND", conditions: [defaultCondition()] },
    exit_rules: {
      logic: "AND",
      conditions: [
        {
          left_operand: { type: "indicator", name: "EMA", period: 9, field: "value" },
          operator: "CROSS_BELOW",
          right_operand: { type: "indicator", name: "EMA", period: 21, field: "value" },
        },
      ],
    },
    risk: {
      stop_loss_pct: 2,
      target_profit_pct: 4,
      trailing_sl_pct: 1.5,
      capital_per_trade: 100000,
      brokerage_pct: 0.03,
    },
  };
}

export function operandLabel(operand: Operand): string {
  const hasOffset = operand.type === "price" || operand.type === "indicator" || operand.type === "math";
  const offsetValue = hasOffset ? operand.offset ?? 0 : 0;
  const offset = offsetValue ? `${offsetValue} ago ` : "";
  if (operand.type === "price") return `${offset}${operand.name}`;
  if (operand.type === "constant") return String(operand.value);
  if (operand.type === "fundamental") return operand.field;
  if (operand.type === "math") {
    if (operand.operator === "abs") return `${offset}abs(${operandLabel(operand.left)})`;
    return `${offset}(${operandLabel(operand.left)} ${operand.operator} ${operand.right ? operandLabel(operand.right) : "?"})`;
  }
  const extras = [
    operand.period ? String(operand.period) : "",
    operand.name === "MACD" ? `${operand.fast ?? 12}/${operand.slow ?? 26}/${operand.signal ?? 9}` : "",
    operand.name === "SUPERTREND" ? `x${operand.multiplier ?? 3}` : "",
    operand.source ?? "",
    operand.field && operand.field !== "value" ? operand.field : "",
  ]
    .filter(Boolean)
    .join(" ");
  return extras ? `${offset}${operand.name} ${extras}` : `${offset}${operand.name}`;
}
