import routePermissions from "@/components/shell/route-permissions.json";
import type { components } from "@schoolos/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SchoolShell } from "@/components/shell/SchoolShell";
import { registerStepUpHandler } from "@/lib/bff/step-up";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { fakeAadhaar } from "@/test/records-fixtures";
import { intlErrors, messages, renderWithIntl, testQueryClient } from "@/test/render";
import { me, SECTION, structureRoutes } from "@/test/school-fixtures";
import { AddPeopleScreen } from "./AddPeopleScreen";
import { AddPersonScreen, personSchema } from "./AddPersonScreen";
import { batchesOf, classKey, problemOf, roleFor, rowsFromText } from "./people-list";
import { staffIdFrom } from "./staff-param";
import { scopesBody } from "./parts";
import { profileBody, profileSchema } from "./UserDetailScreen";
import { UserDetailScreen } from "./UserDetailScreen";
import { UsersScreen } from "./UsersScreen";

type Schemas = components["schemas"];
const detailCopy = messages.en.school.users.detail;
const addCopy = messages.en.school.users.add;
const listCopy = messages.en.school.users.list;
const signInCopy = messages.en.school.users.signIn;
const slipCopy = messages.en.signInSlip;

const push = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/settings/users",
    useRouter: () => ({ push, replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

// Synthetic data only.
const MANAGE = "user.manage";
const ASSIGN = "role.assign";
const READ_BASIC = "student.read_basic";
const ME_USER = "0192f3a4-0000-7000-8000-0000000000a1";
const USER = "0192f3a4-0000-7000-8000-0000000000d1";
const CREATED = "0192f3a4-0000-7000-8000-0000000000d9";
const CLASS_9 = "0192f3a4-0000-7000-8000-0000000000c9";
const OLD_SECTION = "0192f3a4-0000-7000-8000-00000000e0ff";

function role(
  key: string,
  permissions: string[],
  overrides: Partial<Schemas["RoleOut"]> = {},
): Schemas["RoleOut"] {
  return {
    id: `0192f3a4-0000-7000-8000-${key.length.toString(16).padStart(12, "0")}`,
    key,
    name_en: key,
    name_te: key,
    is_system: true,
    permissions,
    grantable: true,
    scoped: false,
    needs_mfa: false,
    ...overrides,
  };
}

const ROLES: Schemas["RoleOut"][] = [
  role("owner", [MANAGE, ASSIGN, READ_BASIC, "audit.read"], {
    name_en: "Owner",
    name_te: "యజమాని",
    needs_mfa: true,
  }),
  role("office_admin", [MANAGE, ASSIGN, READ_BASIC], {
    name_en: "Office admin",
    name_te: "ఆఫీసు అడ్మిన్",
    needs_mfa: true,
  }),
  role("office_staff", [READ_BASIC], { name_en: "Office staff", name_te: "ఆఫీసు సిబ్బంది" }),
  role("class_teacher", [READ_BASIC], {
    name_en: "Class teacher",
    name_te: "తరగతి ఉపాధ్యాయులు",
    scoped: true,
  }),
  role("librarian", [READ_BASIC, "document.read"], {
    name_en: "Librarian",
    name_te: "గ్రంథపాలకులు",
    is_system: false,
  }),
];

function user(overrides: Partial<Schemas["UserOut"]> = {}): Schemas["UserOut"] {
  return {
    id: USER,
    membership_id: "0192f3a4-0000-7000-8000-0000000000e1",
    display_name: "Lakshmi Sample",
    email: "lakshmi@school.example",
    preferred_language: "te",
    status: "active",
    expires_at: null,
    roles: ["class_teacher"],
    scopes: [{ type: "section", ref: SECTION }],
    last_login_at: "2026-09-20T04:30:00Z",
    created_at: "2026-06-01T04:30:00Z",
    version: 3,
    profile_shared: false,
    contact_hidden: false,
    invitation_withdrawn: false,
    ...overrides,
  };
}

const ADD = "POST /bff/api/v1/users";
const BATCH = "POST /bff/api/v1/users/batch";
const SUGGEST = "POST /bff/api/v1/users/sign-in-name-suggestion";
const STAFF = "0192f3a4-0000-7000-8000-00000000f101";
const PASSWORD = "k7mq-x2wd-9hrt-pb4c";

function credential(overrides: Partial<Schemas["CredentialOut"]> = {}): Schemas["CredentialOut"] {
  return {
    sign_in_name: "lakshmi.sample",
    one_time_password: PASSWORD,
    expires_at: "2026-10-05T04:30:00Z",
    sign_in_url: "https://app.school.example/sign-in",
    ...overrides,
  };
}

function signInStatus(
  overrides: Partial<Schemas["SignInStatusOut"]> = {},
): Schemas["SignInStatusOut"] {
  return {
    password: "own",
    one_time_until: null,
    two_step: false,
    can_change: true,
    reason: null,
    email_link: false,
    email_shown: true,
    ...overrides,
  };
}

function refused(reason: string): Schemas["SignInStatusOut"] {
  return signInStatus({ password: null, two_step: null, can_change: false, reason });
}

function staffRow(overrides: Record<string, unknown> = {}) {
  return {
    id: STAFF,
    full_name: "Kavitha Sample",
    designation: "TGT",
    category: "teaching",
    working: true,
    login: null,
    ...overrides,
  };
}

let stub: BffStub;
let unregisterStepUp: (() => void) | null = null;

function setMe(permissions: string[], roles: string[] = ["office_admin"]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions, { roles }));
}

/** GET /roles as the API answers it for the caller: `grantable` false for the given keys. */
function serveRoles(notGrantable: string[]) {
  stub.routes["GET /bff/api/v1/roles"] = () =>
    page(ROLES.map((item) => ({ ...item, grantable: !notGrantable.includes(item.key) })));
}

function body(key: string, index = 0): Record<string, unknown> {
  return JSON.parse(stub.callsTo(key)[index]?.body ?? "{}") as Record<string, unknown>;
}

function serveUser(value: Schemas["UserOut"]) {
  stub.routes[`GET /bff/api/v1/users/${value.id}`] = () =>
    Response.json(value, { headers: { etag: `W/"${value.version}"` } });
}

beforeEach(() => {
  push.mockReset();
  stub = installBffStub("staff");
  Object.assign(stub.routes, structureRoutes());
  stub.routes["GET /bff/api/v1/roles"] = () => page(ROLES);
  stub.routes["GET /bff/api/v1/me/schools"] = () =>
    Response.json({
      data: [
        {
          tenant_id: me([]).tenant_id,
          code: "sample",
          name: "Sample Model School",
          status: "active",
        },
      ],
    });
  for (const id of [USER, ME_USER]) {
    stub.routes[`GET /bff/api/v1/users/${id}/sign-in`] = () => Response.json(signInStatus());
  }
  stub.routes[SUGGEST] = () =>
    Response.json({
      sign_in_name: "lakshmi.sample",
      suffix: ".sample",
      same_name: false,
      email_enabled: true,
    });
});

