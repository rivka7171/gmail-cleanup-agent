import type { Criteria, Risk, UsageStep } from "./types";
import { EMPTY_CRITERIA } from "./types";

export const RISK_HE: Record<Risk, string> = { low: "נמוך", medium: "בינוני", high: "גבוה" };
export const RISK_ORDER: Record<Risk, number> = { low: 0, medium: 1, high: 2 };

export function fmtSize(n: number): string {
  if (n >= 1024 * 1024 * 1024) return `${(n / 1024 / 1024 / 1024).toFixed(1)}GB`;
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)}MB`;
  return `${Math.max(1, Math.round(n / 1024))}KB`;
}

export function fmtCost(n: number): string {
  if (n === 0) return "$0";
  return n < 0.0001 ? `<$0.0001` : `$${n.toFixed(4)}`;
}

export function fmtDate(raw: string): string {
  const d = new Date(raw);
  return isNaN(d.getTime()) ? raw.slice(0, 16) : d.toLocaleDateString("he-IL");
}

export function sumUsage(steps: UsageStep[]) {
  return steps.reduce(
    (a, s) => ({
      tokens: a.tokens + s.total_tokens,
      actual: a.actual + s.cost_actual,
      theoretical: a.theoretical + s.cost_theoretical,
    }),
    { tokens: 0, actual: 0, theoretical: 0 },
  );
}

/** Form-only helpers: the age field is edited as "value + unit" but stored as days. */
export type AgeUnit = "days" | "months" | "years";
const UNIT_DAYS: Record<AgeUnit, number> = { days: 1, months: 30, years: 365 };

export interface FormState extends Omit<Criteria, "older_than_days" | "larger_mb" | "smaller_mb"> {
  ageValue: string;
  ageUnit: AgeUnit;
  larger_mb: string;
  smaller_mb: string;
}

export const EMPTY_FORM: FormState = {
  ...EMPTY_CRITERIA, ageValue: "", ageUnit: "months", larger_mb: "", smaller_mb: "",
};

export function toCriteria(f: FormState): Criteria {
  const { ageValue, ageUnit, larger_mb, smaller_mb, ...rest } = f;
  const age = parseFloat(ageValue);
  return {
    ...rest,
    older_than_days: isFinite(age) && age > 0 ? Math.round(age * UNIT_DAYS[ageUnit]) : null,
    larger_mb: parseFloat(larger_mb) > 0 ? parseFloat(larger_mb) : null,
    smaller_mb: parseFloat(smaller_mb) > 0 ? parseFloat(smaller_mb) : null,
    after: f.after || null,
    before: f.before || null,
  };
}

export function fromCriteria(c: Partial<Criteria>): FormState {
  const merged = { ...EMPTY_CRITERIA, ...c };
  let ageValue = "";
  let ageUnit: AgeUnit = "months";
  const days = merged.older_than_days;
  if (days) {
    if (days % 365 === 0) { ageValue = String(days / 365); ageUnit = "years"; }
    else if (days % 30 === 0) { ageValue = String(days / 30); ageUnit = "months"; }
    else { ageValue = String(days); ageUnit = "days"; }
  }
  const { older_than_days: _o, larger_mb, smaller_mb, ...rest } = merged;
  return { ...rest, ageValue, ageUnit,
    larger_mb: larger_mb ? String(larger_mb) : "", smaller_mb: smaller_mb ? String(smaller_mb) : "" };
}
