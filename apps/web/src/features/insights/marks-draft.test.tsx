import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetUnsavedGuardForTesting } from "@/features/sheets/unsaved";
import { clearDeviceDrafts, deviceDraftKeys, draftStorage } from "@/lib/device-drafts";
import { entryDraftKey } from "@/lib/entry-drafts";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { ME_MEMBERSHIP, SECTION, TENANT, me, structureRoutes } from "@/test/school-fixtures";
import { MarksScreen } from "./MarksScreen";

// Unsaved entry recovery in the marks grid (ADR-0078, lead decision D95; FR-MRK-061..066).

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/marks",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en;
const tr = en.entryRecovery;
const EXAM = "0192f3a4-0000-7000-8000-00000000ea01";
const RAVI = "0192f3a4-0000-7000-8000-00000000e501";
const ANJALI = "0192f3a4-0000-7000-8000-00000000e502";
const POST = `POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`;
const KEY = entryDraftKey("marks", { tenant: TENANT, member: ME_MEMBERSHIP }, [SECTION, EXAM]);
const exam = {
  id: EXAM,
  academic_year_id: "0192f3a4-0000-7000-8000-0000000000y1",
  name: "Formative assessment 1",
  held_on: "2026-08-10",
  version: 1,
};

let stub: BffStub;

function student(id: string, name: string, roll: string) {
  return {
    student: { student_id: id, full_name: name, admission_no: `SYN-${roll}`, roll_no: roll },
    marks: [],
    percent: null,
  };
}

beforeEach(() => {
  stub = installBffStub("staff");
  Object.assign(stub.routes, structureRoutes());
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["marks.read", "marks.record"]));
  stub.routes["GET /bff/api/v1/exams"] = () => Response.json([exam]);
  stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
    Response.json({
      section: {
        id: SECTION,
        class_id: "0192f3a4-0000-7000-8000-0000000000c9",
        academic_year_id: exam.academic_year_id,
        label: "IX-A",
      },
      exam,
      subjects: [],
      students: [student(RAVI, "Synthetica Ravi", "1"), student(ANJALI, "Synthetica Anjali", "2")],
    });
  stub.routes[POST] = () => Response.json({ written: 2, unchanged: 0, dates: [] });
});

afterEach(() => {
  uninstallBffStub();
  resetUnsavedGuardForTesting();
  clearDeviceDrafts();
  expect(intlErrors).toEqual([]);
});

async function openGrid() {
  const view = renderWithIntl(<MarksScreen />);
  const picker = await screen.findByLabelText(en.marks.section);
  await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
  await userEvent.selectOptions(picker, SECTION);
  const exams = screen.getByLabelText(en.marks.exam);
  await waitFor(() => expect(within(exams).getAllByRole("option").length).toBeGreaterThan(1));
  await userEvent.selectOptions(exams, EXAM);
  await screen.findByLabelText(en.marks.entry.subject);
  return view;
}

async function typeMarks() {
  await userEvent.type(screen.getByLabelText(en.marks.entry.subject), "Telugu");
  await userEvent.type(screen.getByLabelText("Marks of Synthetica Ravi"), "42.5");
  await userEvent.type(screen.getByLabelText("Marks of Synthetica Anjali"), "ab");
}