afterEach(() => {
  unregisterStepUp?.();
  unregisterStepUp = null;
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

describe("users list (US-102, FR-IAM-010..014)", () => {
  it("lists staff with role names from /roles, links by ID only, and offers 'Add a person' to user.manage", async () => {
    setMe([MANAGE, READ_BASIC]);
    stub.routes["GET /bff/api/v1/users"] = () =>
      page([
        user(),
        user({
          id: CREATED,
          display_name: "Ravi Sample",
          email: null,
          roles: ["librarian", "office_staff"],
          scopes: [],
          status: "invited",
          last_login_at: null,
        }),
      ]);
    renderWithIntl(<UsersScreen />);
    const link = await screen.findByRole("link", { name: "Lakshmi Sample" });
    expect(link).toHaveAttribute("href", `/settings/users/${USER}`);
    const ravi = screen.getAllByRole("row").find((row) => within(row).queryByText("Ravi Sample"));
    // Roles are tags, one list item each, with names from /roles or the messages.
    expect(ravi && (await within(ravi).findByText("Librarian"))).toBeTruthy();
    expect(
      ravi &&
        within(ravi)
          .getAllByRole("listitem")
          .map((item) => item.textContent),
    ).toEqual(["Librarian", "Office staff"]);
    // FR-LIVE-005: office staff reach the whole school without any class chosen.
    expect(ravi && within(ravi).getByText("Whole school")).toBeInTheDocument();
    expect(ravi && within(ravi).getByText("Invited")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add a person" })).toHaveAttribute(
      "href",
      "/settings/users/new",
    );
    expect(await screen.findByText("Made for this school")).toBeInTheDocument();
    // No personal data in any URL the screen asked for.
    for (const call of stub.calls) {
      expect(call.url.search).not.toMatch(/Lakshmi|school\.example/);
    }
  });

  it("says None chosen only for a role that works in chosen classes (FR-LIVE-005)", async () => {
    setMe([MANAGE, READ_BASIC]);
    stub.routes["GET /bff/api/v1/users"] = () =>
      page([
        user({ scopes: [] }),
        user({ id: CREATED, display_name: "Uma Sample", roles: ["principal"], scopes: [] }),
      ]);
    renderWithIntl(<UsersScreen />);
    const row = async (name: string) =>
      (await screen.findByRole("link", { name })).closest("tr") as HTMLElement;
    expect(within(await row("Lakshmi Sample")).getByText("None chosen")).toBeInTheDocument();
    expect(within(await row("Uma Sample")).getByText("Whole school")).toBeInTheDocument();
  });

  it("names every permission area: never a row of Other (FR-LIVE-005)", () => {
    const areas = new Set(
      [...JSON.stringify(routePermissions).matchAll(/"([a-z_]+)\.[a-z_.]+"/g)]
        .map((match) => match[1] ?? "")
        .filter((area) => area !== "platform"),
    );
    const named = messages.en.school.users.detail.permissions.area;
    expect(areas.size).toBeGreaterThan(20);
    expect([...areas].filter((area) => !(area in named))).toEqual([]);
  });

  it("marks your own row and people whose profile is shared with another school", async () => {
    setMe([MANAGE, READ_BASIC]);
    stub.routes["GET /bff/api/v1/users"] = () =>
      page([
        user({ id: ME_USER, display_name: "Test Clerk" }),
        user({ id: CREATED, display_name: "Ravi Sample", profile_shared: true }),
        user(),
      ]);
    renderWithIntl(<UsersScreen />);
    const rowOf = async (name: string) =>
      (await screen.findByRole("link", { name })).closest("tr") as HTMLElement;
    const mine = await rowOf("Test Clerk");
    expect(within(mine).getByText(messages.en.school.users.youBadge)).toBeInTheDocument();
    const shared = await rowOf("Ravi Sample");
    expect(within(shared).getByText(messages.en.school.users.sharedBadge)).toBeInTheDocument();
    const plain = await rowOf("Lakshmi Sample");
    expect(within(plain).queryByText(messages.en.school.users.youBadge)).toBeNull();
    expect(within(plain).queryByText(messages.en.school.users.sharedBadge)).toBeNull();
  });

  it("without user.manage it says so and asks the API nothing", async () => {
    setMe([READ_BASIC]);
    renderWithIntl(<UsersScreen />);
    expect(await screen.findByText("You can't manage users")).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(stub.callsTo("GET /bff/api/v1/users")).toHaveLength(0);
    expect(screen.queryByRole("link", { name: "Invite user" })).not.toBeInTheDocument();
  });

  it("renders in Telugu without missing messages", async () => {
    setMe([MANAGE, READ_BASIC]);
    stub.routes["GET /bff/api/v1/users"] = () => page([user()]);
    renderWithIntl(<UsersScreen />, "te");
    expect(await screen.findAllByText("తరగతి ఉపాధ్యాయులు")).toHaveLength(2);
    expect(screen.getByRole("link", { name: messages.te.school.users.invite })).toBeInTheDocument();
  });

  it("the Users and roles menu entry needs user.manage (FR-IAM-011, UX only)", () => {
    const { unmount } = renderWithIntl(
      <SchoolShell permissions={[READ_BASIC]}>
        <p>page</p>
      </SchoolShell>,
    );
    expect(screen.queryByRole("link", { name: "Users and roles" })).not.toBeInTheDocument();
    unmount();
    renderWithIntl(
      <SchoolShell permissions={[MANAGE]}>
        <p>page</p>
      </SchoolShell>,
    );
    expect(screen.getByRole("link", { name: "Users and roles" })).toHaveAttribute(
      "href",
      "/settings/users",
    );
  });
});

describe("add a person (US-102, FR-ACC-060..063)", () => {
  async function open(staffId: string | null = null) {
    const view = renderWithIntl(<AddPersonScreen staffId={staffId} />);
    await screen.findByRole("button", { name: addCopy.submit });
    return view;
  }
  const press = () => userEvent.click(screen.getByRole("button", { name: addCopy.submit }));

  it("a name and a role are enough: the slip has the sign-in name and the one-time password once", async () => {
    setMe([MANAGE, READ_BASIC]);
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
    stub.routes[ADD] = () =>
      Response.json(
        {
          ...user({ id: CREATED, status: "invited", roles: ["office_staff"], email: null }),
          credential: credential(),
        },
        { status: 201 },
      );
    await open();
    await userEvent.type(screen.getByLabelText(addCopy.name), "Lakshmi Sample");
    expect(await screen.findByText("lakshmi.sample")).toBeInTheDocument();
    // No classes for a role that works across the school, no choice of delivery without an email.
    expect(screen.queryByText(messages.en.school.users.scopeForm.hint)).toBeNull();
    expect(screen.queryByText(addCopy.delivery)).toBeNull();
    await userEvent.click(screen.getByLabelText("Office staff"));
    await press();
    expect(await screen.findByText("Lakshmi Sample has been added")).toBeInTheDocument();
    const slip = screen.getByRole("article", { name: "Slip for Lakshmi Sample" });
    expect(await within(slip).findByText("Sample Model School")).toBeInTheDocument();
    expect(within(slip).getByText("lakshmi.sample")).toBeInTheDocument();
    expect(within(slip).getByText(PASSWORD)).toBeInTheDocument();
    expect(within(slip).getByText("app.school.example/sign-in")).toBeInTheDocument();
    expect(within(slip).getByText(slipCopy.neverAsk)).toBeInTheDocument();
    expect(within(slip).queryByText(slipCopy.stepPhone)).toBeNull();
    const call = stub.callsTo(ADD)[0];
    expect(call?.headers.get("idempotency-key")).toMatch(/^[0-9a-f-]{36}$/);
    // SchoolOS chooses the name: what was shown is not sent back.
    expect(body(ADD)).toEqual({
      display_name: "Lakshmi Sample",
      email: null,
      delivery: "one_time_password",
      preferred_language: "en",
      roles: ["office_staff"],
      scopes: [],
    });
    await userEvent.click(screen.getByRole("button", { name: "Print the slip" }));
    expect(print).toHaveBeenCalledTimes(1);
    // Names never travel in an address.
    for (const made of stub.calls) expect(made.url.href).not.toMatch(/Lakshmi/);
    await userEvent.click(screen.getByRole("button", { name: addCopy.another }));
    expect(await screen.findByLabelText(addCopy.name)).toHaveValue("");
    expect(screen.queryByText(PASSWORD)).toBeNull();
    print.mockRestore();
  });

  it("checks the form before sending anything", async () => {
    setMe([MANAGE, READ_BASIC]);
    await open();
    await press();
    const summary = await screen.findByRole("alert", { name: "There is a problem" });
    expect(within(summary).getByText(/: Fill in this field.$/)).toBeInTheDocument();
    expect(within(summary).getByText("Choose at least one role.")).toBeInTheDocument();
    expect(stub.callsTo(ADD)).toHaveLength(0);
  });

  it("asks a class teacher's classes, and sends another sign-in name only when it was changed", async () => {
    setMe([MANAGE, READ_BASIC]);
    let attempts = 0;
    stub.routes[ADD] = () => {
      attempts += 1;
      return attempts === 1
        ? problem(409, "sign_in_name_taken")
        : Response.json(
            { ...user({ id: CREATED, status: "invited" }), credential: credential() },
            { status: 201 },
          );
    };
    await open();
    await userEvent.type(screen.getByLabelText(addCopy.name), "Lakshmi Sample");
    await userEvent.click(await screen.findByRole("button", { name: addCopy.changeName }));
    const own = screen.getByLabelText(addCopy.ownName);
    expect(own).toHaveFocus();
    expect(own).toHaveValue("lakshmi");
    await userEvent.clear(own);
    await userEvent.type(own, "lakshmi k");
    await userEvent.click(screen.getByLabelText("Class teacher"));
    await press();
    expect((await screen.findAllByText(messages.en.validation.invalidSignInName)).length).toBe(2);
    expect(
      screen.getAllByText("Choose at least one class or section, or choose another option.").length,
    ).toBe(2);
    await userEvent.clear(own);
    await userEvent.type(own, "Lakshmi.K");
    await userEvent.click(screen.getByLabelText("Class 9 · A"));
    await press();
    expect(
      await screen.findByText(messages.en.school.users.errors.sign_in_name_taken.title),
    ).toBeInTheDocument();
    await press();
    await screen.findByText("Lakshmi Sample has been added");
    expect(body(ADD, 1)).toMatchObject({
      sign_in_name: "lakshmi.k.sample",
      scopes: [{ type: "section", ref: SECTION }],
    });
  });

  it("with an email the office may send a link instead of a slip", async () => {
    setMe([MANAGE, READ_BASIC]);
    stub.routes[ADD] = () =>
      Response.json(
        {
          ...user({ id: CREATED, status: "invited" }),
          credential: credential({ one_time_password: null }),
        },
        { status: 201 },
      );
    await open();
    await userEvent.type(screen.getByLabelText(addCopy.name), "Lakshmi Sample");
    await userEvent.type(screen.getByLabelText(addCopy.email), "lakshmi@school.example");
    await userEvent.click(screen.getByLabelText(addCopy.deliveryOption.email_link));
    await userEvent.click(screen.getByLabelText("Office staff"));
    await press();
    expect(
      await screen.findByText(/We are sending a link to lakshmi@school\.example/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Print the slip" })).toBeNull();
    expect(body(ADD)).toMatchObject({ delivery: "email_link", email: "lakshmi@school.example" });
  });

  it("somebody who works at another school keeps their sign-in and is only named", async () => {
    setMe([MANAGE, READ_BASIC]);
    let attempts = 0;
    stub.routes[ADD] = () => {
      attempts += 1;
      return attempts === 1
        ? problem(404, "sign_in_not_found")
        : Response.json(
            { ...user({ id: CREATED, status: "invited", email: null }), credential: null },
            { status: 201 },
          );
    };
    await open();
    await userEvent.type(screen.getByLabelText(addCopy.name), "Lakshmi Sample");
    await userEvent.click(screen.getByRole("button", { name: addCopy.isExisting }));
    expect(screen.queryByLabelText(addCopy.email)).toBeNull();
    await userEvent.click(screen.getByLabelText("Office staff"));
    await press();
    // Under the field, and with the field's name in the summary (FR-QA5-079).
    expect((await screen.findAllByText(/Fill in this field\.$/)).length).toBe(2);
    await userEvent.type(screen.getByLabelText(addCopy.existing), "Lakshmi.Sunrise");
    await press();
    expect(
      await screen.findByText(messages.en.school.users.errors.sign_in_not_found.title),
    ).toBeInTheDocument();
    await press();
    expect(await screen.findByText(addCopy.doneExisting)).toBeInTheDocument();
    expect(body(ADD, 1)).toEqual({
      display_name: "Lakshmi Sample",
      delivery: "one_time_password",
      existing_sign_in_name: "lakshmi.sunrise",
      preferred_language: "en",
      roles: ["office_staff"],
      scopes: [],
    });
  });

  it("warns when the school already has someone with this name, and still lets them go on", async () => {
    setMe([MANAGE, READ_BASIC]);
    stub.routes[SUGGEST] = () =>
      Response.json({ sign_in_name: "lakshmi2.sample", suffix: ".sample", same_name: true });
    await open();
    await userEvent.type(screen.getByLabelText(addCopy.name), "Lakshmi Sample");
    expect(await screen.findByText(addCopy.sameNameTitle)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: addCopy.submit })).toBeEnabled();
  });

  it("from the staff register the name is there and the two are linked (FR-ACC-065)", async () => {
    setMe([MANAGE, "staff.read", "staff.manage"]);
    stub.routes["GET /bff/api/v1/staff-register"] = () => Response.json({ items: [staffRow()] });
    stub.routes[ADD] = () =>
      Response.json(
        { ...user({ id: CREATED, display_name: "Kavitha Sample" }), credential: credential() },
        { status: 201 },
      );
    await open(STAFF);
    expect(screen.getByLabelText(addCopy.name)).toHaveValue("Kavitha Sample");
    expect(await screen.findByText("lakshmi.sample")).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText("Office staff"));
    await press();
    await screen.findByText("Kavitha Sample has been added");
    expect(body(ADD)).toMatchObject({ display_name: "Kavitha Sample", staff_id: STAFF });
    expect(staffIdFrom(STAFF)).toBe(STAFF);
    expect(staffIdFrom("Kavitha")).toBeNull();
    expect(staffIdFrom([STAFF])).toBeNull();
  });

  it("with Telugu switched off, no language is asked for and English is sent (ADR-0036)", async () => {
    setMe([MANAGE, READ_BASIC]);
    const { container } = await open();
    expect(screen.queryByLabelText(addCopy.language)).toBeNull();
    expect(container.textContent ?? "").not.toMatch(/Telugu|[\u0C00-\u0C7F]/);
  });

  it("greys out the roles the API marks not grantable, and explains 403 role_not_grantable", async () => {
    setMe([MANAGE, READ_BASIC], ["office_staff"]);
    serveRoles(["owner", "office_admin", "librarian"]);
    stub.routes[ADD] = () => problem(403, "role_not_grantable");
    await open();
    expect(screen.getByLabelText("Office admin")).toBeDisabled();
    expect(screen.getByLabelText("Owner")).toBeDisabled();
    expect(screen.getByLabelText("Librarian")).toBeDisabled();
    await userEvent.type(screen.getByLabelText(addCopy.name), "Ravi Sample");
    await userEvent.click(screen.getByLabelText("Office staff"));
    await press();
    expect(await screen.findByText("You can't give or take away this role")).toBeInTheDocument();
  });

  it("428: the global step-up prompt confirms and the same request is sent again", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC]);
    const prompt = vi.fn(async () => true);
    unregisterStepUp = registerStepUpHandler("staff", prompt);
    let attempts = 0;
    stub.routes[ADD] = () => {
      attempts += 1;
      return attempts === 1
        ? problem(428, "step_up_required", { step_up_url: "/bff/auth/step-up?next=%2F" })
        : Response.json(
            { ...user({ id: CREATED, status: "invited" }), credential: credential() },
            { status: 201 },
          );
    };
    await open();
    await userEvent.type(screen.getByLabelText(addCopy.name), "Ravi Sample");
    await userEvent.click(screen.getByLabelText("Office staff"));
    await press();
    expect(await screen.findByText(PASSWORD)).toBeInTheDocument();
    expect(prompt).toHaveBeenCalledTimes(1);
    const calls = stub.callsTo(ADD);
    expect(calls).toHaveLength(2);
    expect(calls[1]?.headers.get("idempotency-key")).toBe(calls[0]?.headers.get("idempotency-key"));
  });
});

