import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl } from "@/test/render";
import { EXPORT_ID, exportRow, SECTION } from "@/test/school-fixtures";
import { setDownloadOpenerForTesting, setExportPollDelayForTesting } from "./data";
import { PdfJobButton } from "./PdfJobButton";

const STUDENT = "0192f3a4-0000-7000-8000-0000000000aa";
const SLIPS = "POST /bff/api/v1/exports/readiness-slips";
const FORMS = "POST /bff/api/v1/exports/apaar-consent-forms";
const ONE = `GET /bff/api/v1/exports/${EXPORT_ID}`;
const LINK = `GET /bff/api/v1/exports/${EXPORT_ID}/download-url`;

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  setExportPollDelayForTesting(() => 5);
});

afterEach(() => {
  setExportPollDelayForTesting(null);
  setDownloadOpenerForTesting(null);
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function slipsRow(status: "queued" | "ready" | "failed") {
  return exportRow({
    kind: "readiness_slips",
    profile_key: "bseap-ssc-2027",
    formats: ["pdf"],
    scope: { section_ids: [SECTION] },
    status,
    files:
      status === "ready" ? [{ format: "pdf", content_type: "application/pdf", size_bytes: 9 }] : [],
  });
}

describe("PDF of slips and forms (FR-DQ-047, FR-APC-007)", () => {
  it("asks the server for the slips PDF, waits for it and downloads it", async () => {
    const opened = vi.fn();
    setDownloadOpenerForTesting(opened);
    stub.routes[SLIPS] = () => Response.json(slipsRow("queued"), { status: 202 });
    let polls = 0;
    stub.routes[ONE] = () => Response.json(slipsRow(++polls > 1 ? "ready" : "queued"));
    stub.routes[LINK] = () =>
      Response.json({
        url: "https://files.invalid/presigned",
        expires_at: "2026-10-14T10:05:00Z",
        format: "pdf",
        content_type: "application/pdf",
        filename: "schoolos-verification-slips.pdf",
      });
    renderWithIntl(
      <PdfJobButton
        label="Make PDF of this section's slips"
        request={{
          kind: "readiness_slips",
          body: {
            profile_key: "bseap-ssc-2027",
            section_id: SECTION,
            include_ready: true,
            include_sensitive: false,
          },
        }}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Make PDF of this section's slips" }));
    const [call] = stub.callsTo(SLIPS);
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      profile_key: "bseap-ssc-2027",
      section_id: SECTION,
      include_ready: true,
      include_sensitive: false,
    });
    expect(call?.headers.get("Idempotency-Key")).toBeTruthy();
    const download = await screen.findByRole("button", { name: "Download PDF" });
    await userEvent.click(download);
    await waitFor(() => expect(opened).toHaveBeenCalledWith("https://files.invalid/presigned"));
    expect(stub.callsTo(LINK)[0]?.url.searchParams.get("format")).toBe("pdf");
  });

  it("a retry after a lost answer reuses the Idempotency-Key, so one PDF is made (WD-07, FR-DQ-047)", async () => {
    let answers = 0;
    stub.routes[FORMS] = () =>
      (answers += 1) === 1
        ? problem(502, "bad_gateway")
        : Response.json(slipsRow("queued"), { status: 202 });
    stub.routes[ONE] = () => Response.json(slipsRow("queued"));
    renderWithIntl(
      <PdfJobButton
        label="Make PDF of the form"
        request={{ kind: "apaar_consent_forms", body: { student_id: STUDENT } }}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Make PDF of the form" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Make PDF of the form" }));
    await waitFor(() => expect(stub.callsTo(FORMS)).toHaveLength(2));
    const [first, second] = stub.callsTo(FORMS);
    expect(first?.headers.get("Idempotency-Key")).toBeTruthy();
    expect(second?.headers.get("Idempotency-Key")).toBe(first?.headers.get("Idempotency-Key"));
  });

  it("shows why the consent forms could not be requested and offers another try after a failure", async () => {
    stub.routes[FORMS] = () => problem(409, "no_forms");
    renderWithIntl(
      <PdfJobButton
        label="Make PDF of the form"
        request={{ kind: "apaar_consent_forms", body: { student_id: STUDENT } }}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Make PDF of the form" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(JSON.parse(stub.callsTo(FORMS)[0]?.body ?? "{}")).toEqual({ student_id: STUDENT });

    stub.routes[FORMS] = () => Response.json(slipsRow("queued"), { status: 202 });
    stub.routes[ONE] = () => Response.json(slipsRow("failed"));
    await userEvent.click(screen.getByRole("button", { name: "Make PDF of the form" }));
    expect(await screen.findByText("The PDF could not be made.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Make it again" }));
    expect(screen.getByRole("button", { name: "Make PDF of the form" })).toBeInTheDocument();
  });

  it("another section chosen: never offers the first section's PDF (FR-UX-OFF-006)", async () => {
    stub.routes[SLIPS] = () => Response.json(slipsRow("ready"), { status: 202 });
    stub.routes[ONE] = () => Response.json(slipsRow("ready"));
    function Picker() {
      const [section, setSection] = useState(SECTION);
      return (
        <>
          <button type="button" onClick={() => setSection(STUDENT)}>
            other section
          </button>
          <PdfJobButton
            label="Make PDF"
            request={{
              kind: "readiness_slips",
              body: {
                profile_key: "bseap-ssc-2027",
                section_id: section,
                include_ready: true,
                include_sensitive: false,
              },
            }}
          />
        </>
      );
    }
    renderWithIntl(<Picker />);
    await userEvent.click(screen.getByRole("button", { name: "Make PDF" }));
    expect(await screen.findByRole("button", { name: "Download PDF" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "other section" }));
    expect(screen.queryByRole("button", { name: "Download PDF" })).toBeNull();
    expect(screen.getByRole("button", { name: "Make PDF" })).toBeInTheDocument();
  });
});
