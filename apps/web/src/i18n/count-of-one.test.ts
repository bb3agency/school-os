import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";

/** A count of one is said as one: no "1 students", no "1 parents have". */
const t = createTranslator({ locale: "en", messages: en });
const say = t as unknown as (key: string, values: Record<string, number | string>) => string;

const PEOPLE = { students: 1, blockers: 1, warnings: 1, count: 1, errors: 1, more: 1 };

const KEYS = [
  "school.home.work.checksBody",
  "findings.run.completedBody",
  "school.home.today.notMarkedMore",
  "messaging.send.confirm",
  "messaging.send.preparing",
  "messaging.send.resend",
  "messaging.automatic.waiting",
  "imports.commit.skipErrors",
  ...Object.keys(en.ptm.invite.reasons).map((key) => `ptm.invite.reasons.${key}`),
  ...Object.keys(en.ptm.cancellationMessage.reasons).map(
    (key) => `ptm.cancellationMessage.reasons.${key}`,
  ),
];

const PLURAL_AFTER_ONE =
  /\b1 (more )?(blocking |other )?(students|problems|warnings|classes|parents|messages|guardians|rows|others)\b/;

describe("a count of one (FR-DDA-378)", () => {
  it.each(KEYS)("FR-DDA-378: %s reads as one", (key) => {
    expect(say(key, { ...PEOPLE, named: "6-A" })).not.toMatch(PLURAL_AFTER_ONE);
  });
});
