// @vitest-environment node
import { randomBytes } from "node:crypto";
import type * as Navigation from "next/navigation";
import { Children, isValidElement, type ReactElement, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SessionKind } from "@/server/config";
import { setAuthRuntimeForTesting } from "@/server/runtime";
import { sessionCookieName } from "@/server/session/cookies";
import {
  createHarness,
  defaultApi,
  HARNESS_ME,
  HARNESS_TENANT,
  type Harness,
} from "@/test/bff-harness";

/**
 * Layouts and the school picker call the API from the server (RSC) with the user's tokens
 * (FR-IAM-013, SEC-004). Node environment: the service token is signed with WebCrypto.
 * The returned elements are inspected (not rendered): props carry data, never tokens.
 */

const cookieJar = new Map<string, string>();
let requestPath = "/settings/users";

vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (cookieJar.has(name) ? { name, value: cookieJar.get(name) } : undefined),
  }),
  headers: async () => new Headers({ "x-sos-path": requestPath }),
}));

class RedirectSignal extends Error {
  constructor(readonly url: string) {
    super(`redirect ${url}`);
  }
}

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    redirect: (url: string) => {
      throw new RedirectSignal(url);
    },
    notFound: () => {
      throw new RedirectSignal("not-found");
    },
  };
});

import { MeCatchUp } from "@/components/shell/MeCatchUp";
import { ClientMessages } from "@/i18n/ClientMessages";
import ChooseSchoolPage from "./[locale]/choose-school/page";
import PlatformLayout from "./[locale]/platform/layout";
import SchoolLayout from "./[locale]/(school)/layout";

const OTHER = "0192f3a4-0000-7000-8000-000000000002";
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

let h: Harness;

async function signInDirect(kind: SessionKind, activeTenantId: string | null) {
  const created = await h.runtime.store.create({
    kind,
    subject: `${kind}-${randomBytes(4).toString("hex")}`,
    issuer: `schoolos:${kind}`,
    displayName: "Synthetic User",
    authTime: Math.floor(Date.now() / 1000),
    mfa: true,
    tokens: { accessToken: "access-token-synthetic", refreshToken: null },
    accessExpiresAt: Date.now() + 600_000,
    activeTenantId,
  });
  cookieJar.set(sessionCookieName(kind, h.runtime.config.secureCookies), created.cookieValue);
}

async function redirectOf(render: () => Promise<unknown>): Promise<string | null> {
  try {
    await render();
    return null;
  } catch (error) {
    if (error instanceof RedirectSignal) return error.url;
    throw error;
  }
}

beforeEach(async () => {
  h = await createHarness();
  setAuthRuntimeForTesting(h.runtime);
  cookieJar.clear();
  vi.stubEnv("APP_BASE_URL", h.runtime.config.appBaseUrl.origin);
});

afterEach(() => {
  setAuthRuntimeForTesting(null);
  vi.unstubAllEnvs();
});

type ShellProps = {
  permissions: readonly string[] | null;
  canSwitchSchool: boolean;
  paused?: boolean;
  topbarActions?: ReactNode;
};

/** WP-04: the area layouts wrap their shell in `<ClientMessages scope=…>`; the shell is inside. */
function shellOf(element: unknown): ReactElement {
  const wrapper = element as ReactElement<{ scope: string; children: ReactElement }>;
  expect(wrapper.type).toBe(ClientMessages);
  return wrapper.props.children;
}

describe("area layouts send only their own message namespaces (WP-04)", () => {
  it("school console and operator console", async () => {
    await signInDirect("staff", HARNESS_TENANT);
    const school = (await SchoolLayout({ children: "x" })) as ReactElement<{ scope: string }>;
    expect(school.type).toBe(ClientMessages);
    expect(school.props.scope).toBe("schoolBase");
    await signInDirect("operator", null);
    const platform = (await PlatformLayout({ children: "x" })) as ReactElement<{ scope: string }>;
    expect(platform.type).toBe(ClientMessages);
    expect(platform.props.scope).toBe("platform");
  });
});

