"use client";

import { Plus, Trash2 } from "lucide-react";
import { OperandEditor } from "@/components/OperandEditor";
import { Button, Select } from "@/components/ui";
import { OPERATORS, defaultCondition } from "@/lib/strategy";
import type { Condition, RuleGroup } from "@/lib/types";

export function ScanBuilder({
  rules,
  onChange,
}: {
  rules: RuleGroup;
  onChange: (next: RuleGroup) => void;
}) {
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span>Stock passes</span>
        <Select
          className="w-28"
          value={rules.logic}
          onChange={(event) => onChange({ ...rules, logic: event.target.value as RuleGroup["logic"] })}
        >
          <option value="AND">all</option>
          <option value="OR">any</option>
        </Select>
        <span>of the below filters</span>
      </div>
      {rules.conditions.map((condition, index) => (
        <div key={index} className="grid gap-2 rounded-xl border border-line bg-panel-2/70 p-3">
          <OperandEditor
            value={condition.left_operand}
            onChange={(left_operand) =>
              onChange({
                ...rules,
                conditions: rules.conditions.map((item, i) => (i === index ? { ...item, left_operand } : item)),
              })
            }
          />
          <Select
            value={condition.operator}
            onChange={(event) =>
              onChange({
                ...rules,
                conditions: rules.conditions.map((item, i) =>
                  i === index ? { ...item, operator: event.target.value as Condition["operator"] } : item,
                ),
              })
            }
          >
            {OPERATORS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </Select>
          <OperandEditor
            value={condition.right_operand}
            onChange={(right_operand) =>
              onChange({
                ...rules,
                conditions: rules.conditions.map((item, i) => (i === index ? { ...item, right_operand } : item)),
              })
            }
          />
          <Button
            type="button"
            variant="ghost"
            onClick={() =>
              onChange({
                ...rules,
                conditions:
                  rules.conditions.length === 1
                    ? rules.conditions
                    : rules.conditions.filter((_, i) => i !== index),
              })
            }
          >
            <Trash2 size={14} /> Remove filter
          </Button>
        </div>
      ))}
      <Button
        type="button"
        variant="ghost"
        onClick={() => onChange({ ...rules, conditions: [...rules.conditions, defaultCondition(">")] })}
      >
        <Plus size={14} /> Add filter
      </Button>
    </div>
  );
}
