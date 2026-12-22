import { describe, expect, it } from "vitest";
import {
  ADMIT_INVALIDATES,
  EMPTY_FILTERS,
  MOVE_STAGES,
  admitBody,
  searchBody,
  seatsFromForm,
  validSeats,
} from "./data";
import { admitSchema, enquirySchema, stageSchema } from "./schemas";

const YEAR = "01920000-0000-7000-8000-000000000001";
const CLASS = "01920000-0000-7000-8000-000000000002";

describe("ADR-0061 admissions desk helpers", () => {
  it("FR-ENQ-011: puts a phone or a first name in the body, never both", () => {
    expect(searchBody({ ...EMPTY_FILTERS, query: "98765 00001" }, null)).toMatchObject({
      phone: "98765 00001",
      open_only: true,
    });
    const byName = searchBody({ ...EMPTY_FILTERS, query: " Anvi ", stage: "visited" }, "50");
    expect(byName).toMatchObject({ query: "Anvi", stages: ["visited"], cursor: "50" });
    expect(byName).not.toHaveProperty("phone");
    expect(searchBody(EMPTY_FILTERS, null, 200).limit).toBe(200);
  });

  it("FR-ENQ-002: the fast entry form needs first name, class, parent and source", () => {
    const ok = enquirySchema.safeParse({
      academic_year_id: YEAR,
      class_id: CLASS,
      child_first_name: "Anvika",
      guardian_name: "Synthetic Parent",
      phone: "9876500001",
      source: "walk_in",
      assigned_membership_id: "",
      next_follow_up_on: "",
      notes: "",
      sibling_guardian_id: "",
    });
    expect(ok.success).toBe(true);
    expect(ok.data).toMatchObject({ notes: null, whatsapp_agreed: false, next_follow_up_on: null });
    const bad = enquirySchema.safeParse({
      academic_year_id: YEAR,
      class_id: CLASS,
      child_first_name: "",
      guardian_name: "x",
      phone: "12345",
      source: "",
    });
    expect(bad.success).toBe(false);
  });

  it("FR-ENQ-002: the register's fast entry form, which has no sibling field, still saves (Q4-6)", () => {
    const ok = enquirySchema.safeParse({
      academic_year_id: YEAR,
      class_id: CLASS,
      child_first_name: "Anvika",
      guardian_name: "Synthetic Parent",
      phone: "",
      source: "walk_in",
      assigned_membership_id: "",
      next_follow_up_on: "",
      notes: "",
    });
    expect(ok.success).toBe(true);
    expect(ok.data).toMatchObject({ sibling_guardian_id: null, phone: null });
  });

  it("FR-ENQ-007/008: a visit needs a time, closing needs a reason, admitted is not offered", () => {
    expect(MOVE_STAGES).not.toContain("admitted");
    const base = { lost_reason: "", appointment_at: "", note: "", next_follow_up_on: "" };
    expect(stageSchema.safeParse({ ...base, stage: "visit_scheduled" }).success).toBe(false);
    expect(stageSchema.safeParse({ ...base, stage: "closed_lost" }).success).toBe(false);
    const visit = stageSchema.safeParse({
      ...base,
      stage: "visit_scheduled",
      appointment_at: "2026-11-20T10:30",
    });
    expect(visit.data?.appointment_at).toBe("2026-11-20T05:00:00.000Z");
  });

  it("FR-ENQ-029: an admission refreshes the student lists and fees, not only the register", () => {
    expect(ADMIT_INVALIDATES).toEqual([
      ["staff", "admissions"],
      ["staff", "students"],
      ["staff", "fees"],
      // Q4-1 (D103): the section the child is placed in shows them on its register at once.
      ["staff", "attendance"],
      ["staff", "attendance-eligibility"],
    ]);
  });

  it("FR-ENQ-029: the fee goes in the body only when taken", () => {
    const input = admitSchema.parse({
      full_name: "Synthetica Child",
      date_of_birth: "",
      gender: "",
      admission_no: "ADM/2026/0042",
      admission_date: "2026-06-10",
      section_id: "",
      roll_no: "",
      relationship: "mother",
      father_name: "",
      mother_name: "",
      guardian_name: "",
      plan_id: YEAR,
      amount: "1000.00",
      mode: "",
    });
    expect(admitBody(input)).not.toHaveProperty("fee");
    // FR-ENQ-041: empty parents' names are sent as null; typed ones as typed.
    expect(admitBody(input)).toMatchObject({
      father_name: null,
      mother_name: null,
      guardian_name: null,
    });
    const named = admitSchema.shape.father_name.parse("  Synthetic Father  ");
    expect(
      admitBody({ ...input, father_name: named, mother_name: "Synthetic Mother" }),
    ).toMatchObject({
      father_name: "Synthetic Father",
      mother_name: "Synthetic Mother",
      guardian_name: null,
    });
    const withFee = admitBody({ ...input, take_fee: true });
    expect(withFee.fee).toEqual({
      plan_id: YEAR,
      amount: "1000.00",
      mode: "cash",
      include_past_instalments: false,
    });
    expect(admitSchema.safeParse({ ...input, admission_no: "ADM 42" }).success).toBe(false);
  });

  it("FR-ENQ-031: seats are whole numbers from 1 to 2000, empty means no limit", () => {
    expect(seatsFromForm({ IX: "40", X: "", LKG: "0" })).toEqual({ IX: 40 });
    expect(validSeats("")).toBe(true);
    expect(validSeats("2001")).toBe(false);
    expect(validSeats("4a")).toBe(false);
  });

  it("FR-ENQ-029: the admission fee is never dropped or sent half filled (FR-UX-OFF-023)", () => {
    const form = {
      full_name: "Synthetica Child",
      date_of_birth: "",
      gender: "",
      admission_no: "ADM/2026/0042",
      admission_date: "2026-06-10",
      section_id: YEAR,
      roll_no: "",
      relationship: "mother",
      father_name: "",
      mother_name: "",
      guardian_name: "",
      take_fee: "on",
      plan_id: YEAR,
      amount: "",
      mode: "cash",
    };
    const bad = (extra: object) =>
      admitSchema.safeParse({ ...form, ...extra }).error?.issues.map((i) => String(i.path[0]));
    // "Take the admission fee now" without an amount admitted the child with no receipt at all.
    expect(bad({})).toEqual(["amount"]);
    expect(bad({ amount: "0" })).toEqual(["amount"]);
    expect(bad({ amount: "500", section_id: "" })).toEqual(["section_id"]);
    expect(bad({ amount: "500", mode: "cheque" })).toEqual([
      "cheque_number",
      "bank_name",
      "cheque_date",
    ]);
    expect(bad({ amount: "500", mode: "bank_transfer", reference: "12" })).toEqual(["reference"]);
    expect(bad({ amount: "500", mode: "upi_qr", utr: "12" })).toEqual(["utr"]);
    expect(
      admitBody(
        admitSchema.parse({
          ...form,
          amount: "1,500",
          mode: "cheque",
          cheque_number: "004521",
          bank_name: "SBI",
          cheque_date: "2026-06-09",
        }),
      ).fee,
    ).toEqual({
      plan_id: YEAR,
      amount: "1500",
      mode: "cheque",
      mode_details: { cheque_number: "004521", bank_name: "SBI", cheque_date: "2026-06-09" },
      include_past_instalments: false,
    });
    expect(
      admitBody(admitSchema.parse({ ...form, amount: "500", mode: "upi_qr", utr: "629112345678" }))
        .fee,
    ).toMatchObject({ mode: "upi_qr", utr: "629112345678" });
    // Nothing is asked for a fee that is not taken.
    expect(admitSchema.safeParse({ ...form, take_fee: undefined, section_id: "" }).success).toBe(
      true,
    );
  });
});
