import { describe, expect, it } from "vitest";
import cases from "../../../fixtures/contracts/units_cases.json";
import opCases from "../../../fixtures/contracts/operation_cases.json";
import { toMm } from "./units";
import { operationErrors } from "./contracts";

describe("golden length cases", () => {
  for (const c of cases.valid) {
    it(`${JSON.stringify(c.value)} ${c.unit} -> ${c.expected_mm} mm`, () => {
      expect(Math.abs(toMm(c.value as number | string, c.unit) - c.expected_mm)).toBeLessThan(1e-9);
    });
  }
  for (const c of cases.invalid) {
    it(`rejects ${JSON.stringify(c.value)} ${c.unit}`, () => {
      expect(() => toMm(c.value as number | string, c.unit)).toThrow();
    });
  }
});

describe("golden operation cases", () => {
  opCases.valid.forEach((op, i) => it(`valid ${i} ${op.op}`, () => expect(operationErrors(op)).toEqual([])));
  opCases.invalid.forEach((op, i) => it(`invalid ${i} ${op.op}`, () => expect(operationErrors(op).length).toBeGreaterThan(0)));
});