describe("school layout reads /me from the server (FR-IAM-013)", () => {
  it("passes effective permissions to the shell and sends the active school", async () => {
    await signInDirect("staff", HARNESS_TENANT);
    const element = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<ShellProps>;
    expect(element.props.permissions).toEqual(HARNESS_ME.permissions);
    expect(element.props.canSwitchSchool).toBe(false);
    const call = h.apiCalls.find((r) => new URL(r.url).pathname === "/api/v1/me");
    expect(call?.headers.get("x-active-tenant")).toBe(HARNESS_TENANT);
    expect(call?.headers.get("authorization")).toBe("Bearer access-token-synthetic");
    expect(call?.headers.get("x-service-token")).toMatch(/^ey/);
    expect(JSON.stringify(element.props)).not.toContain("access-token-synthetic");
  });

  it.each(["suspended", "offboarding"])(
    "FR-DDA-361: tells the shell a %s school is paused, with no bell and no other questions",
    async (status) => {
      await signInDirect("staff", HARNESS_TENANT);
      // /me answers the owner of a paused school with all their permissions.
      h.setApi((request) =>
        new URL(request.url).pathname === "/api/v1/me"
          ? json({
              ...HARNESS_ME,
              roles: ["owner"],
              permissions: ["tenant.billing.read", "tenant.export_all", "finance.read"],
              tenant_status: status,
            })
          : defaultApi(request),
      );
      const element = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<ShellProps>;
      expect(element.props.paused).toBe(true);
      expect(element.props.topbarActions).toBeNull();
      const paths = h.apiCalls.map((r) => new URL(r.url).pathname);
      expect(paths.filter((p) => p.includes("/fees/"))).toEqual([]);
    },
  );

  it("names the active school in the sidebar and passes who is signed in (docs/17 §5.2)", async () => {
    await signInDirect("staff", HARNESS_TENANT);
    type Props = ShellProps & {
      schoolName: string | null;
      account: { kind: string; displayName: string | null; roles: readonly string[] | null };
    };
    const element = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Props>;
    expect(element.props.schoolName).toBe("Sample School");
    expect(element.props.account).toEqual({
      kind: "staff",
      displayName: HARNESS_ME.display_name,
      roles: HARNESS_ME.roles,
    });
    const call = h.apiCalls.find((r) => new URL(r.url).pathname === "/api/v1/me/schools");
    expect(call?.headers.get("authorization")).toBe("Bearer access-token-synthetic");

    // The list cannot be read: no name, the console still works.
    h.setApi((request) =>
      new URL(request.url).pathname === "/api/v1/me/schools"
        ? json({ status: 503, code: "unavailable" }, 503)
        : defaultApi(request),
    );
    const without = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Props>;
    expect(without.props.schoolName).toBeNull();
    expect(without.props.permissions).toEqual(HARNESS_ME.permissions);
  });

  it("FR-DDA-185: without /me the menu offers nothing that needs a permission, and asks again", async () => {
    await signInDirect("staff", HARNESS_TENANT);
    const catchesUp = (element: ReactElement<{ banner: ReactElement<{ children: ReactNode }> }>) =>
      Children.toArray(element.props.banner.props.children).some(
        (child) => isValidElement(child) && child.type === MeCatchUp,
      );
    type Props = ShellProps & { banner: ReactElement<{ children: ReactNode }> };
    const answered = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Props>;
    expect(catchesUp(answered)).toBe(false);

    h.setApi((request) =>
      new URL(request.url).pathname === "/api/v1/me"
        ? json({ status: 503, code: "unavailable" }, 503)
        : defaultApi(request),
    );
    const without = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Props>;
    expect(without.props.permissions).toEqual([]);
    expect(catchesUp(without)).toBe(true);
  });

  it("offers 'Switch school' to people in several schools", async () => {
    await signInDirect("staff", HARNESS_TENANT);
    h.setApi((request) =>
      new URL(request.url).pathname === "/api/v1/me"
        ? json({ ...HARNESS_ME, tenant_ids: [HARNESS_TENANT, OTHER] })
        : defaultApi(request),
    );
    const element = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<ShellProps>;
    expect(element.props.canSwitchSchool).toBe(true);
  });

  it("shows the Tally menu only while the school's connector answers (M6, ADR-0032)", async () => {
    await signInDirect("staff", HARNESS_TENANT);
    const tallyUser = { ...HARNESS_ME, permissions: ["finance.read"] };
    let connector = 404;
    h.setApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/api/v1/me") return json(tallyUser);
      // finance.read also reads fees (R2-1B): off for this school.
      if (path === "/api/v1/fees/status") return json({ status: 404, code: "module_hidden" }, 404);
      if (path === "/api/v1/tally/status") {
        return connector === 200
          ? json({ devices_active: 1, silent: false })
          : json({ status: 404, code: "not_found" }, 404);
      }
      return defaultApi(request);
    });
    type Features = ShellProps & { features: { tally?: boolean } };
    const off = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Features>;
    expect(off.props.features).toEqual({
      tally: false,
      fees: false,
      messaging: false,
      disclosure: false,
      admissions: false,
      hpc: false,
      staff: false,
      senior: false,
    });
    connector = 200;
    const on = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Features>;
    expect(on.props.features).toEqual({
      tally: true,
      fees: false,
      messaging: false,
      disclosure: false,
      admissions: false,
      hpc: false,
      staff: false,
      senior: false,
    });
  });

  it("shows the fee menu only while fees are on for the school (R2-1B, FR-FEE-001)", async () => {
    await signInDirect("staff", HARNESS_TENANT);
    const feeUser = { ...HARNESS_ME, permissions: ["fee.collect"] };
    let fees = 404;
    h.setApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/api/v1/me") return json(feeUser);
      if (path === "/api/v1/fees/status") {
        return fees === 200
          ? json({ enabled: true, today: "2026-10-18", financial_year: "2026-27" })
          : json({ status: 404, code: "module_hidden" }, 404);
      }
      return defaultApi(request);
    });
    type Features = ShellProps & { features: { fees?: boolean } };
    const off = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Features>;
    expect(off.props.features).toEqual({
      tally: false,
      fees: false,
      messaging: false,
      disclosure: false,
      admissions: false,
      hpc: false,
      staff: false,
      senior: false,
    });
    fees = 200;
    const on = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Features>;
    expect(on.props.features).toEqual({
      tally: false,
      fees: true,
      messaging: false,
      disclosure: false,
      admissions: false,
      hpc: false,
      staff: false,
      senior: false,
    });
    expect(h.apiCalls.some((r) => new URL(r.url).pathname === "/api/v1/tally/status")).toBe(false);
  });

  it.each(["fee.addon.read", "fee.reconcile", "payments.configure", "tally.configure"])(
    "asks for the fee status for a role holding only %s, so its fee menu item shows (Q3-4, FR-FEE-095)",
    async (permission) => {
      await signInDirect("staff", HARNESS_TENANT);
      h.setApi((request) => {
        const path = new URL(request.url).pathname;
        if (path === "/api/v1/me") return json({ ...HARNESS_ME, permissions: [permission] });
        if (path === "/api/v1/fees/status") {
          return json({ enabled: true, today: "2026-10-18", financial_year: "2026-27" });
        }
        return defaultApi(request);
      });
      type Features = ShellProps & { features: { fees?: boolean } };
      const shell = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Features>;
      expect(shell.props.features.fees).toBe(true);
    },
  );

  it("shows the WhatsApp menu only where messaging is offered (R2-1C, FR-MSG-024)", async () => {
    await signInDirect("staff", HARNESS_TENANT);
    const reader = { ...HARNESS_ME, permissions: ["message.read"] };
    let settings = 404;
    h.setApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/api/v1/me") return json(reader);
      if (path === "/api/v1/messaging/settings") {
        return settings === 200
          ? json({ version: 0 })
          : json({ status: 404, code: "module_unavailable" }, 404);
      }
      return defaultApi(request);
    });
    type Features = ShellProps & { features: { messaging?: boolean } };
    const off = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Features>;
    expect(off.props.features).toEqual({
      tally: false,
      fees: false,
      messaging: false,
      disclosure: false,
      admissions: false,
      hpc: false,
      staff: false,
      senior: false,
    });
    settings = 200;
    const on = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Features>;
    expect(on.props.features).toEqual({
      tally: false,
      fees: false,
      messaging: true,
      disclosure: false,
      admissions: false,
      hpc: false,
      staff: false,
      senior: false,
    });
  });

  it("shows the CBSE disclosure menu only in CBSE schools (R3-1C, FR-DISC-001)", async () => {
    await signInDirect("staff", HARNESS_TENANT);
    const editor = { ...HARNESS_ME, permissions: ["disclosure.edit"] };
    let link = 404;
    h.setApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/api/v1/me") return json(editor);
      if (path === "/api/v1/disclosure/link") {
        return link === 200
          ? json({ url: null, created_at: null })
          : json({ status: 404, code: "module_hidden" }, 404);
      }
      return defaultApi(request);
    });
    type Features = ShellProps & { features: { disclosure?: boolean } };
    const off = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Features>;
    expect(off.props.features.disclosure).toBe(false);
    link = 200;
    const on = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Features>;
    expect(on.props.features.disclosure).toBe(true);
  });

  it("shows the Class XI and XII items only where XI or XII follows CBSE (ADR-0071)", async () => {
    await signInDirect("staff", HARNESS_TENANT);
    const office = { ...HARNESS_ME, permissions: ["student.update_nonidentity"] };
    let applies = false;
    h.setApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/api/v1/me") return json(office);
      if (path === "/api/v1/senior-secondary/streams") return json({ applies, streams: [] });
      return defaultApi(request);
    });
    type Features = ShellProps & { features: { senior?: boolean } };
    const off = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Features>;
    expect(off.props.features.senior).toBe(false);
    applies = true;
    const on = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<Features>;
    expect(on.props.features.senior).toBe(true);
  });

  it("FR-SHW-064: asks for the menu's switches all at once, the school's own ones only once", async () => {
    await signInDirect("staff", HARNESS_TENANT);
    const permissions = [
      "finance.read",
      "message.read",
      "disclosure.edit",
      "admissions.read",
      "hpc.read",
      "staff.read",
      "dq.readiness.read",
    ];
    const answers = 6;
    const waiting: string[] = [];
    let release: () => void = () => {};
    const all = new Promise<void>((resolve) => (release = resolve));
    h.setApi(async (request) => {
      const path = new URL(request.url).pathname;
      if (path === "/api/v1/me") return json({ ...HARNESS_ME, permissions });
      if (path === "/api/v1/me/schools" || path === "/api/v1/announcements") {
        return defaultApi(request);
      }
      waiting.push(path);
      if (waiting.length === answers) release();
      // One after another, the first of these would never be answered.
      await all;
      if (path === "/api/v1/tenant") return json({ modules_hidden: ["hpc"] });
      return json({ applies: true });
    });
    const element = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<
      ShellProps & { features: Record<string, boolean> }
    >;
    expect(waiting.sort()).toEqual([
      "/api/v1/disclosure/link",
      "/api/v1/fees/status",
      "/api/v1/messaging/settings",
      "/api/v1/senior-secondary/streams",
      "/api/v1/tally/status",
      "/api/v1/tenant",
    ]);
    expect(element.props.features).toEqual({
      tally: true,
      fees: true,
      messaging: true,
      disclosure: true,
      admissions: true,
      hpc: false,
      staff: true,
      senior: true,
    });
  });

  it("does not ask for the Tally status for people without a Tally permission", async () => {
    await signInDirect("staff", HARNESS_TENANT);
    const element = shellOf(await SchoolLayout({ children: "x" })) as ReactElement<
      ShellProps & { features: { tally?: boolean } }
    >;
    expect(element.props.features).toEqual({
      tally: false,
      fees: false,
      messaging: false,
      disclosure: false,
      admissions: false,
      hpc: false,
      staff: false,
      senior: false,
    });
    expect(h.apiCalls.some((r) => new URL(r.url).pathname === "/api/v1/tally/status")).toBe(false);
    expect(h.apiCalls.some((r) => new URL(r.url).pathname === "/api/v1/messaging/settings")).toBe(
      false,
    );
    expect(h.apiCalls.some((r) => new URL(r.url).pathname === "/api/v1/fees/status")).toBe(false);
    expect(h.apiCalls.some((r) => new URL(r.url).pathname === "/api/v1/disclosure/link")).toBe(
      false,
    );
  });

  it("goes back to the picker when the API says the school must be chosen again", async () => {
    requestPath = "/audit?page=2";
    await signInDirect("staff", HARNESS_TENANT);
    h.setApi((request) =>
      new URL(request.url).pathname === "/api/v1/me"
        ? json({ status: 409, code: "active_tenant_required" }, 409)
        : defaultApi(request),
    );
    expect(await redirectOf(() => SchoolLayout({ children: "x" }))).toBe(
      "/choose-school?next=%2Faudit%3Fpage%3D2",
    );
  });

  it("the picker address carries no locale with Telugu on or off (ADR-0036 note)", async () => {
    for (const telugu of ["true", "false"]) {
      vi.stubEnv("SOS_TELUGU_ENABLED", telugu);
      requestPath = "/audit";
      await signInDirect("staff", HARNESS_TENANT);
      h.setApi((request) =>
        new URL(request.url).pathname === "/api/v1/me"
          ? json({ status: 409, code: "active_tenant_required" }, 409)
          : defaultApi(request),
      );
      expect(await redirectOf(() => SchoolLayout({ children: "x" })), telugu).toBe(
        "/choose-school?next=%2Faudit",
      );
    }
  });
});