describe("add a list of people (FR-ACC-064, FR-ACC-065)", () => {
  const SECTIONS = [
    { id: SECTION, classId: CLASS_9, label: "Class 9 · A", classLabel: "Class 9", classOrder: 9 },
    { id: OLD_SECTION, classId: CLASS_9, label: "Class IX · B", classLabel: "IX", classOrder: 9 },
  ];

  function result(name: string, overrides: Partial<Schemas["BatchRowOut"]> = {}) {
    const slug = name.split(" ")[0]?.toLowerCase() ?? "x";
    return {
      display_name: name,
      user: user({
        id: `0192f3a4-0000-7000-8000-${slug.padEnd(12, "0").slice(0, 12)}`,
        display_name: name,
      }),
      credential: credential({ sign_in_name: `${slug}.sample`, one_time_password: `${slug}-pass` }),
      code: null,
      ...overrides,
    };
  }

  it("reads a pasted sheet: tabs or commas, headings, classes written the school's way", () => {
    for (const same of ["9A", "IX-A", "9 a", "Class 9 · A", "Grade IX Section A", "ixa"]) {
      expect(classKey(same), same).toBe("9a");
    }
    expect(classKey("X A")).toBe("10a");
    expect(classKey("LKG A")).toBe("lkga");
    expect(classKey("Nursery")).toBe("nursery");
    const rows = rowsFromText(
      "Name\tRole\tClass\nLakshmi  K\tClass Teacher\t9A\n\nRamesh B\tTeacher of art\t9A / IX B; 12 Z\n",
      ROLES,
      SECTIONS,
    );
    expect(rows.map((row) => ({ ...row, key: "" }))).toEqual([
      {
        key: "",
        name: "Lakshmi K",
        role: "class_teacher",
        sections: [SECTION],
        staffId: null,
        unknownClass: "",
        refused: null,
      },
      {
        key: "",
        name: "Ramesh B",
        role: "",
        sections: [SECTION, OLD_SECTION],
        staffId: null,
        unknownClass: "12 Z",
        refused: null,
      },
    ]);
    expect(rowsFromText("Uma, clerk", ROLES, SECTIONS)[0]).toMatchObject({ role: "office_staff" });
    expect(
      roleFor(
        "Owner",
        ROLES.map((r) => ({ ...r, grantable: false })),
      ),
    ).toBe("");
    expect(batchesOf([1, 2, 3], 2)).toEqual([[1, 2], [3]]);
    const [a, b] = rowsFromText("Uma, clerk\numa , clerk", ROLES, SECTIONS);
    expect(a && b && problemOf(a, [a, b])).toBe("nameTwice");
  });

  it("adds ten at a time, prints one page of slips and keeps who was refused with the reason", async () => {
    setMe([MANAGE, READ_BASIC]);
    stub.routes[BATCH] = () => {
      const { people } = body(BATCH, stub.callsTo(BATCH).length - 1) as {
        people: { display_name: string }[];
      };
      return Response.json({
        results: people.map(({ display_name: name }) =>
          name === "Person 12"
            ? result(name, { user: null, credential: null, code: "name_in_use" })
            : result(name),
        ),
      });
    };
    renderWithIntl(<AddPeopleScreen />);
    const box = await screen.findByLabelText(listCopy.paste);
    await userEvent.click(box);
    await userEvent.paste(
      Array.from({ length: 12 }, (_, n) => `Person ${n + 1}, Office staff`).join("\n"),
    );
    await userEvent.click(screen.getByRole("button", { name: listCopy.pasteButton }));
    await userEvent.click(screen.getByRole("button", { name: "Add 12 people" }));
    expect(await screen.findByText("11 people have been added")).toBeInTheDocument();
    expect(stub.callsTo(BATCH)).toHaveLength(2);
    expect(screen.getAllByRole("article")).toHaveLength(11);
    expect(screen.getByRole("button", { name: "Print all 11 slips" })).toBeInTheDocument();
    expect(screen.getByDisplayValue("Person 12")).toBeInTheDocument();
    expect(screen.getByText(listCopy.refused.name_in_use)).toBeInTheDocument();
  });

  it("nothing is sent while a line is unfinished", async () => {
    setMe([MANAGE, READ_BASIC]);
    renderWithIntl(<AddPeopleScreen />);
    await userEvent.click(await screen.findByRole("button", { name: listCopy.oneMore }));
    await userEvent.click(screen.getByRole("button", { name: "Add 1 person" }));
    expect(await screen.findByText("1 person needs attention")).toBeInTheDocument();
    expect(screen.getByText(listCopy.problem.nameMissing)).toBeInTheDocument();
    expect(stub.callsTo(BATCH)).toHaveLength(0);
  });

  it("takes the staff register, and after a lost answer keeps the slips and the rest of the list", async () => {
    setMe([MANAGE, "staff.read", "staff.manage"]);
    const people = Array.from({ length: 11 }, (_, n) =>
      staffRow({ id: STAFF.replace(/101$/, `1${n + 10}`), full_name: `Staff ${n + 1}` }),
    );
    stub.routes["GET /bff/api/v1/staff-register"] = () =>
      Response.json({
        items: [...people, staffRow({ full_name: "Has one", login: { active: true } })],
      });
    let calls = 0;
    stub.routes[BATCH] = () => {
      calls += 1;
      const sent = body(BATCH, calls - 1) as { people: { display_name: string }[] };
      return calls === 2
        ? problem(503, "busy")
        : Response.json({ results: sent.people.map((p) => result(p.display_name)) });
    };
    renderWithIntl(<AddPeopleScreen fromRegister />);
    expect(await screen.findByDisplayValue("Staff 11")).toBeInTheDocument();
    expect(screen.queryByDisplayValue("Has one")).toBeNull();
    for (const select of screen.getAllByLabelText(listCopy.role)) {
      await userEvent.selectOptions(select, "office_staff");
    }
    await userEvent.click(screen.getByRole("button", { name: "Add 11 people" }));
    expect(await screen.findByText(listCopy.lostTitle)).toBeInTheDocument();
    expect(screen.getAllByRole("article")).toHaveLength(10);
    expect(screen.getByDisplayValue("Staff 11")).toBeInTheDocument();
    expect((body(BATCH).people as { staff_id: string }[])[0]?.staff_id).toBe(people[0]?.id);
    await userEvent.click(screen.getByRole("button", { name: "Add 1 person" }));
    expect(await screen.findByText("11 people have been added")).toBeInTheDocument();
  }, 20_000);
});

