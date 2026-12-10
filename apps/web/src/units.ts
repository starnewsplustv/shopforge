// Length parsing, mirroring packages/contracts/python/shopforge_contracts/units.py.
// Both decoders run against fixtures/contracts/units_cases.json.
export type Unit = "mm" | "cm" | "m" | "in";
export const MM_PER_UNIT: Record<Unit, number> = { mm: 1, cm: 10, m: 1000, in: 25.4 };

const PATTERN = /^\s*(-)?\s*(?:(\d+)(?:-|\s+)(\d+)\/(\d+)|(\d+)\/(\d+)|(\d+(?:\.\d*)?|\.\d+))\s*$/;

export class UnitError extends Error {}

export function parseMagnitude(value: number | string): number {
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new UnitError("non-finite length");
    return value;
  }
  const m = PATTERN.exec(value);
  if (!m) throw new UnitError(`cannot parse length ${JSON.stringify(value)}`);
  const sign = m[1] ? -1 : 1;
  let mag: number;
  if (m[2] !== undefined) {
    if (Number(m[4]) === 0) throw new UnitError("zero denominator");
    mag = Number(m[2]) + Number(m[3]) / Number(m[4]);
  } else if (m[5] !== undefined) {
    if (Number(m[6]) === 0) throw new UnitError("zero denominator");
    mag = Number(m[5]) / Number(m[6]);
  } else {
    mag = Number(m[7]);
  }
  return sign * mag;
}

export function toMm(value: number | string, unit: string): number {
  if (!(unit in MM_PER_UNIT)) throw new UnitError(`unsupported unit ${unit}`);
  const mm = parseMagnitude(value) * MM_PER_UNIT[unit as Unit];
  return Math.round(mm * 1e9) / 1e9;
}

export function fmtMm(v: number): string {
  return `${Number(v.toFixed(3))} mm`;
}