describe("platform layout reads /platform/me", () => {
  it("passes the operator's permissions to the shell", async () => {
    await signInDirect("operator", null);
    h.setApi((request) =>
      new URL(request.url).pathname === "/api/v1/platform/me"
        ? json({
            operator_id: "0192f3a4-0000-7000-8000-0000000000f1",
            roles: ["billing_admin"],
            permissions: ["platform.invoices.read"],
            step_up_fresh: false,
          })
        : defaultApi(request),
    );
    const element = shellOf(await PlatformLayout({ children: "x" })) as ReactElement<
      ShellProps & { account: { displayName: string | null; roles: readonly string[] | null } }
    >;
    expect(element.props.permissions).toEqual(["platform.invoices.read"]);
    expect(element.props.account).toEqual({
      displayName: "Synthetic User",
      roles: ["billing_admin"],
    });
    const call = h.apiCalls.find((r) => new URL(r.url).pathname === "/api/v1/platform/me");
    expect(call?.headers.has("x-active-tenant")).toBe(false);
  });
});

describe("school picker page (ADR-0019)", () => {
  type PickerProps = { schools: Array<{ tenant_id: string; status: string }>; next: string };
  type Shell = ReactElement<{ children: ReactNode }>;

  /** The school list inside the shell (pending invitations, DL-09, may sit beside it). */
  function picker(element: Shell): PickerProps {
    const found = Children.toArray(element.props.children).find(
      (child): child is ReactElement<PickerProps> =>
        isValidElement(child) && "schools" in (child.props as object),
    );
    if (!found) throw new Error("no school list in the picker page");
    return found.props;
  }

  it("lists the user's schools (no X-Active-Tenant) and keeps a safe next", async () => {
    await signInDirect("staff", null);
    h.setApi((request) =>
      new URL(request.url).pathname === "/api/v1/me/schools"
        ? json({
            data: [
              { tenant_id: HARNESS_TENANT, name: "A", code: "a", status: "active" },
              { tenant_id: OTHER, name: "B", code: "b", status: "suspended" },
            ],
          })
        : defaultApi(request),
    );
    const element = (await ChooseSchoolPage({
      searchParams: Promise.resolve({ next: "https://evil.example/phish" }),
    })) as Shell;
    expect(picker(element).schools.map((s) => s.status)).toEqual(["active", "suspended"]);
    expect(picker(element).next).toBe("/");
    const call = h.apiCalls.find((r) => new URL(r.url).pathname === "/api/v1/me/schools");
    expect(call?.headers.has("x-active-tenant")).toBe(false);
  });

  it("keeps a same-origin next and sends people with no school to 'no access yet'", async () => {
    // Telugu switched on explicitly (ADR-0036): the language is in the cookie, not the URL.
    vi.stubEnv("SOS_TELUGU_ENABLED", "true");
    await signInDirect("staff", null);
    const element = (await ChooseSchoolPage({
      searchParams: Promise.resolve({ next: "/settings/users" }),
    })) as Shell;
    expect(picker(element).next).toBe("/settings/users");
    // An old prefixed return address loses its prefix; the picker itself is never "next".
    const legacy = (await ChooseSchoolPage({
      searchParams: Promise.resolve({ next: "/te/settings/users" }),
    })) as Shell;
    expect(picker(legacy).next).toBe("/settings/users");
    const loop = (await ChooseSchoolPage({
      searchParams: Promise.resolve({ next: "/choose-school?next=%2F" }),
    })) as Shell;
    expect(picker(loop).next).toBe("/");

    h.setApi((request) =>
      new URL(request.url).pathname === "/api/v1/me/schools"
        ? json({ data: [] })
        : defaultApi(request),
    );
    expect(await redirectOf(() => ChooseSchoolPage({ searchParams: Promise.resolve({}) }))).toBe(
      "/no-access",
    );
  });

  it("with Telugu switched off, 'no access yet' is the same prefix-less page (ADR-0036)", async () => {
    await signInDirect("staff", null);
    h.setApi((request) =>
      new URL(request.url).pathname === "/api/v1/me/schools"
        ? json({ data: [] })
        : defaultApi(request),
    );
    expect(await redirectOf(() => ChooseSchoolPage({ searchParams: Promise.resolve({}) }))).toBe(
      "/no-access",
    );
  });
});