describe("how somebody signs in (FR-ACC-066..070)", () => {
  const RESET = `POST /bff/api/v1/users/${USER}/password-reset`;

  async function act(button: string) {
    await userEvent.click(await screen.findByRole("button", { name: button }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: button }));
    return dialog;
  }

  it("gives a new one-time password and shows the slip on the page, not in the dialog", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user({ sign_in_name: "lakshmi.sample" }));
    stub.routes[RESET] = () => Response.json(credential());
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByText(signInCopy.state.own)).toBeInTheDocument();
    expect(screen.getByText("lakshmi.sample")).toBeInTheDocument();
    await act(signInCopy.password.button);
    const slip = await screen.findByRole("article", { name: "Slip for Lakshmi Sample" });
    expect(within(slip).getByText(PASSWORD)).toBeInTheDocument();
    expect(slip.closest("dialog")).toBeNull();
    expect(body(RESET)).toEqual({ delivery: "one_time_password" });
  });

  it("offers a link by email when there is an address", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user());
    stub.routes[`GET /bff/api/v1/users/${USER}/sign-in`] = () =>
      Response.json(signInStatus({ email_link: true, password: "none" }));
    stub.routes[RESET] = () => Response.json(credential({ one_time_password: null }));
    renderWithIntl(<UserDetailScreen userId={USER} />);
    await userEvent.click(await screen.findByRole("button", { name: signInCopy.password.button }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByLabelText(signInCopy.password.option.email_link));
    await userEvent.click(within(dialog).getByRole("button", { name: signInCopy.password.button }));
    expect(await screen.findByText(signInCopy.password.sentTitle)).toBeInTheDocument();
    expect(body(RESET)).toEqual({ delivery: "email_link" });
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("takes a lost phone off only where there is one, and signs out everywhere", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user());
    stub.routes[`GET /bff/api/v1/users/${USER}/sign-in`] = () =>
      Response.json(signInStatus({ two_step: true }));
    stub.routes[`POST /bff/api/v1/users/${USER}/mfa-reset`] = () => Response.json({ was_on: true });
    stub.routes[`POST /bff/api/v1/users/${USER}/sign-out`] = () =>
      Response.json({ sessions_ended: 2 });
    const { unmount } = renderWithIntl(<UserDetailScreen userId={USER} />);
    await act(signInCopy.phone.button);
    expect(await screen.findByText(/old phone no longer works/)).toBeInTheDocument();
    await act(signInCopy.signOut.button);
    expect(await screen.findByText(/signed out in 2 places/)).toBeInTheDocument();
    unmount();
    stub.routes[`GET /bff/api/v1/users/${USER}/sign-in`] = () => Response.json(signInStatus());
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByText(signInCopy.state.twoStepOff)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: signInCopy.phone.button })).toBeNull();
  });

  it.each(Object.keys(signInCopy.cannot) as (keyof typeof signInCopy.cannot)[])(
    "says why nothing can be changed and who can help: %s",
    async (reason) => {
      setMe([MANAGE, READ_BASIC]);
      serveUser(user());
      stub.routes[`GET /bff/api/v1/users/${USER}/sign-in`] = () => Response.json(refused(reason));
      renderWithIntl(<UserDetailScreen userId={USER} />);
      expect(await screen.findByText(signInCopy.cannot[reason])).toBeInTheDocument();
      for (const button of [signInCopy.password.button, signInCopy.signOut.button]) {
        expect(screen.queryByRole("button", { name: button })).toBeNull();
      }
    },
  );
});

