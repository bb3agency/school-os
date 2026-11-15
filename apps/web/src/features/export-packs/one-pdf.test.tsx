import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { MAX_PDF_SECTIONS, SchemePackScreen } from "./PackScreens";

/**
 * A scheme's attendance lists of several sections as one PDF (FR-COMP-074; D88): the sections
 * chosen, the scheme and period go to POST /exports/scheme-attendance with an Idempotency-Key.
 * Synthetic data only.
 */

const om = messages.en.schemePacks.onePdf;
const STAMP = { created_at: "2026-06-01T04:30:00Z", updated_at: "2026-06-01T04:30:00Z" };
const YEAR = {
  id: "0192f3a4-0000-7000-8000-0000000000a1",
  label: "2026-27",
  starts_on: "2026-06-01",
  ends_on: "2027-04-30",
  is_current: true,
  ...STAMP,
  version: 1,
};
const CLASS_9 = {
  id: "0192f3a4-0000-7000-8000-0000000000c9",
  code: "9",
  display_en: "Class 9",
  display_te: "9వ తరగతి",
  sort_order: 9,
  ...STAMP,
  version: 1,
};

function section(id: string, name: string) {
  return {
    id,
    academic_year_id: YEAR.id,
    class_id: CLASS_9.id,
    name,
    class_teacher_membership_id: null,
    ...STAMP,
    version: 1,
  };
}

const NINE_A = "0192f3a4-0000-7000-8000-0000000009a1";
const NINE_B = "0192f3a4-0000-7000-8000-0000000009b1";
const POST = "POST /bff/api/v1/exports/scheme-attendance";

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["attendance.read"]));
  stub.routes["GET /bff/api/v1/scheme-packs"] = () =>
    Response.json({
      verified: false,
      note: "Unverified scheme rules.",
      schemes: [{ key: "thalliki_vandanam", label: "Thalliki Vandanam", note: "Synthetic." }],
      attendance: { present_statuses: ["present", "late"], excluded_statuses: ["leave"] },
    });
  stub.routes["GET /bff/api/v1/academic-years"] = () => page([YEAR]);
  stub.routes["GET /bff/api/v1/classes"] = () => page([CLASS_9]);
  stub.routes["GET /bff/api/v1/sections"] = () =>
    page([section(NINE_A, "A"), section(NINE_B, "B")]);
  stub.routes[POST] = () =>
    Response.json(
      { id: "0192f3a4-0000-7000-8000-00000000e001", status: "queued" },
      {
        status: 202,
      },
    );
  stub.routes["GET /bff/api/v1/exports/0192f3a4-0000-7000-8000-00000000e001"] = () =>
    Response.json({ id: "0192f3a4-0000-7000-8000-00000000e001", status: "queued" });
});
afterEach(uninstallBffStub);

describe("scheme attendance lists as one PDF (FR-COMP-074)", () => {
  it("sends the chosen sections, the scheme and the period", async () => {
    const user = userEvent.setup();
    renderWithIntl(<SchemePackScreen />);
    expect(await screen.findByRole("group", { name: om.sections })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: om.make })).toBeNull();
    await user.click(await screen.findByRole("checkbox", { name: /· A$/ }));
    await user.click(screen.getByRole("checkbox", { name: /· B$/ }));
    expect(screen.getByText("2 sections chosen")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: om.make }));
    await waitFor(() => expect(stub.callsTo(POST)).toHaveLength(1));
    const [call] = stub.callsTo(POST);
    expect(call?.headers.get("Idempotency-Key")).toBeTruthy();
    const body = JSON.parse(call?.body ?? "{}") as Record<string, unknown>;
    expect(body.scheme_key).toBe("thalliki_vandanam");
    expect(body.section_ids).toEqual([NINE_A, NINE_B]);
    expect(typeof body.from_date).toBe("string");
    expect(typeof body.to_date).toBe("string");
    expect(
      await within(document.body).findByText(messages.en.exports.pdfJob.making),
    ).toBeInTheDocument();
  });

  it("keeps the render budget of the API", () => {
    expect(MAX_PDF_SECTIONS).toBe(12);
  });
});
