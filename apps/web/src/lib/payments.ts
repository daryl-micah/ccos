import type { CiPaymentStatus } from "./types";

/** Indian FY (Apr-Mar) label for a date, e.g. 2026-03-31 -> "2025-26". Same rule as the API. */
export function fyOf(d: Date = new Date()): string {
  const y = d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1;
  return `${y}-${String((y + 1) % 100).padStart(2, "0")}`;
}

/** Current FY first, then the previous `count - 1`. */
export function fyOptions(count = 5): string[] {
  const start = Number(fyOf().slice(0, 4));
  return Array.from({ length: count }, (_, i) => {
    const y = start - i;
    return `${y}-${String((y + 1) % 100).padStart(2, "0")}`;
  });
}

/** INR to the paisa (formatCurrency rounds to whole rupees). */
export function formatInr(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const n = Number(value);
  if (Number.isNaN(n)) return "—";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(n);
}

export const PAYMENT_STATUS_VARIANT: Record<
  CiPaymentStatus["status"],
  "success" | "warning" | "destructive" | "muted" | "secondary"
> = {
  paid: "success",
  partial: "warning",
  unpaid: "secondary",
  overpaid: "destructive",
  no_fee: "muted",
};

export const TDS_CAVEAT = "Suggested - verify with your CA";
