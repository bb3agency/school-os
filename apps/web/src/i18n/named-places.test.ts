import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";

/**
 * A sentence that tells a person what to press or where to go names a button or a menu entry
 * that is on the screen under those words.
 */
describe("instructions name places that exist", () => {
  it("FR-DDA-375: the WhatsApp absence answers line names the button that asks Meta", () => {
    const line = en.messaging.settings.repliesWaiting;
    expect(line).toContain(en.messaging.templates.sync);
    expect(line).toContain(en.messaging.templates.title);
    expect(line).not.toContain("Sync now");
  });

  it("FR-DDA-376: the fee financing lines name the Financing partners page", () => {
    for (const line of [en.fees.errors.financing_off.body, en.fees.financing.noPartners]) {
      expect(line).toContain(en.fees.nav.financingSettings);
      expect(line).not.toContain("Settings > Fees");
    }
  });
});

describe("operator lines say who is really told", () => {
  it("FR-DDA-380: plan limit and answer quota notices reach shared-tier schools only", () => {
    for (const line of [
      en.platform.usage.ai.quotaNote,
      en.platform.usage.limitAlerts.description,
    ]) {
      expect(line).toContain("shared platform");
      expect(line).toContain("own server");
    }
  });
});

describe("no sentence sends a person to a menu that does not exist", () => {
  const strings = (node: unknown, key = ""): [string, string][] =>
    typeof node === "string"
      ? [[key, node]]
      : Object.entries(node as Record<string, unknown>).flatMap(([k, v]) =>
          strings(v, key ? `${key}.${k}` : k),
        );

  it('FR-DDA-476: nothing says "Settings > …": the menu group is School admin', () => {
    // "Account & Settings" is Razorpay's own menu.
    const lost = strings(en).filter(([, text]) =>
      /(?<!Account & )Settings ?(>|→|,)|in Settings,? (School|then)/.test(text),
    );
    expect(lost).toEqual([]);
    expect(en.fees.errors.upi_not_set.body).toContain(
      `${en.school.nav.sections.admin} > ${en.fees.nav.upiSettings}`,
    );
    expect(en.payments.errors.payments_not_connected.body).toContain(en.school.nav.sections.admin);
  });
});
