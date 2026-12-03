import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expectNoAxeViolations } from "./support/a11y-helpers";
import { OFFICE } from "./support/r1-api";
import { signIn } from "./support/sign-in";

/**
 * The office counter in June (wave N1-1; docs/03 §3.126): a child is admitted from the paper form
 * with both parents and their numbers on one page, a brother is linked by the mobile number, the
 * empty columns of an older record are filled in together, and a child is found from what was half
 * heard. The answers are canned here (synthetic), the keyboard, the layout and the bodies sent are
 * the product's. The rules themselves: apps/api/tests/students/test_entry_api.py and test_search.py.
 *
 * LOOK_DIR=<folder> also writes the screens there, for a person to look at.
 */
const STAND_IN = process.env.E2E_STAND_IN === "1";
const LOOK = process.env.LOOK_DIR;
const ID = (n: number) => `0192f3a4-0000-7000-8000-00000000e${String(n).padStart(3, "0")}`;
const CHILD = ID(101);
const SECTION = ID(201);
const YEAR = ID(301);
const CLASSES = [
  { id: ID(401), code: "UKG", display_en: "UKG", display_te: "", sort_order: 2 },
  { id: ID(402), code: "VI", display_en: "Class VI", display_te: "", sort_order: 8 },
  { id: ID(403), code: "IX", display_en: "Class IX", display_te: "", sort_order: 11 },
];

