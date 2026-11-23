import { screen } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { EnquiryScreen } from "./EnquiryScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/admissions/enquiries/x",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const ENQUIRY = "01920000-0000-7000-8000-0000000000e1";
const STUDENT = "01920000-0000-7000-8000-0000000000e2";
const RECEIPT = "01920000-0000-7000-8000-0000000000e3";

const DETAIL = {
  id: ENQUIRY,
  academic_year_id: "01920000-0000-7000-8000-0000000000a1",
  year_label: "26-27",
  class_id: "01920000-0000-7000-8000-0000000000c1",
  class_label: "Class 9",
  child_first_name: "Synthetica",
  guardian_name: "Synthetic Parent",
  phone_last4: "0042",
  source: "walk_in",
  stage: "admitted",
  lost_reason: null,
  assigned: null,
  next_follow_up_on: null,
  follow_up_state: "none",
  appointment_at: null,
  appointment_kind: null,
  whatsapp_agreed: false,
  sibling_guardian_id: null,
  duplicate_of: null,
  student_id: STUDENT,
  fee_receipt_id: RECEIPT,
  admitted_at: "2026-06-10T05:00:00Z",
  contact_cleared: false,
  created_at: "2026-06-01T05:00:00Z",
  updated_at: "2026-06-10T05:00:00Z",
  version: 3,
  phone: null,
  notes: null,
  whatsapp_agreed_at: null,
  whatsapp_agreed_by_name: null,
  timeline: [],
  duplicates: [],
  siblings: [],
  can_send_confirmation: false,
};

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes[`GET /bff/api/v1/admissions/enquiries/${ENQUIRY}`] = () => Response.json(DETAIL);
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

/** FR-ENQ-042 (listed in D102): the receipt link shows only for roles that can open it. */
describe("admitted enquiry receipt link", () => {
  it.each([["fee.collect"], ["finance.read"]])("shows the receipt link with %s", async (perm) => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["admissions.read", perm]));
    renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
    const link = await screen.findByRole("link", { name: "Open the admission fee receipt" });
    expect(link.getAttribute("href")).toContain(`/fees/receipts/${RECEIPT}`);
  });

  it("hides it for a custom role with admissions but no fee permission", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["admissions.read", "student.read_basic"]));
    renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
    expect(await screen.findByRole("link", { name: "Open the student record" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Open the admission fee receipt" })).toBeNull();
  });
});

/** FR-ENQ-043: the student record link shows only for roles that can read students. */
describe("admitted enquiry student record link", () => {
  it("shows the student link with student.read_basic", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["admissions.read", "student.read_basic"]));
    renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
    const link = await screen.findByRole("link", { name: "Open the student record" });
    expect(link.getAttribute("href")).toContain(`/students/${STUDENT}`);
  });

  it("hides it for a custom role with admissions but no student read", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["admissions.read", "fee.collect"]));
    renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
    expect(
      await screen.findByRole("link", { name: "Open the admission fee receipt" }),
    ).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Open the student record" })).toBeNull();
  });
});
