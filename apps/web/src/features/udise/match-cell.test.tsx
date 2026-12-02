import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { MatchCell } from "./MatchCell";

/**
 * FO-04 (FR-UDI-012): picking the student for an unmatched UDISE+ row. A refusal of the pick
 * shows the UDISE+ message that says how to fix it, not the generic one. Synthetic data only.
 */

const IMPORT = "0192f3a4-0000-7000-8000-00000000f001";
const STUDENT = "0192f3a4-0000-7000-8000-0000000005a1";
const PUT = `PUT /bff/api/v1/imports/${IMPORT}/rows/4/match`;
const um = messages.en.udise;

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["POST /bff/api/v1/students/search"] = () =>
    Response.json({
      data: [
        {
          id: STUDENT,
          display_name: "Synthetica Kiran",
          admission_no: "SYN-7",
          class_section: "Class 9 · A",
        },
      ],
      next_cursor: null,
    });
  stub.routes[PUT] = () =>
    Response.json(
      {
        status: 409,
        code: "row_has_admission_no",
        title: "Conflict",
        detail: "This row was matched by its admission number.",
      },
      { status: 409, headers: { "content-type": "application/problem+json" } },
    );
});
afterEach(uninstallBffStub);

describe("UDISE+ row pick (FR-UDI-012)", () => {
  it("a refused pick shows the UDISE+ message for its code", async () => {
    const user = userEvent.setup();
    renderWithIntl(
      <MatchCell
        importId={IMPORT}
        version={2}
        editable
        onChanged={() => undefined}
        row={
          {
            row_no: 4,
            status: "error",
            errors: [{ code: "udise_unmatched" }],
            values: { full_name: "Synthetica Kiran" },
            match_basis: null,
          } as unknown as Parameters<typeof MatchCell>[0]["row"]
        }
      />,
    );
    await user.click(screen.getByRole("button", { name: um.match.pick.trigger }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByRole("combobox"), "Synthetica");
    await user.click(await within(dialog).findByRole("option", { name: /Synthetica Kiran/ }));
    await user.click(within(dialog).getByRole("button", { name: um.match.pick.confirm }));
    await waitFor(() => expect(stub.callsTo(PUT)).toHaveLength(1));
    expect(
      await within(dialog).findByText(um.errors.row_has_admission_no.title),
    ).toBeInTheDocument();
  });

  it("Cancel forgets the picked student (FR-UX-ERR-009)", async () => {
    const user = userEvent.setup();
    renderWithIntl(
      <MatchCell
        importId={IMPORT}
        version={2}
        editable
        onChanged={() => undefined}
        row={
          {
            row_no: 4,
            status: "error",
            errors: [{ code: "udise_unmatched" }],
            values: { full_name: "Synthetica Kiran" },
            match_basis: null,
          } as unknown as Parameters<typeof MatchCell>[0]["row"]
        }
      />,
    );
    await user.click(screen.getByRole("button", { name: um.match.pick.trigger }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByRole("combobox"), "Synthetica");
    await user.click(await dialog.findByRole("option", { name: /Synthetica Kiran/ }));
    expect(dialog.getByRole("button", { name: um.match.pick.confirm })).toBeEnabled();
    await user.click(dialog.getByRole("button", { name: messages.en.common.cancel }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await user.click(screen.getByRole("button", { name: um.match.pick.trigger }));
    const again = within(await screen.findByRole("dialog"));
    expect(again.getByRole("combobox")).toHaveValue("");
    expect(again.getByRole("button", { name: um.match.pick.confirm })).toBeDisabled();
    expect(stub.callsTo(PUT)).toHaveLength(0);
  });
});
