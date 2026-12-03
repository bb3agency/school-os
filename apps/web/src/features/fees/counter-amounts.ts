import { toPaise, type CounterMode, type DueLine } from "./data";

/**
 * The amounts parents pay most, worked out from the lines on the screen (FR-UI-070): what is
 * overdue, the next instalment, everything. Whole paise, like the rest of the fees module.
 */
export interface QuickAmount {
  id: "overdue" | "instalment" | "all";
  paise: number;
  /** The instalment's own name ("Term 1"). */
  label?: string;
}

type Line = Pick<DueLine, "instalment_no" | "label" | "due" | "collectable" | "overdue">;

const open = (lines: readonly Line[]) =>
  lines
    .map((line) => ({ line, paise: toPaise(line.due) ?? 0 }))
    .filter(({ line, paise }) => line.collectable && paise > 0);

/** What paying each instalment in turn comes to, the earlier ones included. */
export function instalmentTotals(lines: readonly Line[]): { label: string; paise: number }[] {
  const out: { no: number; label: string; paise: number }[] = [];
  let sum = 0;
  for (const { line, paise } of open(lines)) {
    sum += paise;
    const last = out.at(-1);
    if (last?.no === line.instalment_no) last.paise = sum;
    else out.push({ no: line.instalment_no, label: line.label, paise: sum });
  }
  return out.map(({ label, paise }) => ({ label, paise }));
}

function overduePaise(lines: readonly Line[]): number {
  return open(lines).reduce((sum, { line, paise }) => sum + (line.overdue ? paise : 0), 0);
}

/** One to three amounts, the smallest first; none when there is nothing to choose between. */
export function quickAmounts(lines: readonly Line[], collectable: number): QuickAmount[] {
  const out: QuickAmount[] = [];
  const add = (one: QuickAmount) => {
    if (one.paise > 0 && one.paise <= collectable && !out.some((x) => x.paise === one.paise)) {
      out.push(one);
    }
  };
  add({ id: "overdue", paise: overduePaise(lines) });
  const first = instalmentTotals(lines)[0];
  if (first && first.paise < collectable) {
    add({ id: "instalment", paise: first.paise, label: first.label });
  }
  add({ id: "all", paise: collectable });
  return out.length < 2 ? [] : out.sort((a, b) => a.paise - b.paise);
}

/**
 * What the amount starts with (FR-FIT-053): what is overdue, else the next instalment. Most
 * parents pay exactly that, and Enter pressed too soon never takes a whole year's fee.
 */
export function startAmount(lines: readonly Line[], collectable: number): number {
  const first = overduePaise(lines) || instalmentTotals(lines)[0]?.paise || collectable;
  return Math.min(first, collectable);
}

/**
 * Up and Down in the amount: one instalment more or less, never above what is due nor below
 * the first instalment. The same amount when there is nothing further that way.
 */
export function stepAmount(
  lines: readonly Line[],
  collectable: number,
  current: number,
  direction: "up" | "down",
): number {
  const stops = [
    ...new Set([
      ...instalmentTotals(lines).map((one) => one.paise),
      overduePaise(lines),
      collectable,
    ]),
  ]
    .filter((paise) => paise > 0 && paise <= collectable)
    .sort((a, b) => a - b);
  return direction === "up"
    ? (stops.find((paise) => paise > current) ?? current)
    : (stops.findLast((paise) => paise < current) ?? current);
}

/** Cash handed over against the receipt: what goes back, or what is still missing. */
export function cashChange(
  given: string,
  amount: string,
): { kind: "return" | "short" | "exact"; paise: number } | null {
  const got = toPaise(given);
  const due = toPaise(amount);
  if (got === null || due === null || got <= 0 || due <= 0) return null;
  const diff = got - due;
  return diff === 0
    ? { kind: "exact", paise: 0 }
    : { kind: diff > 0 ? "return" : "short", paise: Math.abs(diff) };
}

/** The field to type in next after a mode is chosen from the amount; cash asks for nothing. */
export const FIRST_FIELD: Partial<Record<CounterMode, string>> = {
  cheque: "fee-cheque-number",
  bank_transfer: "fee-reference",
  upi_qr: "fee-utr",
  card: "fee-approval-code",
};

/**
 * Banks suggested while a cheque's bank is typed (a `datalist`: any other name can be typed,
 * and a browser without it shows a plain box). Banks with branches in Andhra Pradesh and
 * Telangana; a suggestion only, never checked.
 */
export const BANK_NAMES = [
  "State Bank of India",
  "Union Bank of India",
  "Canara Bank",
  "Indian Bank",
  "Bank of Baroda",
  "Punjab National Bank",
  "Bank of India",
  "Central Bank of India",
  "Indian Overseas Bank",
  "UCO Bank",
  "Bank of Maharashtra",
  "Punjab & Sind Bank",
  "Andhra Pradesh Grameena Bank",
  "Telangana Grameena Bank",
  "HDFC Bank",
  "ICICI Bank",
  "Axis Bank",
  "Kotak Mahindra Bank",
  "IDBI Bank",
  "IndusInd Bank",
  "Yes Bank",
  "IDFC FIRST Bank",
  "Federal Bank",
  "South Indian Bank",
  "Karnataka Bank",
  "Karur Vysya Bank",
  "City Union Bank",
  "Tamilnad Mercantile Bank",
  "RBL Bank",
  "Bandhan Bank",
  "AU Small Finance Bank",
] as const;