describe("user detail (US-102 AC2, FR-IAM-012..014)", () => {
  it("without role.assign the role and class controls are hidden", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user());
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByRole("heading", { name: "Lakshmi Sample" })).toBeInTheDocument();
    expect(await screen.findByText("Class teacher")).toBeInTheDocument();
    expect(screen.getByText("1 section")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save roles" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save classes and sections" })).toBeNull();
    // user.manage still allows suspending and removing.
    expect(screen.getByRole("button", { name: "Suspend" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove" })).toBeInTheDocument();
    // Permissions summary from GET /roles: what the held roles allow, by area.
    expect(await screen.findByText("1 permission in 1 area.")).toBeInTheDocument();
    const areas = screen.getByRole("list", {
      name: messages.en.school.users.detail.permissions.areasLabel,
    });
    expect(within(areas).getByRole("listitem")).toHaveTextContent("Students 1");
  });

  it("FR-QA5-016: the link's address is named only when it is the one on this page", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user());
    stub.routes[`GET /bff/api/v1/users/${USER}/sign-in`] = () =>
      Response.json(signInStatus({ email_link: true, email_shown: false }));
    stub.routes[`POST /bff/api/v1/users/${USER}/password-reset`] = () =>
      Response.json(credential({ one_time_password: null }));
    renderWithIntl(<UserDetailScreen userId={USER} />);
    await userEvent.click(await screen.findByRole("button", { name: "New password" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).not.toHaveTextContent("lakshmi@school.example");
    expect(dialog).toHaveTextContent("the e-mail they confirmed themselves");
    await userEvent.click(within(dialog).getByLabelText(/^By email/));
    await userEvent.click(within(dialog).getByRole("button", { name: "New password" }));
    expect(await screen.findByText(/^It goes to the e-mail they confirmed/)).toBeInTheDocument();
  });

  it("FR-QA5-016: without e-mail here no link is offered, and the hint says so", async () => {
    setMe([MANAGE, READ_BASIC]);
    stub.routes[SUGGEST] = () =>
      Response.json({
        sign_in_name: "lakshmi.sample",
        suffix: ".sample",
        same_name: false,
        email_enabled: false,
      });
    renderWithIntl(<AddPersonScreen />);
    await userEvent.type(await screen.findByLabelText("Full name"), "Lakshmi Sample");
    await userEvent.type(screen.getByLabelText("Email (optional)"), "lakshmi@school.example");
    expect(await screen.findByText(/SchoolOS can't send e-mail here yet/)).toBeInTheDocument();
    expect(screen.queryByText("How do they get their first password?")).toBeNull();
  });

  it("without user.manage there are no status actions", async () => {
    setMe([ASSIGN, READ_BASIC]);
    serveUser(user());
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByRole("button", { name: "Save roles" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Suspend" })).not.toBeInTheDocument();
  });

  it("replaces roles with PUT and keeps a held role the member cannot change", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["principal"]);
    serveRoles(["owner", "librarian"]);
    serveUser(user({ roles: ["class_teacher", "librarian"] }));
    stub.routes[`PUT /bff/api/v1/users/${USER}/roles`] = () =>
      Response.json(user({ roles: ["office_staff", "librarian"] }));
    renderWithIntl(<UserDetailScreen userId={USER} />);
    const librarian = await screen.findByLabelText("Librarian");
    expect(librarian).toBeDisabled();
    expect(librarian).toBeChecked();
    expect(screen.getByLabelText("Office staff")).toBeEnabled();
    await userEvent.click(screen.getByLabelText("Class teacher"));
    await userEvent.click(screen.getByLabelText("Office staff"));
    await userEvent.click(screen.getByRole("button", { name: "Save roles" }));
    expect(await screen.findByText("Saved. It takes effect within a minute.")).toBeInTheDocument();
    const sent = body(`PUT /bff/api/v1/users/${USER}/roles`).roles as string[];
    expect([...sent].sort()).toEqual(["librarian", "office_staff"]);
  });

  it("FR-QA5-014: saving roles or classes names the version that was shown, so it never undoes a colleague's change", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    const PUT_ROLES = `PUT /bff/api/v1/users/${USER}/roles`;
    const PUT_SCOPES = `PUT /bff/api/v1/users/${USER}/scopes`;
    let held = user({ roles: ["class_teacher", "office_admin"], version: 3 });
    stub.routes[`GET /bff/api/v1/users/${USER}`] = () => Response.json(held);
    stub.routes[PUT_ROLES] = () =>
      Response.json({ status: 412, code: "precondition_failed" }, { status: 412 });
    stub.routes[PUT_SCOPES] = () => {
      held = { ...held, version: held.version + 1 };
      return Response.json(held);
    };
    const queryClient = testQueryClient();
    renderWithIntl(<UserDetailScreen userId={USER} />, "en", queryClient);
    expect(await screen.findByLabelText("Office admin")).toBeChecked();

    // Her own save of the classes moves the version on; the roles shown are still the right ones.
    await userEvent.click(screen.getByRole("button", { name: "Save classes and sections" }));
    await screen.findByText("Saved. It takes effect within a minute.");
    expect(stub.callsTo(PUT_SCOPES)[0]?.headers.get("if-match")).toBe('W/"3"');
    await userEvent.click(screen.getByRole("button", { name: "Save roles" }));
    expect(await screen.findByText("Someone else changed this person first")).toBeInTheDocument();
    expect(stub.callsTo(PUT_ROLES)[0]?.headers.get("if-match")).toBe('W/"4"');

    // Now the owner takes "Office admin" away in another tab, and this page reads the person again.
    held = { ...held, roles: ["class_teacher"], version: 5 };
    await queryClient.refetchQueries({ queryKey: ["staff", "users", "one", USER] });
    await userEvent.click(screen.getByRole("button", { name: "Save roles" }));
    await waitFor(() => expect(stub.callsTo(PUT_ROLES)).toHaveLength(2));
    // The box is still ticked: sent with version 5 it would give the role back.
    expect(screen.getByLabelText("Office admin")).toBeChecked();
    expect(stub.callsTo(PUT_ROLES)[1]?.headers.get("if-match")).toBe('W/"3"');
  });

  it("an empty role choice is refused before sending", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    serveUser(user());
    renderWithIntl(<UserDetailScreen userId={USER} />);
    await userEvent.click(await screen.findByLabelText("Class teacher"));
    await userEvent.click(screen.getByRole("button", { name: "Save roles" }));
    expect(await screen.findByText("Choose at least one role.")).toBeInTheDocument();
    expect(stub.callsTo(`PUT /bff/api/v1/users/${USER}/roles`)).toHaveLength(0);
  });

  it("replaces classes and sections with PUT, keeping choices from another year until unticked", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    serveUser(
      user({
        scopes: [
          { type: "section", ref: SECTION },
          { type: "section", ref: OLD_SECTION },
        ],
      }),
    );
    stub.routes[`PUT /bff/api/v1/users/${USER}/scopes`] = () => Response.json(user());
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByLabelText("A section from another year")).toBeChecked();
    await userEvent.click(screen.getByLabelText("Class 9 · A"));
    await userEvent.click(screen.getByLabelText("Class 9"));
    await userEvent.click(screen.getByRole("button", { name: "Save classes and sections" }));
    await screen.findByText("Saved. It takes effect within a minute.");
    expect(body(`PUT /bff/api/v1/users/${USER}/scopes`)).toEqual({
      scopes: [
        { type: "class", ref: CLASS_9 },
        { type: "section", ref: OLD_SECTION },
      ],
    });
  });

  it("'only some' with nothing ticked says how to fix it", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    serveUser(user());
    renderWithIntl(<UserDetailScreen userId={USER} />);
    await userEvent.click(await screen.findByLabelText("Class 9 · A"));
    await userEvent.click(screen.getByRole("button", { name: "Save classes and sections" }));
    expect(
      await screen.findByText("Choose at least one class or section, or choose another option."),
    ).toBeInTheDocument();
    expect(stub.callsTo(`PUT /bff/api/v1/users/${USER}/scopes`)).toHaveLength(0);
  });

  it("suspends with If-Match and explains 409 last_owner", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user({ roles: ["owner"] }));
    let attempts = 0;
    stub.routes[`PATCH /bff/api/v1/users/${USER}`] = () => {
      attempts += 1;
      return attempts === 1
        ? problem(409, "last_owner")
        : Response.json(user({ status: "suspended", version: 4 }));
    };
    renderWithIntl(<UserDetailScreen userId={USER} />);
    await userEvent.click(await screen.findByRole("button", { name: "Suspend" }));
    const dialog = screen.getByRole("dialog", { name: "Suspend Lakshmi Sample?" });
    // The consequence line says what suspending changes.
    expect(
      within(dialog).getByText(messages.en.school.users.detail.status.suspend.consequence),
    ).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Suspend" }));
    expect(await within(dialog).findByText("At least one owner must remain")).toBeInTheDocument();
    const call = stub.callsTo(`PATCH /bff/api/v1/users/${USER}`)[0];
    expect(call?.headers.get("if-match")).toBe('W/"3"');
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ status: "suspended" });
  });

  it("offers only 'cancel' for an invitation and 'give access back' for a suspended person", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user({ status: "invited" }));
    const { unmount } = renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByText(detailCopy.invitedTitle)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Give access back" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Suspend" })).not.toBeInTheDocument();
    unmount();
    serveUser(user({ status: "suspended" }));
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByRole("button", { name: "Give access back" })).toBeInTheDocument();
  });

  it("a removed person has no actions and no role or class controls", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    serveUser(user({ status: "removed" }));
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByText("This person has been removed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save roles" })).not.toBeInTheDocument();
  });

  it("FR-ACC-074: an invitation that ended unanswered says so, and how to invite them again", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    serveUser(
      user({ status: "removed", invitation_withdrawn: true, contact_hidden: true, email: null }),
    );
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByText(detailCopy.withdrawnTitle)).toBeInTheDocument();
    expect(screen.getByText(detailCopy.withdrawnBody)).toHaveTextContent(
      "They already sign in to SchoolOS at another school",
    );
    expect(screen.getAllByText("Invitation ended")).not.toHaveLength(0);
    expect(screen.queryByText("Removed")).not.toBeInTheDocument();
    expect(screen.queryByText("This person has been removed")).not.toBeInTheDocument();
  });

  it("temporary SchoolOS support access is changed only on the Support access page", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC, "breakglass.approve"], ["owner"]);
    serveUser(user({ roles: ["platform_support"], display_name: "SchoolOS support" }));
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByText("Temporary SchoolOS support access")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Support access" })).toHaveAttribute(
      "href",
      "/break-glass",
    );
    expect(screen.queryByRole("button", { name: "Suspend" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save roles" })).not.toBeInTheDocument();
  });

  it("marks your own account and offers no suspend or remove for it", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user({ id: ME_USER }));
    renderWithIntl(<UserDetailScreen userId={ME_USER} />);
    expect(await screen.findByText("This is you")).toBeInTheDocument();
    expect(screen.getByText(messages.en.school.users.detail.selfNoStatus)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Suspend" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
    // Your own name, email and language can still be corrected.
    expect(screen.getByRole("button", { name: detailCopy.edit.trigger })).toBeInTheDocument();
  });

  it("an invitation to an existing account hides their email and says who accepts (DL-09)", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    // A-18: the API shows the name the school typed and profile_shared false while it is open.
    serveUser(
      user({ status: "invited", email: null, contact_hidden: true, profile_shared: false }),
    );
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByTestId("contact-hidden")).toHaveTextContent(
      /they accept or decline the invitation themselves/,
    );
    expect(screen.queryByRole("button", { name: detailCopy.edit.trigger })).toBeNull();
    expect(screen.queryByText(detailCopy.profileShared)).toBeNull();
  });

  it("a profile shared with another school offers no edit and says why (ADR-0028)", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    serveUser(user({ profile_shared: true }));
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByText(detailCopy.profileShared)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: detailCopy.edit.trigger })).toBeNull();
    // Status and roles are the school's own and can still change.
    expect(screen.getByRole("button", { name: "Suspend" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Save roles" })).toBeInTheDocument();
    expect(stub.calls.filter((call) => call.method === "PATCH")).toHaveLength(0);
  });

  it("notes the roles that need two-step sign-in from the API (RoleOut.needs_mfa)", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    stub.routes["GET /bff/api/v1/roles"] = () =>
      page(ROLES.map((item) => (item.key === "librarian" ? { ...item, needs_mfa: true } : item)));
    serveUser(user());
    renderWithIntl(<UserDetailScreen userId={USER} />);
    const needsMfa = messages.en.school.users.rolesForm.needsMfa;
    const owner = await screen.findByLabelText("Owner");
    expect(owner).toHaveAccessibleDescription(expect.stringContaining(needsMfa));
    expect(screen.getByLabelText("Librarian")).toHaveAccessibleDescription(
      expect.stringContaining(needsMfa),
    );
    // FR-FIT-113: every built-in role says what the job is; only that for the office staff.
    expect(screen.getByLabelText("Office staff")).toHaveAccessibleDescription(
      messages.en.school.users.roleJobs.office_staff,
    );
  });

  it("404: says the person was not found", async () => {
    setMe([MANAGE, READ_BASIC]);
    renderWithIntl(<UserDetailScreen userId={USER} />, "te");
    expect(await screen.findByText("ఈ వ్యక్తి కనబడలేదు")).toBeInTheDocument();
  });

  it("explains 422 roles_required on the role choice", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    serveUser(user());
    stub.routes[`PUT /bff/api/v1/users/${USER}/roles`] = () =>
      problem(422, "roles_required", {
        errors: [{ field: "roles", code: "roles_required", message_key: "errors.roles_required" }],
      });
    renderWithIntl(<UserDetailScreen userId={USER} />);
    await userEvent.click(await screen.findByLabelText("Office staff"));
    await userEvent.click(screen.getByRole("button", { name: "Save roles" }));
    expect(await screen.findByText(messages.en.errors.field.roles_required)).toBeInTheDocument();
  });

  it("notes the roles that reach only the chosen classes (RoleOut.scoped)", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    serveUser(user());
    renderWithIntl(<UserDetailScreen userId={USER} />);
    const teacher = await screen.findByLabelText("Class teacher");
    const scoped = messages.en.school.users.rolesForm.scopedRole;
    expect(teacher).toHaveAccessibleDescription(
      `${messages.en.school.users.roleJobs.class_teacher} ${scoped}`,
    );
    expect(screen.getByLabelText("Office staff")).not.toHaveAccessibleDescription(
      expect.stringContaining(scoped),
    );
  });
});

