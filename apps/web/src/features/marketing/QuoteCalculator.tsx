"use client";

import { useState } from "react";
import { cn } from "@/lib/cn";
import { AI_BUNDLE_PRICES, PLAN_PRICES, firstInvoice, rupees } from "./catalogue";

type Plan = keyof typeof PLAN_PRICES;
type Bundle = keyof typeof AI_BUNDLE_PRICES | "none";
const PLANS = Object.keys(PLAN_PRICES) as Plan[];
const BUNDLES = ["none", "lite", "standard", "high"] as const satisfies readonly Bundle[];

export interface QuoteLabels {
  plan: string;
  bundle: string;
  title: string;
  oneTime: string;
  gst: string;
  first: string;
  later: string;
  note: string;
  plans: Record<Plan, { name: string; line: string }>;
  bundles: Record<Bundle, { name: string; line: string }>;
}

/**
 * /pricing: choose a plan and an AI bundle and read the first invoice (FR-UI-062). Amounts
 * come only from `catalogue.ts`, worked out in paise as the billing module does; texts come in
 * as props from the server page, so no message reaches the browser twice. Native radio groups:
 * arrow keys, names and the checked state are the browser's own. Without JavaScript it shows
 * the Shared plan without a bundle, and every price is in the cards and tables around it.
 */
export function QuoteCalculator({ labels }: { labels: QuoteLabels }) {
  const [plan, setPlan] = useState<Plan>("shared");
  const [bundle, setBundle] = useState<Bundle>("none");
  const invoice = firstInvoice(plan, bundle === "none" ? null : bundle);
  const lines = [
    { label: labels.plans[plan].line, amount: PLAN_PRICES[plan].monthlyInr },
    ...(bundle === "none"
      ? []
      : [{ label: labels.bundles[bundle].line, amount: AI_BUNDLE_PRICES[bundle].monthlyInr }]),
    { label: labels.oneTime, amount: PLAN_PRICES[plan].oneTimeFeeInr },
    { label: labels.gst, amount: invoice.gst },
  ];

  return (
    <div className="mk-desk mk-desk-amber rounded-2xl p-4 sm:p-8">
      <div className="space-y-4" data-print="hide">
        <Choice
          name="quote-plan"
          legend={labels.plan}
          value={plan}
          options={PLANS.map((key) => ({ key, label: labels.plans[key].name }))}
          onChange={setPlan}
        />
        <Choice
          name="quote-bundle"
          legend={labels.bundle}
          value={bundle}
          options={BUNDLES.map((key) => ({ key, label: labels.bundles[key].name }))}
          onChange={setBundle}
        />
      </div>
      <div className="mk-float mt-5 rounded-lg bg-surface p-5 sm:p-7">
        <h3 className="mk-title text-2xl text-ink">{labels.title}</h3>
        <dl className="num mt-4">
          {lines.map((line) => (
            <div
              key={line.label}
              className="flex items-baseline justify-between gap-6 border-b border-border py-2.5"
            >
              <dt className="text-ink">{line.label}</dt>
              <dd className="shrink-0 text-ink">{rupees(line.amount)}</dd>
            </div>
          ))}
          <div className="flex items-baseline justify-between gap-6 pt-4 text-xl font-semibold text-ink">
            <dt>{labels.first}</dt>
            <dd className="shrink-0" aria-live="polite">
              {rupees(invoice.total)}
            </dd>
          </div>
          <div className="flex items-baseline justify-between gap-6 pt-1.5 text-ink">
            <dt>{labels.later}</dt>
            <dd className="shrink-0">{rupees(invoice.monthlyTotal)}</dd>
          </div>
        </dl>
        <p className="mt-4 text-sm text-ink-muted">{labels.note}</p>
      </div>
    </div>
  );
}

function Choice<T extends string>({
  name,
  legend,
  value,
  options,
  onChange,
}: {
  name: string;
  legend: string;
  value: T;
  options: readonly { key: T; label: string }[];
  onChange: (key: T) => void;
}) {
  return (
    <fieldset>
      <legend className="text-sm font-semibold text-ink">{legend}</legend>
      <div className="mt-2 flex flex-wrap gap-2">
        {options.map((option) => (
          <label
            key={option.key}
            className={cn(
              "flex min-h-11 cursor-pointer items-center gap-2 rounded-md border bg-surface px-4 text-ink",
              "has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-focus",
              value === option.key ? "border-ink font-semibold" : "border-border-control",
            )}
          >
            <input
              type="radio"
              name={name}
              value={option.key}
              checked={value === option.key}
              onChange={() => onChange(option.key)}
              className="size-4 accent-primary"
            />
            {option.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