/** Labels, kinds and limits as the API sends them, from the file it seeds them from. */
function attributes() {
  const yaml = readFileSync(
    join(process.cwd(), "../api/app/students/attributes.yaml"),
    "utf8",
  ).split("\nattributes:\n")[1];
  return (yaml ?? "").split(/\n {2}(?=[a-z_0-9]+:\n)/).flatMap((block, position) => {
    const key = /^ *([a-z_0-9]+):/.exec(block)?.[1];
    const label = /label_en: (.+)/.exec(block)?.[1];
    if (!key || !label) return [];
    const list = (name: string) =>
      new RegExp(`${name}: \\[([^\\]]+)\\]`, "s")
        .exec(block.split("canonical_policy")[0] ?? "")?.[1]
        ?.split(",")
        .map((item) => item.trim().replace(/"/g, "")) ?? null;
    return [
      {
        key,
        data_type: /data_type: (\w+)/.exec(block)?.[1] ?? "text",
        classification: /classification: (C\d)/.exec(block)?.[1] ?? "C2",
        is_identity: /is_identity: true/.test(block),
        label_en: label,
        label_te: "",
        sort_order: position,
        allowed_sources: list("sources"),
        allowed_values: list("values"),
        precedence: [],
        is_global: true,
      },
    ];
  });
}

const value = (key: string, text: string, n: number) => ({
  id: ID(500 + n),
  attribute_key: key,
  source: "admission_register",
  value: text,
  masked: false,
  verification_status: "unverified",
  verified_by: null,
  verified_at: null,
  recorded_by: ID(1),
  recorded_at: "2026-06-12T05:00:00Z",
  evidence_document_id: null,
  import_batch_id: null,
  change_request_id: null,
  superseded_by: null,
  current: true,
});

function student() {
  const given = {
    full_name: "SYNTHETICA VENKATA LAKSHMI PRASANNA",
    dob: "2012-03-14",
    father_name: "SYNTHETICA VENKATESWARLU",
    admission_no: "2019/0457",
  };
  return {
    id: CHILD,
    status: "active",
    admission_no: given.admission_no,
    version: 4,
    created_at: "2026-06-12T05:00:00Z",
    updated_at: "2026-06-12T05:00:00Z",
    enrollment: {
      section_id: SECTION,
      class_id: ID(403),
      academic_year_id: YEAR,
      label: "IX-B",
      roll_no: "17",
    },
    canonical: Object.fromEntries(
      Object.entries(given).map(([key, text]) => [
        key,
        {
          value: text,
          source: "admission_register",
          verified: false,
          provisional: true,
          masked: false,
          conflicts: [],
        },
      ]),
    ),
    values: Object.fromEntries(
      Object.entries(given).map(([key, text], n) => [key, [value(key, text, n)]]),
    ),
    sensitive_revealable: false,
  };
}

const SIBLING = {
  student_id: ID(102),
  display_name: "Synthetica Anil",
  admission_no: "2021/0212",
  status: "active",
  class_section: "VI-A",
};
const FAMILY = {
  reason: "phone",
  children: [SIBLING],
  parents: [
    {
      guardian_id: ID(601),
      full_name: "Synthetica Venkateswarlu",
      relationship: "father",
      relation_detail: null,
      is_primary: true,
    },
    {
      guardian_id: ID(602),
      full_name: "Synthetica Padmavathi",
      relationship: "mother",
      relation_detail: null,
      is_primary: false,
    },
  ],
};
const ROWS = [
  ["Synthetica Venkata Lakshmi Prasanna", "2019/0457", "IX-B", "17", "Venkateswarlu", "Tenali"],
  ["Synthetica Lakshmi", "2022/0031", "VI-A", "9", "Anjaneyulu", "Pedakakani"],
  ["Lakshmi", "2024/0110", "VI-A", null, null, null],
].map(([name, number, section, roll, father, village], n) => ({
  id: n ? ID(110 + n) : CHILD,
  display_name: name,
  admission_no: number,
  status: "active",
  class_section: section,
  section_id: SECTION,
  roll_no: roll,
  father_name: father ? `Synthetica ${father}` : null,
  village,
  match: { field: "full_name", score: 0.9 },
}));

async function cannedAnswers(page: Page, sent: Record<string, unknown>[]) {
  const stamp = {
    version: 1,
    created_at: "2026-06-01T00:00:00Z",
    updated_at: "2026-06-01T00:00:00Z",
  };
  const list = (data: unknown) => ({ data, next_cursor: null });
  const answers: Record<string, unknown> = {
    "GET /students/next-admission-number": { admission_no: "2026/0143" },
    "GET /attributes": attributes(),
    "GET /academic-years": list([
      {
        id: YEAR,
        label: "2026-27",
        starts_on: "2026-06-12",
        ends_on: "2027-04-23",
        is_current: true,
        ...stamp,
      },
    ]),
    "GET /classes": list(CLASSES.map((item) => ({ ...item, ...stamp }))),
    "GET /sections": list([
      { id: SECTION, academic_year_id: YEAR, class_id: ID(403), name: "B", ...stamp },
      { id: ID(202), academic_year_id: YEAR, class_id: ID(402), name: "A", ...stamp },
    ]),
    "POST /students/search": list(ROWS),
    [`GET /students/${CHILD}`]: student(),
    [`GET /students/${CHILD}/guardians`]: [
      {
        id: ID(601),
        full_name: "Synthetica Venkateswarlu",
        relationship: "father",
        relation_detail: null,
        is_primary: true,
        has_phone: true,
        has_address: false,
        phone: "••••",
        address: null,
        masked: true,
        preferred_language: null,
        other_children: [SIBLING],
        version: 1,
      },
      {
        id: ID(603),
        full_name: "Synthetica Ramanamma",
        relationship: "guardian",
        relation_detail: "Grandmother",
        is_primary: false,
        has_phone: false,
        has_address: false,
        phone: null,
        address: null,
        masked: false,
        preferred_language: null,
        other_children: [],
        version: 1,
      },
    ],
  };
  await page.route("**/bff/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.split("/api/v1")[1] ?? "";
    const key = `${request.method()} ${path}`;
    if (key === "POST /students/entry-check") {
      const body = request.postDataJSON() as { phones: string[]; full_name?: string };
      return route.fulfill({
        json: {
          same_child: body.full_name
            ? [{ ...SIBLING, status: "left", class_section: null, reason: "father" }]
            : [],
          families: body.phones.length ? [FAMILY] : [],
        },
      });
    }
    if (key === "POST /students") {
      sent.push(request.postDataJSON() as Record<string, unknown>);
      return route.fulfill({ status: 201, json: student() });
    }
    if (key === `POST /students/${CHILD}/details`) {
      sent.push(request.postDataJSON() as Record<string, unknown>);
      return route.fulfill({
        status: 201,
        json: { student_id: CHILD, student_version: 5, recorded: 3 },
      });
    }
    if (key in answers) return route.fulfill({ json: answers[key] });
    return route.fallback();
  });
}

async function look(page: Page, name: string) {
  if (LOOK) await page.screenshot({ path: join(LOOK, `${name}.png`), fullPage: true });
}

async function noSideways(page: Page, name: string) {
  const wide = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(wide, `${name} scrolls sideways`).toBeLessThanOrEqual(1);
}

test.describe("the office counter (FR-FIT, stand-in API)", () => {
  test.skip(!STAND_IN, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test("admits a child with the parents by keyboard, links a brother, and goes on to the next", async ({
    page,
  }) => {
    const sent: Record<string, unknown>[] = [];
    await cannedAnswers(page, sent);
    await signIn(page, "/students/new", OFFICE);
    const number = page.getByLabel("Admission number", { exact: true });
    await expect(number).toHaveValue("2026/0143");
    await expect(page.getByLabel("Father's mobile number")).toBeVisible();
    await look(page, "new-student-1366");
    await expectNoAxeViolations(page, "new student");
    await noSideways(page, "new student");

    // From the number to the mother's name without the mouse: one Tab a box (two over a date's
    // calendar button).
    await page.getByLabel("Class and section", { exact: true }).selectOption(SECTION);
    await expect(page.getByLabel("Class in which admitted")).toHaveValue("IX");
    const name = page.getByLabel("Full name", { exact: true });
    await name.focus();
    await page.keyboard.type("Synthetica Sunil");
    await page.keyboard.press("Tab");
    await page.keyboard.type("14032012");
    await expect(
      page.getByText(/Fourteenth March Two Thousand Twelve · 14 years/).first(),
    ).toBeVisible();
    await page.getByLabel("Gender").selectOption({ label: "Boy" });
    await page.getByLabel("Father's name", { exact: true }).focus();
    await page.keyboard.press("Tab");
    await expect(page.getByLabel("Father's mobile number")).toBeFocused();
    await page.keyboard.type("98765 43210");
    await page.keyboard.press("Tab");
    await look(page, "new-student-family");
    const same = page.getByRole("button", { name: "Brother or sister: use the same parents" });
    await same.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByLabel("Father's name", { exact: true })).toHaveValue(
      "Synthetica Venkateswarlu",
    );
    await expect(page.getByText("Is this child already here?")).toBeVisible();
    await page.keyboard.type("Tenali");
    await expect(page.getByLabel("Village or town")).toHaveValue("Tenali");
    await look(page, "new-student-linked");
    await expectNoAxeViolations(page, "new student, parents linked");

    await page.getByRole("button", { name: "Add and type the next child" }).click();
    await expect(page.getByRole("link", { name: "Open this student" })).toBeVisible();
    await expect(name).toBeFocused();
    await expect(name).toHaveValue("");
    await expect(page.getByLabel("Class and section", { exact: true })).toHaveValue(SECTION);
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({
      section_id: SECTION,
      guardians: [
        { guardian_id: ID(601), relationship: "father", is_primary: true },
        { guardian_id: ID(602), relationship: "mother", is_primary: false },
      ],
    });
    expect(JSON.stringify(sent[0])).toContain('"village"');
  });

  test("finds a child, sees the family and fills in the empty columns together", async ({
    page,
  }) => {
    const sent: Record<string, unknown>[] = [];
    await cannedAnswers(page, sent);
    await signIn(page, "/students", OFFICE);
    const search = page.getByLabel("Name, number, class or village");
    await expect(search).toBeFocused();
    await page.keyboard.type("lakshmi venkateswarlu");
    await page.keyboard.press("Enter");
    await expect(page.getByText("Father: Synthetica Venkateswarlu · Tenali").first()).toBeVisible();
    await look(page, "students-1366");
    await expectNoAxeViolations(page, "students");
    await noSideways(page, "students");

    await page.getByRole("link", { name: "Synthetica Venkata Lakshmi Prasanna" }).click();
    await expect(page.getByText(/Fourteenth March Two Thousand Twelve/)).toBeVisible();
    await look(page, "student-1366");
    await page.getByRole("button", { name: "Fill in empty fields" }).click();
    const dialog = page.getByRole("dialog", { name: "Fill in the empty fields" });
    await dialog.getByLabel("Identification mark 1").fill("A mole on the right cheek");
    await dialog.getByLabel("Medium of instruction").selectOption({ label: "English" });
    await dialog.getByLabel(/^Community/).selectOption({ label: "BC-B" });
    await look(page, "fill-details");
    await expectNoAxeViolations(page, "fill in the empty fields");
    await dialog.getByRole("button", { name: "Save" }).click();
    await expect(dialog).toBeHidden();
    expect(sent[0]).toEqual({
      values: [
        {
          attribute_key: "exam_medium",
          source: "admission_register",
          value: "english",
        },
        {
          attribute_key: "identification_mark_1",
          source: "admission_register",
          value: "A mole on the right cheek",
        },
        { attribute_key: "community", source: "admission_register", value: "bc_b" },
        // UDISE+'s word for BC-B, chosen with it.
        { attribute_key: "category", source: "admission_register", value: "obc" },
      ],
    });

    await page.getByRole("tab", { name: "Parents" }).click();
    await expect(page.getByRole("link", { name: "Synthetica Anil, VI-A" })).toBeVisible();
    await expect(page.getByText("Grandmother")).toBeVisible();
    await look(page, "parents-1366");
    await expectNoAxeViolations(page, "parents");
  });

  test("the same screens on a phone", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await cannedAnswers(page, []);
    await signIn(page, "/students", OFFICE);
    await expect(page.getByText("Father: Synthetica Venkateswarlu · Tenali").first()).toBeVisible();
    await noSideways(page, "students at 375");
    await look(page, "students-375");
    await page.goto("/students/new");
    await expect(page.getByLabel("Father's mobile number")).toBeVisible();
    await noSideways(page, "new student at 375");
    await look(page, "new-student-375");
    await page.goto(`/students/${CHILD}`);
    await page.getByRole("button", { name: "Fill in empty fields" }).click();
    await expect(page.getByLabel("Identification mark 1")).toBeVisible();
    await noSideways(page, "fill in at 375");
    await look(page, "fill-details-375");
  });
});