describe("edit a staff member's details (US-102, FR-IAM-010)", () => {
  const PATCH = `PATCH /bff/api/v1/users/${USER}`;

  async function openEdit() {
    await userEvent.click(await screen.findByRole("button", { name: detailCopy.edit.trigger }));
    return screen.getByRole("dialog", { name: detailCopy.edit.title });
  }

  it("builds a body with only what changed; an emptied email is null", () => {
    const current = user();
    expect(
      profileBody(
        current,
        profileSchema.parse({
          display_name: " Lakshmi K ",
          email: "",
          preferred_language: "te",
        }),
      ),
    ).toEqual({ display_name: "Lakshmi K", email: null });
    expect(
      profileBody(
        current,
        profileSchema.parse({
          display_name: "Lakshmi Sample",
          email: "LAKSHMI@school.example",
          preferred_language: "en",
        }),
      ),
    ).toEqual({ preferred_language: "en" });
    expect(
      profileSchema.safeParse({
        display_name: `Lakshmi ${fakeAadhaar()}`,
        email: "",
        preferred_language: "en",
      }).success,
    ).toBe(false);
  });

  it("XS-04 (FR-STU-012, invariant 4): 'Add a person' refuses a full Aadhaar number too", () => {
    const valid = {
      display_name: "Lakshmi Sample",
      way: "new",
      email: "",
      name_part: "",
      existing_sign_in_name: "",
      delivery: "one_time_password",
      preferred_language: "en",
      roles: ["clerk"],
      scope_mode: "school",
      class_refs: [],
      section_refs: [],
    };
    expect(personSchema.safeParse(valid).success).toBe(true);
    for (const field of ["display_name", "email"] as const) {
      const value = field === "email" ? `${fakeAadhaar()}@school.example` : `L ${fakeAadhaar()}`;
      const result = personSchema.safeParse({ ...valid, [field]: value });
      expect(result.success).toBe(false);
      expect(result.error?.issues.map((issue) => [issue.path[0], issue.message])).toContainEqual([
        field,
        "noAadhaar",
      ]);
    }
  });

  it("edits name, email and language with If-Match; the global step-up retries the same call", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user());
    const prompt = vi.fn(async () => true);
    unregisterStepUp = registerStepUpHandler("staff", prompt);
    let attempts = 0;
    stub.routes[PATCH] = () => {
      attempts += 1;
      return attempts === 1
        ? problem(428, "step_up_required", { step_up_url: "/bff/auth/step-up?next=%2F" })
        : Response.json(user({ display_name: "Lakshmi K", email: null, version: 4 }));
    };
    renderWithIntl(<UserDetailScreen userId={USER} />);
    const dialog = await openEdit();
    const name = within(dialog).getByLabelText(detailCopy.edit.name);
    expect(name).toHaveValue("Lakshmi Sample");
    await userEvent.clear(name);
    await userEvent.type(name, "Lakshmi K");
    await userEvent.clear(within(dialog).getByLabelText(detailCopy.edit.email));
    await userEvent.click(within(dialog).getByRole("button", { name: detailCopy.edit.submit }));
    await waitFor(() => expect(stub.callsTo(PATCH)).toHaveLength(2));
    expect(prompt).toHaveBeenCalledTimes(1);
    const call = stub.callsTo(PATCH)[1];
    expect(call?.headers.get("if-match")).toBe('W/"3"');
    expect(body(PATCH, 1)).toEqual({ display_name: "Lakshmi K", email: null });
  });

  it("refuses a full Aadhaar number in the name before sending", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user());
    renderWithIntl(<UserDetailScreen userId={USER} />);
    const dialog = await openEdit();
    await userEvent.type(within(dialog).getByLabelText(detailCopy.edit.name), ` ${fakeAadhaar()}`);
    await userEvent.click(within(dialog).getByRole("button", { name: detailCopy.edit.submit }));
    expect(await within(dialog).findByText(messages.en.validation.noAadhaar)).toBeInTheDocument();
    expect(stub.callsTo(PATCH)).toHaveLength(0);
  });

  it("explains 409 invalid_state (the person was removed meanwhile)", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user());
    stub.routes[PATCH] = () => problem(409, "invalid_state");
    // Telugu switched on explicitly (ADR-0036): the language is offered only then.
    renderWithIntl(<UserDetailScreen userId={USER} />, { telugu: true });
    const dialog = await openEdit();
    await userEvent.selectOptions(within(dialog).getByLabelText(detailCopy.edit.language), "en");
    await userEvent.click(within(dialog).getByRole("button", { name: detailCopy.edit.submit }));
    expect(
      await within(dialog).findByText(messages.en.school.users.errors.invalid_state.title),
    ).toBeInTheDocument();
  });

  it("with Telugu switched off, no language is shown, asked for or sent (ADR-0036)", async () => {
    setMe([MANAGE, READ_BASIC]);
    // The fixture's preferred language is Telugu: it stays stored, never shown.
    serveUser(user());
    stub.routes[PATCH] = () => Response.json(user({ display_name: "Lakshmi K", version: 4 }));
    const { container } = renderWithIntl(<UserDetailScreen userId={USER} />);
    const dialog = await openEdit();
    expect(within(dialog).queryByLabelText(detailCopy.edit.language)).toBeNull();
    expect(container.textContent ?? "").not.toMatch(/Telugu|[\u0C00-\u0C7F]/);
    expect(dialog.textContent ?? "").not.toMatch(/Telugu|[\u0C00-\u0C7F]/);
    const name = within(dialog).getByLabelText(detailCopy.edit.name);
    await userEvent.clear(name);
    await userEvent.type(name, "Lakshmi K");
    await userEvent.click(within(dialog).getByRole("button", { name: detailCopy.edit.submit }));
    await waitFor(() => expect(stub.callsTo(PATCH)).toHaveLength(1));
    expect(body(PATCH, 0)).toEqual({ display_name: "Lakshmi K" });
  });

  it("is not offered for a removed person or without user.manage", async () => {
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    serveUser(user({ status: "removed" }));
    const { unmount } = renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByText("This person has been removed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: detailCopy.edit.trigger })).toBeNull();
    unmount();
    setMe([ASSIGN, READ_BASIC], ["owner"]);
    serveUser(user());
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByRole("button", { name: "Save roles" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: detailCopy.edit.trigger })).toBeNull();
  });
});

