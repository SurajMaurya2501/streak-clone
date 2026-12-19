"use client";

import { Input, Select } from "@/components/ui";
import { INDICATORS, MATH_OPS, OFFSETS, defaultOperand } from "@/lib/strategy";
import type {
  FundamentalField,
  IndicatorField,
  IndicatorName,
  MathOp,
  Operand,
  PriceName,
  PriceSource,
} from "@/lib/types";

const PERIOD_INDICATORS = new Set<IndicatorName>([
  "SMA",
  "EMA",
  "WMA",
  "RSI",
  "BBANDS",
  "SUPERTREND",
  "VOLUME_SMA",
  "ADX",
  "ATR",
  "STOCH",
  "WILLR",
  "CCI",
  "VWAP",
  "MAX",
  "MIN",
  "PCT_CHANGE",
  "TMA",
  "RMA",
  "TEMA",
  "HMA",
  "VWMA",
  "STD",
  "SUM",
  "FORCE_INDEX",
  "AROON_UP",
  "AROON_DOWN",
  "AROON_OSC",
  "BB_PCT",
]);

export function OperandEditor({
  value,
  onChange,
  depth = 0,
}: {
  value: Operand;
  onChange: (next: Operand) => void;
  depth?: number;
}) {
  return (
    <div className="grid gap-2">
      <div className="grid gap-2 md:grid-cols-4">
        {value.type !== "constant" && value.type !== "fundamental" && (
          <Select
            value={String(value.offset ?? 0)}
            onChange={(event) => onChange({ ...value, offset: Number(event.target.value) })}
          >
            {OFFSETS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </Select>
        )}
        <Select
          value={value.type}
          onChange={(event) => onChange(defaultOperand(event.target.value as Operand["type"]))}
        >
          <option value="price">Stock attribute</option>
          <option value="indicator">Indicator</option>
          <option value="fundamental">Fundamental</option>
          <option value="constant">Number</option>
          {depth < 3 && <option value="math">Math expression</option>}
        </Select>
        {value.type === "price" && (
          <Select
            value={value.name}
            onChange={(event) => onChange({ ...value, name: event.target.value as PriceName })}
          >
            <option>OPEN</option>
            <option>HIGH</option>
            <option>LOW</option>
            <option>CLOSE</option>
            <option>VOLUME</option>
          </Select>
        )}
        {value.type === "fundamental" && (
          <Select
            value={value.field}
            onChange={(event) => onChange({ type: "fundamental", field: event.target.value as FundamentalField })}
          >
            <option value="EPS">EPS</option>
            <option value="PE">P/E</option>
            <option value="MARKET_CAP">Market cap</option>
            <option value="BOOK_VALUE">Book value</option>
            <option value="PB">Price/Book</option>
            <option value="DIVIDEND_YIELD">Dividend yield %</option>
            <option value="REVENUE">Revenue</option>
            <option value="NET_INCOME">Net income</option>
            <option value="REVENUE_YOY_PCT">YoY revenue %</option>
            <option value="NET_INCOME_YOY_PCT">YoY net income %</option>
          </Select>
        )}
        {value.type === "constant" && (
          <Input
            type="number"
            step="any"
            value={value.value}
            onChange={(event) => onChange({ type: "constant", value: Number(event.target.value) })}
          />
        )}
        {value.type === "indicator" && (
          <>
            <Select
              value={value.name}
              onChange={(event) =>
                onChange({
                  type: "indicator",
                  name: event.target.value as IndicatorName,
                  field: "value",
                  offset: value.offset ?? 0,
                })
              }
            >
              {INDICATORS.map((name) => (
                <option key={name}>{name}</option>
              ))}
            </Select>
            {PERIOD_INDICATORS.has(value.name) && (
              <Input
                type="number"
                min={1}
                placeholder="Period"
                value={value.period ?? ""}
                onChange={(event) => onChange({ ...value, period: Number(event.target.value) })}
              />
            )}
            {(value.name === "MAX" || value.name === "MIN") && (
              <Select
                value={value.source ?? (value.name === "MAX" ? "HIGH" : "LOW")}
                onChange={(event) => onChange({ ...value, source: event.target.value as PriceSource })}
              >
                <option>HIGH</option>
                <option>LOW</option>
                <option>CLOSE</option>
                <option>OPEN</option>
                <option>VOLUME</option>
                <option>RANGE</option>
                <option>HL2</option>
                <option>HLC3</option>
                <option>OHLC4</option>
              </Select>
            )}
            {value.name === "MACD" && (
              <>
                <Input type="number" placeholder="Fast" value={value.fast ?? 12} onChange={(event) => onChange({ ...value, fast: Number(event.target.value) })} />
                <Input type="number" placeholder="Slow" value={value.slow ?? 26} onChange={(event) => onChange({ ...value, slow: Number(event.target.value) })} />
                <Input type="number" placeholder="Signal" value={value.signal ?? 9} onChange={(event) => onChange({ ...value, signal: Number(event.target.value) })} />
                <Select
                  value={value.field ?? "macd"}
                  onChange={(event) => onChange({ ...value, field: event.target.value as IndicatorField })}
                >
                  <option value="macd">MACD</option>
                  <option value="signal">Signal</option>
                  <option value="hist">Histogram</option>
                </Select>
              </>
            )}
            {value.name === "STOCH" && (
              <Select
                value={value.field ?? "k"}
                onChange={(event) => onChange({ ...value, field: event.target.value as IndicatorField })}
              >
                <option value="k">%K</option>
                <option value="d">%D</option>
              </Select>
            )}
            {value.name === "BBANDS" && (
              <>
                <Input
                  type="number"
                  step="0.1"
                  placeholder="Std dev"
                  value={value.std_dev ?? 2}
                  onChange={(event) => onChange({ ...value, std_dev: Number(event.target.value) })}
                />
                <Select
                  value={value.field ?? "mid"}
                  onChange={(event) => onChange({ ...value, field: event.target.value as IndicatorField })}
                >
                  <option value="upper">Upper</option>
                  <option value="mid">Mid</option>
                  <option value="lower">Lower</option>
                </Select>
              </>
            )}
            {value.name === "SUPERTREND" && (
              <>
                <Input
                  type="number"
                  step="0.1"
                  placeholder="Multiplier"
                  value={value.multiplier ?? 3}
                  onChange={(event) => onChange({ ...value, multiplier: Number(event.target.value) })}
                />
                <Select
                  value={value.field ?? "value"}
                  onChange={(event) => onChange({ ...value, field: event.target.value as IndicatorField })}
                >
                  <option value="value">Value</option>
                  <option value="direction">Direction</option>
                </Select>
              </>
            )}
          </>
        )}
        {value.type === "math" && (
          <Select
            value={value.operator}
            onChange={(event) => {
              const operator = event.target.value as MathOp;
              const unary = ["abs", "ceil", "floor", "square", "sqrt", "log", "log10"].includes(operator);
              onChange({
                ...value,
                operator,
                right: unary ? null : value.right ?? { type: "constant", value: 1 },
              });
            }}
          >
            {MATH_OPS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </Select>
        )}
      </div>
      {value.type === "math" && (
        <div className="grid gap-2 rounded-xl border border-line/80 bg-panel/60 p-3">
          <p className="text-[11px] uppercase tracking-wide text-muted">Left expression</p>
          <OperandEditor
            value={value.left}
            depth={depth + 1}
            onChange={(left) => onChange({ ...value, left })}
          />
          {!["abs", "ceil", "floor", "square", "sqrt", "log", "log10"].includes(value.operator) && (
            <>
              <p className="text-[11px] uppercase tracking-wide text-muted">Right expression</p>
              <OperandEditor
                value={value.right ?? { type: "constant", value: 1 }}
                depth={depth + 1}
                onChange={(right) => onChange({ ...value, right })}
              />
            </>
          )}
        </div>
      )}
    </div>
  );
}