describe("marks drafts on the device (FR-MRK-061)", () => {
  it("FR-ATT-087: keeps ids and marks only, offers Restore after a reload and sends nothing on its own", async () => {
    const first = await openGrid();
    await typeMarks();
    await waitFor(() => expect(deviceDraftKeys()).toEqual([KEY]));
    const raw = draftStorage()?.getItem(KEY) ?? "";
    expect(raw).not.toMatch(/Synthetica|SYN-|Ravi|Anjali/);
    expect(JSON.parse(raw).data).toEqual({
      subject: "Telugu",
      max: "100",
      values: { [RAVI]: "42.5", [ANJALI]: "ab" },
    });
    first.unmount();
    resetUnsavedGuardForTesting();

    await openGrid();
    const offer = await screen.findByText(/You have unsaved entries from/);
    expect(offer).toBeVisible();
    expect(screen.getByText(/2 entries were kept on this computer/)).toBeVisible();
    // Nothing put back and nothing sent before the person answers.
    expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveValue("");
    expect(stub.callsTo(POST)).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: tr.restore }));
    expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveValue("42.5");
    expect(screen.getByLabelText("Marks of Synthetica Anjali")).toHaveValue("ab");
    expect(screen.getByLabelText(en.marks.entry.subject)).toHaveValue("Telugu");
    expect(stub.callsTo(POST)).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
    await waitFor(() => expect(stub.callsTo(POST)).toHaveLength(1));
    // A successful save forgets the draft.
    await waitFor(() => expect(deviceDraftKeys()).toEqual([]));
  });

  it("FR-MRK-067: never puts kept marks under another subject when theirs is gone", async () => {
    const columns = (names: string[]) =>
      names.map((subject, n) => ({
        subject,
        subject_id: `0192f3a4-0000-7000-8000-00000000b50${n}`,
        code: subject.slice(0, 3).toUpperCase(),
        max_marks: null,
      }));
    const gridRoute = `GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`;
    const base = stub.routes[gridRoute];
    let names = ["Hindi", "Telugu"];
    stub.routes[gridRoute] = async (...args) => {
      const grid = await (await base!(...args)).json();
      return Response.json({ ...grid, columns: columns(names) });
    };
    const first = await openGrid();
    await userEvent.selectOptions(screen.getByLabelText(en.marks.entry.subject), "Telugu");
    await userEvent.type(screen.getByLabelText("Marks of Synthetica Ravi"), "42.5");
    await waitFor(() => expect(deviceDraftKeys()).toEqual([KEY]));
    first.unmount();
    resetUnsavedGuardForTesting();

    names = ["Hindi"]; // Telugu was retired, or is no longer this teacher's subject.
    await openGrid();
    await userEvent.selectOptions(screen.getByLabelText(en.marks.entry.subject), "Hindi");
    await userEvent.click(await screen.findByRole("button", { name: tr.restore }));
    expect(
      screen.getByText(en.marks.entry.draftSubjectGone.replaceAll("{subject}", "Telugu")),
    ).toBeVisible();
    expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveValue("");
    expect(screen.getByLabelText(en.marks.entry.subject)).toHaveValue("Hindi");
    await waitFor(() => expect(deviceDraftKeys()).toEqual([]));
    await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
    expect(stub.callsTo(POST)).toHaveLength(0);
  });

  it("FR-DDA-127: typed marks do not move to another subject without a yes", async () => {
    const gridRoute = `GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`;
    const base = stub.routes[gridRoute];
    stub.routes[gridRoute] = async (...args) => {
      const grid = await (await base!(...args)).json();
      return Response.json({
        ...grid,
        columns: ["Hindi", "Telugu"].map((subject, n) => ({
          subject,
          subject_id: `0192f3a4-0000-7000-8000-00000000b50${n}`,
          code: subject.slice(0, 3).toUpperCase(),
          max_marks: null,
        })),
      });
    };
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    await openGrid();
    const subject = screen.getByLabelText(en.marks.entry.subject);
    await userEvent.selectOptions(subject, "Hindi");
    await userEvent.type(screen.getByLabelText("Marks of Synthetica Ravi"), "42");
    await userEvent.selectOptions(subject, "Telugu");
    expect(confirm).toHaveBeenCalledWith(
      en.marks.entry.moveTyped.replaceAll("{from}", "Hindi").replaceAll("{to}", "Telugu"),
    );
    expect(subject).toHaveValue("Hindi");
    expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveValue("42");
    confirm.mockReturnValue(true);
    await userEvent.selectOptions(subject, "Telugu");
    expect(subject).toHaveValue("Telugu");
    expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveValue("42");
    confirm.mockRestore();
  });

  it("FR-MRK-067: marks kept before a subject was chosen ask for the subject again", async () => {
    const gridRoute = `GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`;
    const base = stub.routes[gridRoute];
    stub.routes[gridRoute] = async (...args) => {
      const grid = await (await base!(...args)).json();
      return Response.json({
        ...grid,
        columns: [
          {
            subject: "Hindi",
            subject_id: "0192f3a4-0000-7000-8000-00000000b500",
            code: "HIN",
            max_marks: null,
          },
          // With one subject only it is chosen by itself (FR-UI-092).
          {
            subject: "Telugu",
            subject_id: "0192f3a4-0000-7000-8000-00000000b501",
            code: "TEL",
            max_marks: null,
          },
        ],
      });
    };
    const first = await openGrid();
    await userEvent.type(screen.getByLabelText("Marks of Synthetica Ravi"), "42.5");
    await waitFor(() => expect(deviceDraftKeys()).toEqual([KEY]));
    first.unmount();
    resetUnsavedGuardForTesting();
    await openGrid();
    await userEvent.selectOptions(screen.getByLabelText(en.marks.entry.subject), "Hindi");
    await userEvent.click(await screen.findByRole("button", { name: tr.restore }));
    expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveValue("42.5");
    expect(screen.getByLabelText(en.marks.entry.subject)).toHaveValue("");
  });

  it("Discard throws the kept draft away", async () => {
    const first = await openGrid();
    await typeMarks();
    await waitFor(() => expect(deviceDraftKeys()).toEqual([KEY]));
    first.unmount();
    resetUnsavedGuardForTesting();
    await openGrid();
    await userEvent.click(await screen.findByRole("button", { name: tr.discard }));
    expect(screen.queryByText(/You have unsaved entries from/)).toBeNull();
    expect(deviceDraftKeys()).toEqual([]);
  });

  it("FR-ATT-083: a kept draft keyed by anything but a student id is removed unread", async () => {
    draftStorage()?.setItem(
      KEY,
      JSON.stringify({
        v: 1,
        screen: "marks",
        tenant: TENANT,
        member: ME_MEMBERSHIP,
        scope: `${SECTION}.${EXAM}`,
        saved_at: Date.now(),
        keep_until: Date.now() + 3_600_000,
        data: { subject: "Telugu", max: "100", values: { Ravi: "10" } },
      }),
    );
    await openGrid();
    expect(screen.queryByText(/You have unsaved entries from/)).toBeNull();
    expect(deviceDraftKeys()).toEqual([]);
  });

  it("another member's draft on this PC is removed unread", async () => {
    const theirs = entryDraftKey(
      "marks",
      { tenant: TENANT, member: "0192f3a4-0000-7000-8000-0000000000b2" },
      [SECTION, EXAM],
    );
    draftStorage()?.setItem(
      theirs,
      JSON.stringify({
        v: 1,
        screen: "marks",
        tenant: TENANT,
        member: "0192f3a4-0000-7000-8000-0000000000b2",
        scope: `${SECTION}.${EXAM}`,
        saved_at: Date.now(),
        keep_until: Date.now() + 3_600_000,
        data: { subject: "Telugu", max: "100", values: { [RAVI]: "10" } },
      }),
    );
    await openGrid();
    expect(screen.queryByText(/You have unsaved entries from/)).toBeNull();
    expect(deviceDraftKeys()).toEqual([]);
  });
});

