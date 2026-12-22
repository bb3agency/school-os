import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import * as z from "@/lib/zod";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import {
  ALL_RECORD_PERMISSIONS,
  ATTRIBUTES,
  CLASS,
  ID,
  SECTION,
  YEAR,
  me,
  student,
  summary,
} from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { CreateStudentForm, createBody, createStudentSchema, guardiansOf } from "./CreateStudent";
import { ageOn, dateInWords } from "./date-words";
import { entryQuestion, wholeMobile, type Family } from "./EntryCheck";
import { FillDetailsDialog, emptyColumns } from "./FillDetails";
import { permissionsFrom } from "./me";
import { GuardianDialog } from "./StudentEdit";
import { StudentsScreen } from "./StudentList";

/** The clerk at the counter in June (FR-FIT-001..009). Synthetic data only. */

const sm = messages.en.students;
const BROTHER = "0192f3a4-0000-7000-8000-00000000d101";
const FATHER = "0192f3a4-0000-7000-8000-00000000d301";
const MOTHER = "0192f3a4-0000-7000-8000-00000000d302";
const FAMILY: Family = {
  reason: "phone",
  children: [
    {
      student_id: BROTHER,
      display_name: "Synthetica Anil",
      admission_no: "SYN-7",
      status: "active",
      class_section: "VII-B",
    },
  ],
  parents: [
    {
      guardian_id: FATHER,
      full_name: "Synthetic Rao",
      relationship: "father",
      relation_detail: null,
      is_primary: true,
    },
    {
      guardian_id: MOTHER,
      full_name: "Synthetic Devi",
      relationship: "mother",
      relation_detail: null,
      is_primary: false,
    },
  ],
};
const EXTRA = ["village", "community", "caste", "identification_mark_1", "previous_tc_date"].map(
  (key, position) => ({
    key,
    data_type: key === "community" ? "enum" : key === "previous_tc_date" ? "date" : "text",
    classification: key === "community" || key === "caste" ? "C3" : "C2",
    is_identity: false,
    label_en: key.replaceAll("_", " "),
    label_te: key,
    sort_order: 70 + position,
    allowed_sources: ["admission_register", "manual_entry"],
    allowed_values: key === "community" ? ["oc", "bc_b"] : null,
    precedence: [],
    is_global: true,
  }),
);
const CATALOGUE = [...ATTRIBUTES, ...EXTRA];

let stub: BffStub;
const body = (route: string, call = -1) =>
  JSON.parse(stub.callsTo(route).at(call)?.body ?? "{}") as Record<string, unknown>;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/academic-years"] = () => page([YEAR]);
  stub.routes["GET /bff/api/v1/classes"] = () => page([CLASS]);
  stub.routes["GET /bff/api/v1/sections"] = () => page([SECTION]);
  stub.routes["GET /bff/api/v1/attributes"] = () => Response.json(CATALOGUE);
  stub.routes["GET /bff/api/v1/students/next-admission-number"] = () =>
    Response.json({ admission_no: "SYN-0143" });
  stub.routes["POST /bff/api/v1/students/entry-check"] = () =>
    Response.json({ same_child: [], families: [] });
});
afterEach(uninstallBffStub);

describe("FR-FIT-015: a date read back in words", () => {
  it("uses the words a TC prints, and the age", () => {
    // The samples of tests/certificates/test_config_and_templates.py and the odd days.
    expect(dateInWords("2012-03-14")).toBe("Fourteenth March Two Thousand Twelve");
    expect(dateInWords("2015-12-30")).toBe("Thirtieth December Two Thousand Fifteen");
    expect(dateInWords("2021-01-31")).toBe("Thirty-First January Two Thousand Twenty-One");
    expect(dateInWords("1998-08-20")).toBe(
      "Twentieth August One Thousand Nine Hundred Ninety-Eight",
    );
    expect(dateInWords("14/03/2012")).toBeNull();
    expect(ageOn("2012-03-14", "2026-12-03")).toEqual({ years: 14, months: 8 });
    expect(ageOn("2026-11-04", "2026-12-03")).toEqual({ years: 0, months: 0 });
    expect(ageOn("2027-01-01", "2026-12-03")).toBeNull();
  });
});

