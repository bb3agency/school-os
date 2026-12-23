import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";

/** A school's first family, first child and first request are read as one, not as "1 students". */
describe("counts of one read as one (FR-DDA-477)", () => {
  const t = createTranslator({ locale: "en", messages: en });

  it("FR-DDA-477: the singular is used for one", () => {
    expect(t("ptm.invite.summary", { recipients: 1, guardians: 1, students: 1 })).toBe(
      "1 message to 1 parent about 1 student.",
    );
    expect(t("ptm.cancellationMessage.summary", { recipients: 1, invited: 1 })).toBe(
      "1 message to the 1 family that was invited.",
    );
    expect(
      t("fees.addons.result.assigned", { assigned: 1, charges: 1, skipped: 0, credits: 1 }),
    ).toBe("1 student put on, 1 charge, 0 skipped, 1 credit waiting for approval.");
    expect(t("fees.addons.result.unassigned", { ended: 1, notAssigned: 1, credits: 0 })).toBe(
      "1 student taken off, 1 was not on it, 0 credits waiting for approval:",
    );
    expect(t("breaches.detail.affectedCounts", { students: 1, guardians: 1, staff: 0 })).toBe(
      "1 student, 1 guardian, 0 staff",
    );
    expect(t("breaches.picker.result", { students: 1, guardians: 2, staff: 0 })).toBe(
      "1 child, 2 parents and guardians, 0 staff",
    );
    expect(t("messaging.closures.recipients", { recipients: 1, guardians: 1 })).toBe(
      "1 message to 1 guardian.",
    );
    expect(t("imports.commit.parents", { parents: "1", numbers: 1 })).toContain(
      "1 mobile number added",
    );
    expect(t("udiseFollowup.slips.description", { count: 1 })).toContain("of 1 student who");
    expect(t("attendanceEligibility.registerCount", { count: 1 })).toBe("1 request this year.");
  });
});