describe("helpers", () => {
  it("scopesBody maps each choice to the API's ScopeIn list", () => {
    expect(scopesBody({ scope_mode: "none", class_refs: [CLASS_9], section_refs: [] })).toEqual([]);
    expect(scopesBody({ scope_mode: "school", class_refs: [], section_refs: [SECTION] })).toEqual([
      { type: "school", ref: null },
    ]);
    expect(
      scopesBody({ scope_mode: "chosen", class_refs: [CLASS_9], section_refs: [SECTION] }),
    ).toEqual([
      { type: "class", ref: CLASS_9 },
      { type: "section", ref: SECTION },
    ]);
  });

  it("greyed-out roles come only from the API's grantable (no grant rules copied into the web app)", async () => {
    // Even for an owner, a role the API says is not grantable stays greyed out; and a role it
    // says is grantable is offered to a clerk whose own permissions the web app never compares.
    setMe([MANAGE, ASSIGN, READ_BASIC], ["owner"]);
    serveRoles(["owner"]);
    const { unmount } = renderWithIntl(<AddPersonScreen />);
    expect(await screen.findByLabelText("Owner")).toBeDisabled();
    expect(screen.getByLabelText("Office admin")).toBeEnabled();
    unmount();
    setMe([MANAGE, READ_BASIC], ["office_staff"]);
    serveRoles([]);
    renderWithIntl(<AddPersonScreen />);
    expect(await screen.findByLabelText("Office admin")).toBeEnabled();
    expect(screen.getByLabelText("Librarian")).toBeEnabled();
  });
});