describe("a failed save keeps the entries and offers Retry (FR-MRK-062..FR-MRK-063)", () => {
  it("retries with the same Idempotency-Key; an edit makes a new one", async () => {
    let fail = true;
    stub.routes[POST] = () =>
      fail
        ? problem(503, "service_unavailable")
        : Response.json({ written: 2, unchanged: 0, dates: [] });
    await openGrid();
    await typeMarks();
    await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
    expect(await screen.findByText(tr.failedTitle)).toBeVisible();
    expect(screen.getByText(tr.failedBodyUnreached)).toBeVisible();
    // The typed marks stay on the screen.
    expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveValue("42.5");
    const firstKey = stub.callsTo(POST)[0]?.headers.get("Idempotency-Key");
    expect(firstKey).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: tr.retry }));
    await waitFor(() => expect(stub.callsTo(POST)).toHaveLength(2));
    expect(stub.callsTo(POST)[1]?.headers.get("Idempotency-Key")).toBe(firstKey);
    expect(stub.callsTo(POST)[1]?.body).toBe(stub.callsTo(POST)[0]?.body);
    expect(await screen.findByText(tr.failedTitle)).toBeVisible();

    // An edit is a new save: a new key, and Retry goes (Save sends the new values).
    await userEvent.type(screen.getByLabelText("Marks of Synthetica Ravi"), "{backspace}");
    expect(screen.queryByText(tr.failedTitle)).toBeNull();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
    await waitFor(() => expect(stub.callsTo(POST)).toHaveLength(3));
    expect(stub.callsTo(POST)[2]?.headers.get("Idempotency-Key")).not.toBe(firstKey);
    await waitFor(() => expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveValue(""));
  });

  it("a refusal with a reason is not offered as Retry", async () => {
    stub.routes[POST] = () => problem(422, "marks_over_max");
    await openGrid();
    await typeMarks();
    await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
    await waitFor(() => expect(stub.callsTo(POST)).toHaveLength(1));
    expect(screen.queryByRole("button", { name: tr.retry })).toBeNull();
    expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveValue("42.5");
  });
});

describe("offline line (FR-MRK-062)", () => {
  it("shows while the browser is offline and goes when it is back", async () => {
    await openGrid();
    expect(screen.queryByText(tr.offlineTitle)).toBeNull();
    const onLine = vi.spyOn(window.navigator, "onLine", "get").mockReturnValue(false);
    act(() => {
      window.dispatchEvent(new Event("offline"));
    });
    expect(await screen.findByText(tr.offlineTitle)).toBeVisible();
    onLine.mockReturnValue(true);
    act(() => {
      window.dispatchEvent(new Event("online"));
    });
    await waitFor(() => expect(screen.queryByText(tr.offlineTitle)).toBeNull());
    onLine.mockRestore();
  });
});

describe("leaving with unsaved marks (FR-MRK-062)", () => {
  it("asks the browser before the tab closes", async () => {
    await openGrid();
    await typeMarks();
    const event = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
  });
});

describe("typing while a save is on its way", () => {
  it("FR-DDA-265: a mark corrected while Save is still sending stays in its box", async () => {
    let answer: (response: Response) => void = () => undefined;
    stub.routes[POST] = () =>
      new Promise<Response>((resolve) => {
        answer = resolve;
      }) as unknown as Response;
    await openGrid();
    await userEvent.type(screen.getByLabelText(en.marks.entry.subject), "Telugu");
    const ravi = screen.getByLabelText("Marks of Synthetica Ravi");
    const anjali = screen.getByLabelText("Marks of Synthetica Anjali");
    await userEvent.type(ravi, "42");
    await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
    await waitFor(() => expect(stub.callsTo(POST)).toHaveLength(1));
    // A slow line: the teacher corrects one mark and goes on to the next child.
    await userEvent.clear(ravi);
    await userEvent.type(ravi, "24");
    await userEvent.type(anjali, "37");
    await act(async () => answer(Response.json({ written: 1, unchanged: 0, dates: [] })));
    await screen.findByText("Saved 1 mark.");
    expect(ravi).toHaveValue("24");
    expect(anjali).toHaveValue("37");
  });
});
