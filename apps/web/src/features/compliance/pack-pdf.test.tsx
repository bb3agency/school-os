import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type * as ExportsData from "@/features/exports/data";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { InspectionScreen } from "./InspectionScreen";

/**
 * "Download as one PDF" of an inspection pack (FR-COMP-071..073; D88): POST makes the PDF in
 * the background with an Idempotency-Key, the file is polled, then the short-lived link opens
 * once. Synthetic data only.
 */

const download = vi.hoisted(() => vi.fn());
vi.mock("@/features/exports/data", async (importOriginal) => {
  const actual = await importOriginal<typeof ExportsData>();
  return { ...actual, startDownload: download };
});

const pdf = messages.en.compliance.packs.pdf;
const PACK_ID = "0192f3a4-0000-7000-8000-0000000fc701";
const FILE_ID = "0192f3a4-0000-7000-8000-0000000fc7f1";

const LOGGED = {
  id: PACK_ID,
  pack_key: "fire_inspection",
  pack_label: "Fire department inspection",
  authority: "State fire services department",
  pack_version: 1,
  verified: false,
  academic_year_id: null,
  academic_year_label: null,
  visit_on: null,
  registers: [],
  counts: { ready: 1, attention: 0, missing: 0, not_tracked: 0, left_out: 0 },
  generated_at: "2026-11-12T05:00:00Z",
  generated_by_name: "Office",
};

function file(status: string) {
  return {
    export_id: FILE_ID,
    status,
    error_code: null,
    created_at: "2026-11-15T05:00:00Z",
    finished_at: status === "ready" ? "2026-11-15T05:00:10Z" : null,
    expires_at: null,
  };
}

let stub: BffStub;
beforeEach(() => {
  download.mockReset();
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["compliance.read"]));
  stub.routes["GET /bff/api/v1/compliance/inspection-readiness"] = () =>
    Response.json({ verified: false, source: "secondary sources", version: 1, packs: [] });
  stub.routes["GET /bff/api/v1/compliance/inspection-packs"] = () => Response.json([LOGGED]);
  stub.routes["GET /bff/api/v1/academic-years"] = () =>
    page([{ id: "y1", label: "2026-27", is_current: true }]);
});
afterEach(uninstallBffStub);

describe("inspection pack as one PDF (FR-COMP-071..073)", () => {
  it("asks for the PDF, waits for it and opens the download once", async () => {
    const post = `POST /bff/api/v1/compliance/inspection-packs/${PACK_ID}/pdf`;
    stub.routes[post] = () => Response.json(file("queued"), { status: 202 });
    stub.routes[`GET /bff/api/v1/compliance/inspection-pack-files/${FILE_ID}`] = () =>
      Response.json(file("ready"));
    stub.routes[`GET /bff/api/v1/compliance/inspection-pack-files/${FILE_ID}/download-url`] = () =>
      Response.json({
        url: "https://files.synthetic.test/pack.pdf",
        expires_at: "2026-11-15T05:05:00Z",
        filename: "schoolos-inspection-pack-20261115-0192f3a4.pdf",
        content_type: "application/pdf",
      });
    const user = userEvent.setup();
    renderWithIntl(<InspectionScreen />);
    await user.click(await screen.findByRole("button", { name: new RegExp(pdf.make) }));
    await waitFor(() => expect(stub.callsTo(post)).toHaveLength(1));
    expect(stub.callsTo(post)[0]?.headers.get("Idempotency-Key")).toBeTruthy();
    await user.click(await screen.findByRole("button", { name: new RegExp(pdf.download) }));
    await waitFor(() =>
      expect(download).toHaveBeenCalledWith("https://files.synthetic.test/pack.pdf"),
    );
    expect(download).toHaveBeenCalledTimes(1);
  });

  it("says when the PDF could not be made and offers to make it again", async () => {
    stub.routes[`POST /bff/api/v1/compliance/inspection-packs/${PACK_ID}/pdf`] = () =>
      Response.json(file("queued"), { status: 202 });
    stub.routes[`GET /bff/api/v1/compliance/inspection-pack-files/${FILE_ID}`] = () =>
      Response.json(file("failed"));
    const user = userEvent.setup();
    renderWithIntl(<InspectionScreen />);
    await user.click(await screen.findByRole("button", { name: new RegExp(pdf.make) }));
    expect(await screen.findByText(pdf.failed)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: new RegExp(pdf.again) }));
    expect(await screen.findByRole("button", { name: new RegExp(pdf.make) })).toBeVisible();
  });
});
