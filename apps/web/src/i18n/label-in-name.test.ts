import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";
import te from "../../messages/te.json";

/**
 * WCAG 2.5.3 Label in Name (NFR-A11Y-001; audit WA-01): a button or link whose `aria-label`
 * replaces its visible text must contain that text, so a speech-input user who says what they
 * see ("click Stop link") hits it. axe-core reports `label-content-name-mismatch` only in a real
 * browser (jsdom has no layout, so the rule is "incomplete" there), so the pairs the product
 * renders are pinned here for both catalogues: [aria-label key, params, visible text key]. Where
 * the visible text is a record's own name (not a message), it is given as `{ text }`.
 */
const PAIRS: readonly [string, Record<string, string>, string | { text: string }][] = [
  [
    "messaging.revokeLink.rowLabel",
    { purpose: "Fee reminder", when: "01/06/2026 10:00" },
    "messaging.revokeLink.open",
  ],
  ["invitations.acceptLabel", { school: "Sample School" }, "invitations.accept"],
  ["invitations.declineLabel", { school: "Sample School" }, "invitations.decline"],
  ["ask.memory.confirmFor", { text: "Exams" }, "ask.memory.confirm"],
  ["ask.memory.dismissFor", { text: "Exams" }, "ask.memory.dismiss"],
  ["imports.library.downloadFor", { name: "Students" }, "imports.library.download"],
  ["platform.invoices.downloadFor", { number: "INV-1" }, "platform.invoices.download"],
  [
    "platform.subscriptions.openSubscription",
    { plan: "Shared standard (shared-std v2)", school: "Sample School (sample)" },
    { text: "Shared standard (shared-std v2)" },
  ],
  ["platform.drills.openDrill", { when: "01/06/2026 10:00" }, { text: "01/06/2026 10:00" }],
  ["platform.fleet.openDeploymentOf", { school: "Sample School" }, "platform.fleet.openDeployment"],
  ["platform.invoices.openInvoice", { number: "SOS/26-27/000123" }, { text: "SOS/26-27/000123" }],
  ["tally.ledgers.linkLedger", { ledger: "Ledger A" }, "tally.ledgers.link"],
  ["common.password.showLabel", {}, "common.password.show"],
  ["common.password.hideLabel", {}, "common.password.hide"],
  ["account.places.endOne", { device: "Chrome on Windows" }, "account.places.end"],
];

const normalize = (text: string) =>
  text
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}]+/gu, " ")
    .trim();

describe("accessible names contain the visible text (WCAG 2.5.3, WA-01)", () => {
  it.each(["en", "te"] as const)("%s", (locale) => {
    const t = createTranslator({ locale, messages: locale === "te" ? te : en });
    const mismatches = PAIRS.flatMap(([labelKey, params, visibleKey]) => {
      // Keys are pinned above; the translator's typed keys do not cover a dynamic list.
      const label = (t as unknown as (key: string, values?: object) => string)(labelKey, params);
      const visible =
        typeof visibleKey === "string"
          ? (t as unknown as (key: string) => string)(visibleKey)
          : visibleKey.text;
      return normalize(label).includes(normalize(visible))
        ? []
        : [`${labelKey}: "${label}" ∌ "${visible}"`];
    });
    expect(mismatches).toEqual([]);
  });
});
