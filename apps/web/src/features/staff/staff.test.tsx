import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import {
  attendanceChanged,
  personBody,
  subjectList,
  type Catalogue,
  type Person,
  type Register,
  type SafetyOverview,
  type TrainingDetail,
} from "./data";
import { personSchema } from "./schemas";
import { RegisterScreen } from "./RegisterScreen";
import { SafetyScreen } from "./SafetyScreen";
import { SettingsScreen } from "./SettingsScreen";
import { TrainingScreen } from "./TrainingScreen";

const router = vi.hoisted(() => ({ refresh: vi.fn() }));

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/staff-register",
    useRouter: () => ({
      push: vi.fn(),
      replace: vi.fn(),
      refresh: router.refresh,
      prefetch: vi.fn(),
    }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

// Synthetic fixtures only (invented names).
const id = (suffix: string) => `0192f3a4-0000-7000-8000-${suffix.padStart(12, "0")}`;
const RAMESH = id("51");
const SITA = id("52");
const TRAINING = id("71");

const CATALOGUE: Catalogue = {
  categories: [{ value: "transport", label: "Transport" }],
  appointment_types: [{ value: "regular", label: "Regular" }],
  genders: [{ value: "female", label: "Female" }],
  academic_qualifications: [{ value: "graduate", label: "Graduate" }],
  professional_qualifications: [{ value: "b_ed", label: "B.Ed. or equivalent" }],
  teaching_levels: [{ value: "primary", label: "Primary (I-V)" }],
  verification_kinds: [
    { value: "police", label: "Police verification", revalidate_months: 36, required: true },
  ],
  training_topics: [{ value: "child_protection", label: "Child protection", wellbeing: false }],
  verified: false,
};

function person(overrides: Partial<Person> = {}): Person {
  return {
    id: RAMESH,
    full_name: "Synthetic Driver Ramesh",
    designation: "Bus driver",
    category: "transport",
    appointment_type: null,
    gender: null,
    date_of_birth: null,
    joined_on: "2024-06-01",
    left_on: null,
    working: true,
    works_with_children: true,
    academic_qualification: null,
    professional_qualification: null,
    teaching_levels: [],
    subjects: [],
    phone_last4: "0101",
    phone: null,
    login: null,
    udise_missing: [],
    safety: { state: "missing", next_due: null },
    created_at: "2026-11-01T04:30:00Z",
    updated_at: "2026-11-01T04:30:00Z",
    version: 1,
    ...overrides,
  };
}

function register(overrides: Partial<Register> = {}): Register {
  return {
    items: [
      person(),
      person({
        id: SITA,
        full_name: "Synthetic Teacher Sita",
        designation: "TGT Science",
        category: "teaching",
        udise_missing: ["gender", "date_of_birth"],
        safety: { state: "clear", next_due: "2029-02-01" },
        login: { membership_id: id("m1"), display_name: "Sita", active: true, invited: false },
      }),
    ],
    total: 2,
    counts: { working: 2, left: 0, teaching: 1, without_login: 1, udise_incomplete: 1 },
    catalogue: CATALOGUE,
    logins: [],
    can_manage: true,
    can_read_safety: true,
    today: "2026-11-15",
    ...overrides,
  };
}

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function school(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
  stub.routes["GET /bff/api/v1/staff-register"] = () => Response.json(register());
}

describe("staff register helpers (FR-STF-004, FR-STF-005)", () => {
  const base = {
    full_name: "Synthetic Ayah Lakshmi",
    designation: "Ayah",
    category: "support",
    appointment_type: "",
    gender: "",
    date_of_birth: "",
    joined_on: "",
    left_on: "",
    academic_qualification: "",
    professional_qualification: "",
    teaching_levels: [],
    subjects: "",
    phone: "",
    membership_id: "",
  };

  it("an empty phone keeps the stored number on a correction and is no phone on adding", () => {
    const input = personSchema.parse(base);
    expect(personBody(input, false).phone).toBeNull();
    expect(personBody(input, true)).not.toHaveProperty("phone");
    const removed = personSchema.parse({ ...base, remove_phone: "on" });
    expect(personBody(removed, true).phone).toBeNull();
    const typed = personSchema.parse({ ...base, phone: "90000 00102" });
    expect(personBody(typed, true).phone).toBe("90000 00102");
    expect(personSchema.safeParse({ ...base, phone: "12345" }).success).toBe(false);
  });

  it("splits subjects and compares attendance ticks", () => {
    expect(subjectList(" Mathematics, Physics,Mathematics ,, ")).toEqual([
      "Mathematics",
      "Physics",
    ]);
    expect(subjectList(null)).toEqual([]);
    expect(attendanceChanged([RAMESH], new Set([RAMESH]))).toBe(false);
    expect(attendanceChanged([RAMESH], new Set([RAMESH, SITA]))).toBe(true);
  });
});

describe("staff register: find a person", () => {
  it("FR-UI-085: finds people as you type by name or work, and says when nobody matches", async () => {
    school(["staff.read"]);
    renderWithIntl(<RegisterScreen />);
    const box = await screen.findByRole("searchbox", { name: "Find a person" });
    await userEvent.type(box, "science si");
    expect(screen.getByRole("link", { name: "Synthetic Teacher Sita" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Synthetic Driver Ramesh" })).toBeNull();
    await userEvent.type(box, "xyz");
    expect(screen.getByText(/Nobody matches/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show everyone" }));
    expect(screen.getByRole("link", { name: "Synthetic Driver Ramesh" })).toBeInTheDocument();
    // Nothing was asked again: the whole register was already here.
    expect(stub.callsTo("GET /bff/api/v1/staff-register")).toHaveLength(1);
  });

  it("FR-QA5-169: says when the register lists fewer people than it holds", async () => {
    school(["staff.read"]);
    stub.routes["GET /bff/api/v1/staff-register"] = () => Response.json(register({ total: 1200 }));
    renderWithIntl(<RegisterScreen />);
    expect(await screen.findByText(/This list shows 2 of the 1,200 people/)).toBeVisible();
  });

  it("FR-UI-086: says under the list that the code lists are not checked yet", async () => {
    school(["staff.read"]);
    renderWithIntl(<RegisterScreen />);
    expect(await screen.findByText("Code lists not yet checked")).toBeVisible();
  });
});

describe("staff register screens (FR-STF-039)", () => {
  it("without staff.read it explains and loads nothing", async () => {
    school([]);
    renderWithIntl(<RegisterScreen />);
    expect(await screen.findByText("You cannot see the staff register")).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/staff-register")).toHaveLength(0);
  });

  it("says when a person's sign-in has stopped (FR-DDA-252)", async () => {
    school(["staff.read"]);
    const body = register();
    body.items[1]!.login = {
      membership_id: id("m1"),
      display_name: "Sita",
      active: false,
      invited: false,
    };
    stub.routes["GET /bff/api/v1/staff-register"] = () => Response.json(body);
    renderWithIntl(<RegisterScreen />);
    // Once in the table and once in the phone list.
    expect((await screen.findAllByText("Sign-in stopped")).length).toBeGreaterThan(0);
    expect(screen.queryByText("Linked")).not.toBeInTheDocument();
  });

  it("lists people with and without a login, UDISE+ gaps and the safety state", async () => {
    school(["staff.read", "staff.manage", "staff.safety.read"]);
    renderWithIntl(<RegisterScreen />);
    expect(await screen.findByRole("link", { name: "Synthetic Driver Ramesh" })).toHaveAttribute(
      "href",
      `/staff-register/${RAMESH}`,
    );
    expect(screen.getByText("No sign-in")).toBeInTheDocument();
    expect(screen.getByText("2 fields missing")).toBeInTheDocument();
    expect(screen.getByText("Not on file")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add a person" })).toBeInTheDocument();
  });

  it("says the register is switched off and offers the switch to the settings holder", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["staff.read", "tenant.settings.manage"]));
    stub.routes["GET /bff/api/v1/staff-register"] = () =>
      Response.json(
        { status: 404, code: "module_hidden", title: "Not found" },
        { status: 404, headers: { "content-type": "application/problem+json" } },
      );
    stub.routes["GET /bff/api/v1/tenant"] = () =>
      Response.json({ id: id("t1"), version: 4, settings: { staff_register_enabled: false } });
    stub.routes["PATCH /bff/api/v1/tenant"] = () =>
      Response.json({ id: id("t1"), version: 5, settings: { staff_register_enabled: true } });
    renderWithIntl(<RegisterScreen />);
    expect(await screen.findByText("The staff register is switched off")).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("switch", { name: /Keep the staff register in SchoolOS/ }),
    );
    await waitFor(() => expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(1));
    const [patched] = stub.callsTo("PATCH /bff/api/v1/tenant");
    expect(patched?.headers.get("if-match")).toBe('W/"4"');
    expect(JSON.parse(String(patched?.body))).toEqual({ staff_register_enabled: true });
  });

  it("the settings page offers the switch to the owner (no staff.read) and refreshes the shell (FR-STF-001, D103)", async () => {
    router.refresh.mockClear();
    school(["tenant.settings.manage"]);
    stub.routes["GET /bff/api/v1/tenant"] = () =>
      Response.json({ id: id("t1"), version: 4, settings: { staff_register_enabled: false } });
    stub.routes["PATCH /bff/api/v1/tenant"] = () =>
      Response.json({ id: id("t1"), version: 5, settings: { staff_register_enabled: true } });
    renderWithIntl(<SettingsScreen />);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Staff register settings" }),
    ).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("switch", { name: /Keep the staff register in SchoolOS/ }),
    );
    await waitFor(() => expect(router.refresh).toHaveBeenCalledTimes(1));
    const [patched] = stub.callsTo("PATCH /bff/api/v1/tenant");
    expect(JSON.parse(String(patched?.body))).toEqual({ staff_register_enabled: true });
    expect(stub.callsTo("GET /bff/api/v1/staff-register")).toHaveLength(0);
  });

  it("the settings page explains itself to someone without the settings permission", async () => {
    school(["staff.read"]);
    renderWithIntl(<SettingsScreen />);
    expect(await screen.findByText("You cannot see the staff register")).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/tenant")).toHaveLength(0);
  });

  it("the safety overview counts people working with children without a clear check", async () => {
    const overview: SafetyOverview = {
      items: [
        {
          staff: {
            id: RAMESH,
            full_name: "Synthetic Driver Ramesh",
            designation: "Bus driver",
            category: "transport",
            working: true,
          },
          works_with_children: true,
          state: "lapsed",
          checks: [{ kind: "police", state: "lapsed", valid_until: "2026-10-01" }],
        },
      ],
      counts: {
        working_with_children: 1,
        without_clear_checks: 1,
        due_soon: 0,
        lapsed: 1,
        pending: 0,
        adverse: 0,
      },
      required_kinds: [CATALOGUE.verification_kinds[0]!],
      due_soon_days: 30,
      can_manage: true,
      today: "2026-11-15",
    };
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["staff.safety.read"]));
    stub.routes["GET /bff/api/v1/staff-register/safety"] = () => Response.json(overview);
    renderWithIntl(<SafetyScreen />);
    expect(
      await screen.findByText("1 person works with children without a clear check"),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Lapsed").length).toBeGreaterThan(0);
  });

  it("ticks attendance and saves the whole list with If-Match", async () => {
    const detail: TrainingDetail = {
      id: TRAINING,
      held_on: "2026-11-10",
      topic: "child_protection",
      topic_label: "Child protection and safeguarding",
      label: null,
      provider: "Synthetic District Child Protection Unit",
      policy_id: null,
      document: null,
      attendees: 1,
      counts_for_wellbeing: false,
      status: "recorded",
      created_at: "2026-11-10T04:30:00Z",
      updated_at: "2026-11-10T04:30:00Z",
      version: 2,
      attendee_list: [
        {
          id: RAMESH,
          full_name: "Synthetic Driver Ramesh",
          designation: "Bus driver",
          category: "transport",
          working: true,
        },
      ],
    };
    school(["staff.read", "staff.manage"]);
    stub.routes[`GET /bff/api/v1/staff-register/trainings/${TRAINING}`] = () =>
      Response.json(detail);
    stub.routes[`PUT /bff/api/v1/staff-register/trainings/${TRAINING}/attendance`] = () =>
      Response.json({ ...detail, version: 3 });
    renderWithIntl(<TrainingScreen trainingId={TRAINING} />);
    const user = userEvent.setup();
    const save = await screen.findByRole("button", { name: "Save attendance" });
    expect(save).toBeDisabled();
    await user.click(await screen.findByRole("checkbox", { name: /Synthetic Teacher Sita/ }));
    await user.click(save);
    await waitFor(() =>
      expect(
        stub.callsTo(`PUT /bff/api/v1/staff-register/trainings/${TRAINING}/attendance`),
      ).toHaveLength(1),
    );
    const [saved] = stub.callsTo(`PUT /bff/api/v1/staff-register/trainings/${TRAINING}/attendance`);
    expect(saved?.headers.get("if-match")).toBe('W/"2"');
    expect(JSON.parse(String(saved?.body))).toEqual({ staff_ids: [RAMESH, SITA] });
  });
});