describe("FR-FIT-005: the parents go with the child", () => {
  const parsed = (extra: Record<string, string>) =>
    createStudentSchema(z).parse({
      source: "admission_register",
      admission_no: "",
      full_name: "Synthetica Sunil",
      dob: "",
      gender: "",
      father_name: "Synthetic Rao",
      mother_name: "Synthetic Devi",
      section_id: "",
      roll_no: "",
      status: "active",
      ...extra,
    });

  it("calls first whoever was chosen, else the first with a number", () => {
    const main = (extra: Record<string, string>) =>
      guardiansOf(parsed(extra), null).find((person) => person.is_primary)?.relationship;
    expect(main({ mother_phone: "9876543210" })).toBe("mother");
    const both = { father_phone: "9876543211", mother_phone: "9876543210" };
    expect(main({ ...both, main_contact: "mother" })).toBe("mother");
    expect(main({ mother_phone: "9876543210", main_contact: "father" })).toBe("mother");
    expect(main({})).toBe("father");
  });

  it("a father who has died stays in the register column and is nobody to call", () => {
    const people = guardiansOf(parsed({ father_name: "Late K. Rao" }), null);
    expect(people.map((person) => person.full_name)).toEqual(["Synthetic Devi"]);
  });

  it("links the same parents as a brother's, and adds only another guardian", () => {
    const people = guardiansOf(
      parsed({ guardian_name: "Synthetic Amma", relation_detail: "Grandmother" }),
      FAMILY,
    );
    expect(people).toEqual([
      { guardian_id: FATHER, relationship: "father", is_primary: true },
      { guardian_id: MOTHER, relationship: "mother", is_primary: false },
      {
        relationship: "guardian",
        relation_detail: "Grandmother",
        full_name: "Synthetic Amma",
        is_primary: false,
      },
    ]);
  });

  it("a number without a name is asked about, never dropped", () => {
    const result = createStudentSchema(z).safeParse({
      source: "admission_register",
      admission_no: "",
      full_name: "Synthetica Sunil",
      dob: "",
      gender: "",
      father_name: "",
      mother_name: "",
      father_phone: "9876543210",
      section_id: "",
      roll_no: "",
      status: "active",
    });
    expect(result.error?.issues.map((issue) => [issue.path[0], issue.message])).toEqual([
      ["father_name", "nameForPhone"],
    ]);
  });
});