describe("unlock a colleague's sign-in (FR-IAM-017, ADR-0075)", () => {
  const UNLOCK = `POST /bff/api/v1/users/${USER}/sign-in-unlock`;
  const copy = signInCopy.unlock;
  const dialogName = copy.title.replace("{name}", "Lakshmi Sample");

  async function unlock() {
    renderWithIntl(<UserDetailScreen userId={USER} />);
    await userEvent.click(await screen.findByRole("button", { name: copy.button }));
    const dialog = screen.getByRole("dialog", { name: dialogName });
    await userEvent.click(within(dialog).getByRole("button", { name: copy.button }));
    return dialog;
  }

  it("FR-ACC-077: says when a wait was ended too often today, and what helps instead", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user());
    stub.routes[UNLOCK] = () => problem(429, "sign_in_unlock_limit", { retry_after_s: 17_280 });
    const dialog = await unlock();
    expect(
      await within(dialog).findByText("Their wait was ended too often today"),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/give them a new one-time password/)).toBeInTheDocument();
  });

  it("unlocks after the global step-up and says the wait has ended when there was one", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user());
    const prompt = vi.fn(async () => true);
    unregisterStepUp = registerStepUpHandler("staff", prompt);
    let attempts = 0;
    stub.routes[UNLOCK] = () => {
      attempts += 1;
      return attempts === 1
        ? problem(428, "step_up_required", { step_up_url: "/bff/auth/step-up?next=%2F" })
        : Response.json({ user_id: USER, was_locked: true });
    };
    const dialog = await unlock();
    expect(await within(dialog).findByText(copy.unlockedTitle)).toBeInTheDocument();
    expect(prompt).toHaveBeenCalledTimes(1);
    expect(stub.callsTo(UNLOCK)).toHaveLength(2);
    expect(stub.callsTo(UNLOCK)[1]?.body ?? "").toBe("");
  });

  it("says there was no wait when there was none", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user());
    stub.routes[UNLOCK] = () => Response.json({ user_id: USER, was_locked: false });
    const dialog = await unlock();
    expect(await within(dialog).findByText(copy.notLockedTitle)).toBeInTheDocument();
    expect(within(dialog).queryByText(copy.unlockedTitle)).toBeNull();
  });

  it("FR-IAM-032: for someone with more access it says who can help instead", async () => {
    setMe([MANAGE, READ_BASIC]);
    serveUser(user({ roles: ["owner"] }));
    stub.routes[`GET /bff/api/v1/users/${USER}/sign-in`] = () =>
      Response.json(refused("role_not_grantable"));
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByText(/have more access than you/)).toBeVisible();
    expect(screen.queryByRole("button", { name: copy.button })).toBeNull();
  });

  it("is not offered without user.manage, on your own account or for a removed person", async () => {
    setMe([READ_BASIC]);
    serveUser(user());
    const first = renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByRole("heading", { level: 1, name: "Lakshmi Sample" })).toBeVisible();
    expect(screen.queryByRole("button", { name: copy.button })).toBeNull();
    first.unmount();
    setMe([MANAGE, READ_BASIC]);
    serveUser(user({ id: ME_USER }));
    stub.routes[`GET /bff/api/v1/users/${ME_USER}/sign-in`] = () =>
      Response.json(refused("own_account"));
    const second = renderWithIntl(<UserDetailScreen userId={ME_USER} />);
    expect(await screen.findByText("This is you")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: copy.button })).toBeNull();
    second.unmount();
    serveUser(user({ status: "removed" }));
    renderWithIntl(<UserDetailScreen userId={USER} />);
    expect(await screen.findByText("This person has been removed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: copy.button })).toBeNull();
  });
});
