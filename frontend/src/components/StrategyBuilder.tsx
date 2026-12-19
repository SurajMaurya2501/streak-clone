"use client";

import { Plus, Trash2 } from "lucide-react";
import { OperandEditor } from "@/components/OperandEditor";
import { Button, Field, Input, Select } from "@/components/ui";
import { OPERATORS, TIMEFRAMES, defaultCondition } from "@/lib/strategy";
import type { Condition, RuleGroup, StrategyDefinition } from "@/lib/types";

function ConditionEditor({
  condition,
  onChange,
  onRemove,
}: {
  condition: Condition;
  onChange: (next: Condition) => void;
  onRemove: () => void;
}) {
  return (
    <div className="grid gap-3 rounded-xl border border-line bg-panel-2/70 p-3">
      <OperandEditor value={condition.left_operand} onChange={(left_operand) => onChange({ ...condition, left_operand })} />
      <Select
        value={condition.operator}
        onChange={(event) => onChange({ ...condition, operator: event.target.value as Condition["operator"] })}
      >
        {OPERATORS.map((item) => (
          <option key={item.value} value={item.value}>
            {item.label}
          </option>
        ))}
      </Select>
      <OperandEditor value={condition.right_operand} onChange={(right_operand) => onChange({ ...condition, right_operand })} />
      <Button type="button" variant="ghost" onClick={onRemove}>
        <Trash2 size={14} /> Remove condition
      </Button>
    </div>
  );
}

function RuleEditor({
  title,
  rules,
  onChange,
}: {
  title: string;
  rules: RuleGroup;
  onChange: (next: RuleGroup) => void;
}) {
  return (
    <div className="grid gap-3">
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold">{title}</h3>
        <Select
          className="max-w-32"
          value={rules.logic}
          onChange={(event) => onChange({ ...rules, logic: event.target.value as RuleGroup["logic"] })}
        >
          <option value="AND">AND</option>
          <option value="OR">OR</option>
        </Select>
      </div>
      {rules.conditions.map((condition, index) => (
        <ConditionEditor
          key={index}
          condition={condition}
          onChange={(next) =>
            onChange({
              ...rules,
              conditions: rules.conditions.map((item, i) => (i === index ? next : item)),
            })
          }
          onRemove={() =>
            onChange({
              ...rules,
              conditions:
                rules.conditions.length === 1
                  ? rules.conditions
                  : rules.conditions.filter((_, i) => i !== index),
            })
          }
        />
      ))}
      <Button
        type="button"
        variant="ghost"
        onClick={() => onChange({ ...rules, conditions: [...rules.conditions, defaultCondition()] })}
      >
        <Plus size={14} /> Add condition
      </Button>
    </div>
  );
}

export function StrategyBuilder({
  value,
  onChange,
}: {
  value: StrategyDefinition;
  onChange: (next: StrategyDefinition) => void;
}) {
  return (
    <div className="grid gap-5">
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Strategy name">
          <Input value={value.name} onChange={(event) => onChange({ ...value, name: event.target.value })} />
        </Field>
        <Field label="Symbols (comma separated)">
          <Input
            value={value.symbols.join(", ")}
            onChange={(event) =>
              onChange({
                ...value,
                symbols: event.target.value
                  .split(",")
                  .map((item) => item.trim().toUpperCase())
                  .filter(Boolean),
              })
            }
          />
        </Field>
        <Field label="Timeframe">
          <Select
            value={value.timeframe}
            onChange={(event) => onChange({ ...value, timeframe: event.target.value as StrategyDefinition["timeframe"] })}
          >
            {TIMEFRAMES.map((item) => (
              <option key={item}>{item}</option>
            ))}
          </Select>
        </Field>
        <Field label="Direction">
          <Select
            value={value.direction}
            onChange={(event) => onChange({ ...value, direction: event.target.value as StrategyDefinition["direction"] })}
          >
            <option value="LONG">LONG</option>
            <option value="SHORT">SHORT</option>
          </Select>
        </Field>
      </div>

      <RuleEditor
        title="Entry rules"
        rules={value.entry_rules}
        onChange={(entry_rules) => onChange({ ...value, entry_rules })}
      />
      <RuleEditor
        title="Exit rules"
        rules={value.exit_rules ?? { logic: "AND", conditions: [defaultCondition("CROSS_BELOW")] }}
        onChange={(exit_rules) => onChange({ ...value, exit_rules })}
      />

      <div className="grid gap-3 md:grid-cols-3">
        <Field label="Stop loss %">
          <Input
            type="number"
            step="0.1"
            value={value.risk.stop_loss_pct}
            onChange={(event) => onChange({ ...value, risk: { ...value.risk, stop_loss_pct: Number(event.target.value) } })}
          />
        </Field>
        <Field label="Target profit %">
          <Input
            type="number"
            step="0.1"
            value={value.risk.target_profit_pct}
            onChange={(event) =>
              onChange({ ...value, risk: { ...value.risk, target_profit_pct: Number(event.target.value) } })
            }
          />
        </Field>
        <Field label="Trailing SL %">
          <Input
            type="number"
            step="0.1"
            value={value.risk.trailing_sl_pct ?? ""}
            onChange={(event) =>
              onChange({
                ...value,
                risk: {
                  ...value.risk,
                  trailing_sl_pct: event.target.value === "" ? null : Number(event.target.value),
                },
              })
            }
          />
        </Field>
        <Field label="Capital per trade">
          <Input
            type="number"
            value={value.risk.capital_per_trade}
            onChange={(event) =>
              onChange({ ...value, risk: { ...value.risk, capital_per_trade: Number(event.target.value) } })
            }
          />
        </Field>
        <Field label="Brokerage %">
          <Input
            type="number"
            step="0.01"
            value={value.risk.brokerage_pct}
            onChange={(event) =>
              onChange({ ...value, risk: { ...value.risk, brokerage_pct: Number(event.target.value) } })
            }
          />
        </Field>
      </div>
    </div>
  );
}