describe("FR-FIT-006 / FR-FIT-007: is this child, or a brother, already here?", () => {
  it("asks only when there is enough to ask with", () => {
    expect(wholeMobile("+91 98765 43210")).toBe("9876543210");
    expect(wholeMobile("09876543210")).toBe("9876543210");
    expect(wholeMobile("98765")).toBeNull();
    expect(entryQuestion({ full_name: "Sunil" })).toBeNull();
    expect(entryQuestion({ father_name: "Rao", phones: ["98765"] })).toBeNull();
    expect(entryQuestion({ full_name: "Sunil", dob: "14/03/2012" })).toEqual({
      full_name: "Sunil",
      dob: "2012-03-14",
      phones: [],
    });
    expect(entryQuestion({ phones: ["9876543210", "98765 43210"] })).toEqual({
      phones: ["9876543210"],
    });
  });

  it("the whole form: next number, the brother's parents by one press, then the next child", async () => {
    stub.routes["POST /bff/api/v1/students/entry-check"] = async (request) => {
      const asked = (await request.json()) as { phones: string[]; full_name?: string };
      return Response.json({
        same_child: asked.full_name
          ? [{ ...FAMILY.children[0], status: "left", reason: "father" }]
          : [],
        families: asked.phones.length ? [FAMILY] : [],
      });
    };
    stub.routes["POST /bff/api/v1/students"] = () => Response.json(student(), { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<CreateStudentForm permissions={permissionsFrom(ALL_RECORD_PERMISSIONS)} />);
    const number = screen.getByLabelText(sm.create.admissionNo);
    await waitFor(() => expect(number).toHaveValue("SYN-0143"));

    await screen.findByRole("option", { name: "Class 9 · A" });
    await user.selectOptions(screen.getByLabelText(sm.create.section), ID.section);
    expect(screen.getByLabelText(sm.create.admissionClass)).toHaveValue("IX");
    await user.type(screen.getByLabelText(sm.create.fullName), "Synthetica Sunil");
    await user.type(screen.getByLabelText(sm.create.fatherPhone), "98765 43210");
    await user.tab();
    const same = await screen.findByRole("button", { name: sm.entry.useFamily });
    expect(screen.getByText(/Synthetica Anil \(VII-B\)/)).toBeInTheDocument();
    await user.click(same);
    expect(screen.getByLabelText(sm.create.fatherName)).toHaveValue("Synthetic Rao");
    expect(screen.queryByLabelText(sm.create.fatherPhone)).toBeNull();
    expect(screen.getByLabelText("village")).toHaveFocus();
    // The same father and a like name: a former student is named with a link.
    expect(await screen.findByText(sm.entry.sameChildTitle)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Synthetica Anil · SYN-7 · VII-B" })).toHaveAttribute(
      "href",
      `/students/${BROTHER}`,
    );

    await user.click(screen.getByRole("button", { name: sm.create.submitNext }));
    await waitFor(() => expect(stub.callsTo("POST /bff/api/v1/students")).toHaveLength(1));
    const sent = body("POST /bff/api/v1/students") as {
      values: { attribute_key: string; value: string }[];
      guardians: unknown[];
    };
    const value = (key: string) => sent.values.find((item) => item.attribute_key === key)?.value;
    expect(value("admission_no")).toBe("SYN-0143");
    expect(value("admission_class")).toBe("IX");
    expect(value("admission_date")).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(sent.guardians).toEqual([
      { guardian_id: FATHER, relationship: "father", is_primary: true },
      { guardian_id: MOTHER, relationship: "mother", is_primary: false },
    ]);

    // Ready for the next one: the class stays, the child and the parents are gone.
    expect(await screen.findByRole("link", { name: sm.create.openSaved })).toBeInTheDocument();
    const name = screen.getByLabelText(sm.create.fullName);
    expect(name).toHaveValue("");
    await waitFor(() => expect(name).toHaveFocus());
    expect(screen.getByLabelText(sm.create.section)).toHaveValue(ID.section);
    expect(screen.getByLabelText(sm.create.fatherName)).toHaveValue("");
    for (const call of stub.calls) expect(call.url.href).not.toMatch(/98765|Sunil/);
  }, 20_000);

  it("FR-DDA-104: looking at the record the check names does not drop the admission form", async () => {
    stub.routes["POST /bff/api/v1/students/entry-check"] = () =>
      Response.json({
        same_child: [{ ...FAMILY.children[0], status: "left", reason: "father" }],
        families: [],
      });
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    const user = userEvent.setup();
    renderWithIntl(<CreateStudentForm permissions={permissionsFrom(ALL_RECORD_PERMISSIONS)} />);
    await user.type(screen.getByLabelText(sm.create.fullName), "Synthetica Sunil");
    await user.type(screen.getByLabelText(sm.create.fatherName), "Synthetic Rao");
    await user.tab();
    const link = await screen.findByRole("link", { name: "Synthetica Anil · SYN-7 · VII-B" });
    const followed = fireEvent.click(link);
    expect(ask).toHaveBeenCalledWith(sm.create.leaveWarning);
    expect(followed).toBe(false); // the click is stopped: the form is still there
    expect(screen.getByLabelText(sm.create.fullName)).toHaveValue("Synthetica Sunil");
    ask.mockRestore();
  });

  it("a refused number is shown on the mother's box", async () => {
    stub.routes["POST /bff/api/v1/students"] = () =>
      problem(422, "validation_error", {
        errors: [
          { field: "guardians.1.phone", code: "invalid_phone", message_key: "errors.invalid" },
        ],
      });
    const user = userEvent.setup();
    renderWithIntl(<CreateStudentForm permissions={permissionsFrom(ALL_RECORD_PERMISSIONS)} />);
    await user.type(screen.getByLabelText(sm.create.fullName), "Synthetica Sunil");
    await user.type(screen.getByLabelText(sm.create.fatherName), "Synthetic Rao");
    await user.type(screen.getByLabelText(sm.create.motherName), "Synthetic Devi");
    const phone = screen.getByLabelText(sm.create.motherPhone);
    await user.type(phone, "1234567890");
    await user.click(screen.getByRole("button", { name: sm.create.submit }));
    await waitFor(() => expect(phone).toHaveAttribute("aria-invalid", "true"));
  });

  it("the Parents tab links a brother's parents instead of writing them again", async () => {
    stub.routes["POST /bff/api/v1/students/entry-check"] = () =>
      Response.json({ same_child: [], families: [FAMILY] });
    stub.routes[`POST /bff/api/v1/students/${ID.student}/guardians`] = () =>
      Response.json({}, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(
      <GuardianDialog
        studentId={ID.student}
        parents={{ father_name: "Synthetic Rao", mother_name: "Synthetic Devi" }}
      />,
    );
    expect(stub.callsTo("POST /bff/api/v1/students/entry-check")).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: sm.guardians.add }));
    await user.click(await screen.findByRole("button", { name: sm.entry.useFamily }));
    const route = `POST /bff/api/v1/students/${ID.student}/guardians`;
    await waitFor(() => expect(stub.callsTo(route)).toHaveLength(2));
    expect(body(route, 0)).toEqual({
      guardian_id: FATHER,
      relationship: "father",
      is_primary: true,
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});

describe("FR-FIT-008: the empty columns in one go", () => {
  const byKey = new Map(CATALOGUE.map((item) => [item.key, item] as const));

  it("offers what is empty, and an identity field only while the register has none", () => {
    const record = student();
    const keys = emptyColumns(record, byKey).flatMap((group) =>
      group.attributes.map((item) => item.key),
    );
    expect(keys).toContain("village");
    expect(keys).not.toContain("full_name");
    const { village, ...rest } = { village: undefined, ...record.canonical };
    expect(village).toBeUndefined();
    const filled = {
      ...record,
      canonical: {
        ...rest,
        village: {
          value: "Synthapuram",
          source: "admission_register",
          verified: false,
          provisional: false,
          masked: false,
          conflicts: [],
        },
      },
    };
    expect(
      emptyColumns(filled, byKey).flatMap((group) => group.attributes.map((item) => item.key)),
    ).not.toContain("village");
  });

  it("saves only what was filled in, with the version, and says when nothing was", async () => {
    const route = `POST /bff/api/v1/students/${ID.student}/details`;
    stub.routes[route] = () =>
      Response.json({ student_id: ID.student, student_version: 5, recorded: 2 }, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(
      <FillDetailsDialog
        student={student({ sensitive_revealable: false })}
        byKey={byKey}
        label={(key) => key}
      />,
    );
    await user.click(screen.getByRole("button", { name: sm.fill.open }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: sm.fill.submit }));
    expect(within(dialog).getByText(messages.en.validation.fillOne)).toBeInTheDocument();
    expect(stub.callsTo(route)).toHaveLength(0);

    await user.type(within(dialog).getByLabelText("village"), "Synthapuram");
    await user.selectOptions(within(dialog).getByLabelText("community"), "BC-B");
    // This person can't see restricted values: the box says that empty keeps what is there.
    expect(within(dialog).getByLabelText("community")).toHaveAccessibleDescription(
      sm.fill.hiddenHint,
    );
    await user.selectOptions(within(dialog).getByLabelText(sm.fill.source), "parent_form");
    await user.click(within(dialog).getByRole("button", { name: sm.fill.submit }));
    await waitFor(() => expect(stub.callsTo(route)).toHaveLength(1));
    expect(stub.callsTo(route)[0]?.headers.get("if-match")).toBe('"4"');
    // The parent's form is no source of these two: recorded as entered by the office.
    expect(body(route)).toEqual({
      values: [
        { attribute_key: "village", source: "manual_entry", value: "Synthapuram" },
        { attribute_key: "community", source: "manual_entry", value: "bc_b" },
      ],
    });
  });
});

describe("FR-FIT-004: which Lakshmi?", () => {
  it("shows the father, the village and the roll number, with the cursor in the search box", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query === "(pointer: fine)",
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
    try {
      stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.read_basic"]));
      stub.routes["POST /bff/api/v1/students/search"] = () =>
        page([
          summary({ father_name: "Synthetic Rao", village: "Synthapuram", roll_no: "12" }),
          summary({ id: ID.student2, father_name: "Synthetic Prasad" }),
        ]);
      renderWithIntl(<StudentsScreen />);
      expect(await screen.findByText("Father: Synthetic Rao · Synthapuram")).toBeInTheDocument();
      expect(screen.getByText("Father: Synthetic Prasad")).toBeInTheDocument();
      expect(screen.getByText("Roll 12")).toBeInTheDocument();
      expect(screen.getByLabelText(sm.list.searchLabel)).toHaveFocus();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("wave Q5: a saved value lands where the person thinks it does", () => {
  const form = (extra: Record<string, string>) =>
    createStudentSchema(z).parse({
      source: "admission_register",
      admission_no: "SYN-0143",
      admission_date: "2026-06-12",
      admission_class: "IX",
      full_name: "Synthetica Sunil",
      dob: "",
      gender: "",
      father_name: "Synthetic Rao",
      mother_name: "",
      section_id: "",
      roll_no: "",
      status: "active",
      ...extra,
    });
  const sources = (source: string) => {
    const allowed: Record<string, string[]> = {
      admission_no: ["admission_register", "tc_incoming", "manual_entry"],
      admission_date: ["admission_register", "tc_incoming", "manual_entry"],
      admission_class: ["admission_register", "tc_incoming", "manual_entry"],
    };
    const made = createBody(form({ source }), {
      attribute: (key) =>
        allowed[key]
          ? ({ key, allowed_sources: allowed[key] } as unknown as (typeof CATALOGUE)[number])
          : undefined,
    });
    return Object.fromEntries(made.values.map((item) => [item.attribute_key, item.source]));
  };

  it("FR-QA5-031: the school's own number is never saved as another school's, nor refused", () => {
    // From a transfer certificate it was the previous school's number: none here.
    expect(sources("tc_incoming")).toEqual({
      admission_no: "manual_entry",
      admission_date: "manual_entry",
      admission_class: "manual_entry",
      full_name: "tc_incoming",
      father_name: "tc_incoming",
    });
    // A parent's form can't be its source: the number filled in by itself refused the save.
    expect(sources("parent_form")).toMatchObject({
      admission_no: "manual_entry",
      admission_date: "manual_entry",
      full_name: "parent_form",
    });
    expect(sources("admission_register").admission_no).toBe("admission_register");
  });

  it("FR-QA5-031: someone who may add students but not edit them can write the father's name", () => {
    const made = createBody(form({}), { withParents: false });
    expect(made.guardians).toBeUndefined();
    expect(made.values.map((item) => item.attribute_key)).toContain("father_name");
  });

  it("FR-QA5-032: linking a brother's parents keeps who is called first", async () => {
    stub.routes["POST /bff/api/v1/students/entry-check"] = () =>
      Response.json({ same_child: [], families: [FAMILY] });
    const route = `POST /bff/api/v1/students/${ID.student}/guardians`;
    stub.routes[route] = () => Response.json({}, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(
      <GuardianDialog
        studentId={ID.student}
        hasMainContact
        parents={{ father_name: "Synthetic Rao", mother_name: "Synthetic Devi" }}
      />,
    );
    await user.click(screen.getByRole("button", { name: sm.guardians.add }));
    await user.click(await screen.findByRole("button", { name: sm.entry.useFamily }));
    await waitFor(() => expect(stub.callsTo(route)).toHaveLength(2));
    expect([body(route, 0).is_primary, body(route, 1).is_primary]).toEqual([false, false]);
  });

  it("FR-DDA-188: after a lost answer, linking the family again links the second parent too", async () => {
    stub.routes["POST /bff/api/v1/students/entry-check"] = () =>
      Response.json({ same_child: [], families: [FAMILY] });
    const route = `POST /bff/api/v1/students/${ID.student}/guardians`;
    // The father is saved; the line drops on the mother. Then the father is "already linked".
    const answers = [
      () => Response.json({}, { status: 201 }),
      () => problem(502, "bad_gateway"),
      () => problem(409, "duplicate"),
      () => Response.json({}, { status: 201 }),
    ];
    stub.routes[route] = () => (answers.shift() ?? (() => problem(500, "internal_error")))();
    const user = userEvent.setup();
    renderWithIntl(
      <GuardianDialog
        studentId={ID.student}
        hasMainContact={false}
        parents={{ father_name: "Synthetic Rao", mother_name: "Synthetic Devi" }}
      />,
    );
    await user.click(screen.getByRole("button", { name: sm.guardians.add }));
    await user.click(await screen.findByRole("button", { name: sm.entry.useFamily }));
    await waitFor(() => expect(stub.callsTo(route)).toHaveLength(2));
    await user.click(await screen.findByRole("button", { name: sm.entry.useFamily }));
    await waitFor(() => expect(stub.callsTo(route)).toHaveLength(4));
    expect(body(route, 3).guardian_id).toBe(body(route, 1).guardian_id);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("FR-IMP-042: a register value withdrawn with its import can be typed again", () => {
    const byKey = new Map(CATALOGUE.map((item) => [item.key, item] as const));
    const record = student();
    const offered = (verification_status: "rejected" | "unverified") => {
      const dob = (record.values.full_name ?? [])
        .slice(0, 1)
        .map((value) => ({ ...value, attribute_key: "dob", verification_status }));
      return emptyColumns({ ...record, values: { ...record.values, dob } }, byKey).flatMap(
        (group) => group.attributes.map((item) => item.key),
      );
    };
    expect(offered("rejected")).toContain("dob");
    expect(offered("unverified")).not.toContain("dob");
  });
});
