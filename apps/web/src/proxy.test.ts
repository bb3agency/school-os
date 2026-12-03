// @vitest-environment node
import { unstable_doesMiddlewareMatch as reaches } from "next/experimental/testing/server";
import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { config, proxy } from "./proxy";

function request(path: string, headers: Record<string, string> = {}) {
  return new NextRequest(new URL(path, "https://office.school.example"), { headers });
}

function nonceOf(csp: string | null): string | undefined {
  return /'nonce-([^']+)'/.exec(csp ?? "")?.[1];
}

afterEach(() => {
  vi.unstubAllEnvs();
});

/** The internal page a prefix-less URL is rendered from (next-intl rewrite), path + query. */
function rewrittenTo(response: Response): string | null {
  const target = response.headers.get("x-middleware-rewrite");
  if (!target) return null;
  const url = new URL(target);
  return `${url.pathname}${url.search}`;
}

/** The NEXT_LOCALE value a response sets, or null when it sets none. */
function localeCookieSet(response: Response): string | null {
  const cookie = response.headers.get("set-cookie") ?? "";
  return /(?:^|,\s*)NEXT_LOCALE=([^;]*)/.exec(cookie)?.[1] ?? null;
}

describe("proxy (SEC-010, NFR-I18N-001)", () => {
  it("serves / without a locale in the URL and still sets security headers", () => {
    const response = proxy(request("/"));
    expect(response.status).toBe(200);
    expect(response.headers.get("location")).toBeNull();
    expect(rewrittenTo(response)).toBe("/en");
    expect(response.headers.get("content-security-policy")).toContain("'strict-dynamic'");
    expect(response.headers.get("x-content-type-options")).toBe("nosniff");
  });

  it("serves every page without a prefix, query kept, and names no alternate by path", () => {
    for (const path of [
      "/students",
      "/ask",
      "/ask/c/0192f3a4-0000-7000-8000-00000000c001",
      "/platform/schools",
      "/sign-in",
      "/welcome",
      "/features",
      "/signed-out?kind=operator&error=signin_failed",
      "/settings/users?page=2",
    ]) {
      const response = proxy(request(path));
      expect(response.status, path).toBe(200);
      expect(response.headers.get("location"), path).toBeNull();
      expect(rewrittenTo(response), path).toBe(`/en${path}`);
      expect(response.headers.get("link"), path).toBeNull();
      expect(localeCookieSet(response), path).toBeNull();
    }
  });

  it("negotiates Telugu from Accept-Language when Telugu is switched on (ADR-0036)", () => {
    vi.stubEnv("SOS_TELUGU_ENABLED", "true");
    const response = proxy(request("/", { "accept-language": "te-IN,te;q=0.9,en;q=0.5" }));
    expect(response.headers.get("location")).toBeNull();
    expect(rewrittenTo(response)).toBe("/te");
    const students = proxy(request("/students", { "accept-language": "te" }));
    expect(rewrittenTo(students)).toBe("/te/students");
    expect(students.headers.get("link")).toBeNull();
  });

  it("takes the language from the NEXT_LOCALE cookie first when Telugu is on (ADR-0036)", () => {
    vi.stubEnv("SOS_TELUGU_ENABLED", "true");
    const telugu = proxy(
      request("/students", { cookie: "NEXT_LOCALE=te", "accept-language": "en" }),
    );
    expect(rewrittenTo(telugu)).toBe("/te/students");
    const english = proxy(
      request("/students", { cookie: "NEXT_LOCALE=en", "accept-language": "te" }),
    );
    expect(rewrittenTo(english)).toBe("/en/students");
    // An unknown cookie value falls back to Accept-Language, then English.
    expect(rewrittenTo(proxy(request("/students", { cookie: "NEXT_LOCALE=fr" })))).toBe(
      "/en/students",
    );
  });

  it("redirects old /en URLs with 308 to the same path without the prefix, query kept", () => {
    for (const [path, target] of [
      ["/en", "/"],
      ["/en/", "/"],
      ["/en/students", "/students"],
      ["/en/settings/users?page=2", "/settings/users?page=2"],
      [
        "/en/ask/c/0192f3a4-0000-7000-8000-00000000c001",
        "/ask/c/0192f3a4-0000-7000-8000-00000000c001",
      ],
      ["/en/platform/schools/abc?tab=billing", "/platform/schools/abc?tab=billing"],
      ["/EN/students", "/students"],
    ] as const) {
      const response = proxy(request(path));
      expect(response.status, path).toBe(308);
      expect(response.headers.get("location"), path).toBe(`https://office.school.example${target}`);
      expect(response.headers.get("content-security-policy"), path).toContain("default-src 'self'");
      expect(response.headers.get("x-content-type-options"), path).toBe("nosniff");
      // FR-FIT-054: the page that opened it can ask for the print dialog.
      expect(response.headers.get("cross-origin-opener-policy"), path).toBe("same-origin");
      expect(response.headers.get("strict-transport-security"), path).toContain("max-age=");
      expect(localeCookieSet(response), path).toBeNull();
    }
  });

  it("with Telugu on, /te/x stores Telugu in the cookie and redirects with 308 to /x (ADR-0036)", () => {
    vi.stubEnv("SOS_TELUGU_ENABLED", "true");
    for (const [path, target] of [
      ["/te", "/"],
      ["/te/students?page=2", "/students?page=2"],
      ["/te/platform/schools", "/platform/schools"],
    ] as const) {
      const response = proxy(request(path));
      expect(response.status, path).toBe(308);
      expect(response.headers.get("location"), path).toBe(`https://office.school.example${target}`);
      expect(localeCookieSet(response), path).toBe("te");
      const cookie = response.headers.get("set-cookie") ?? "";
      expect(cookie, path).toMatch(/Path=\//i);
      expect(cookie, path).toMatch(/SameSite=lax/i);
      expect(cookie, path).toMatch(/Max-Age=31536000/i);
      expect(response.headers.get("content-security-policy"), path).toContain("default-src 'self'");
    }
    // An old /en link names English: stored too, so the page it lands on is English.
    const english = proxy(request("/en/students", { cookie: "NEXT_LOCALE=te" }));
    expect(english.status).toBe(308);
    expect(localeCookieSet(english)).toBe("en");
  });

  it("never turns an old prefix into an open redirect", () => {
    for (const path of [
      "/en//evil.example",
      "/en///evil.example/x",
      "/te//evil.example",
      "/en/%2F%2Fevil.example",
      "/en/\\evil.example",
      "/en/%5Cevil.example",
    ]) {
      const response = proxy(request(path));
      const location = response.headers.get("location");
      if (location === null) continue; // not a redirect at all: nothing to follow
      const target = new URL(location);
      expect(target.origin, path).toBe("https://office.school.example");
      expect(target.pathname.startsWith("//"), path).toBe(false);
      // Resolved as a browser would (relative to the page), it stays on this site.
      expect(new URL(location, "https://office.school.example/x").host, path).toBe(
        "office.school.example",
      );
    }
    expect(proxy(request("/en//evil.example")).headers.get("location")).toBe(
      "https://office.school.example/evil.example",
    );
  });

  it("forwards a fresh nonce to rendering via the request CSP header", () => {
    const first = proxy(request("/platform"));
    const second = proxy(request("/platform"));
    const responseCsp = first.headers.get("content-security-policy");
    const nonce = nonceOf(responseCsp);
    expect(nonce).toBeDefined();
    expect(nonceOf(second.headers.get("content-security-policy"))).not.toBe(nonce);
    // Next.js request-header override mechanism (what NextResponse.next({ request }) sets).
    expect(first.headers.get("x-middleware-request-content-security-policy")).toBe(responseCsp);
    expect(first.headers.get("x-middleware-request-x-nonce")).toBe(nonce);
  });

  it("sets HSTS by default and every documented header", () => {
    const headers = proxy(request("/")).headers;
    expect(headers.get("strict-transport-security")).toBe(
      "max-age=63072000; includeSubDomains; preload",
    );
    expect(headers.get("referrer-policy")).toBe("strict-origin-when-cross-origin");
    expect(headers.get("permissions-policy")).toBe(
      "camera=(self), microphone=(), geolocation=(), payment=()",
    );
    expect(headers.get("cross-origin-opener-policy")).toBe("same-origin");
    expect(headers.get("cross-origin-resource-policy")).toBe("same-origin");
  });

  it("skips HSTS and upgrade-insecure-requests for plain-http local runs", () => {
    vi.stubEnv("APP_BASE_URL", "http://localhost:3000");
    const headers = proxy(request("/")).headers;
    expect(headers.get("strict-transport-security")).toBeNull();
    expect(headers.get("content-security-policy")).not.toContain("upgrade-insecure-requests");
  });

  it("passes the current path to layouts for the sign-in return, ignoring a client value", () => {
    const response = proxy(
      request("/settings/users?page=2", { "x-sos-path": "https://evil.example/" }),
    );
    expect(response.headers.get("x-middleware-request-x-sos-path")).toBe("/settings/users?page=2");
  });

  it("serves the signed-out page where it is, keeping its query", () => {
    const response = proxy(request("/signed-out?kind=operator&error=signin_failed"));
    expect(response.status).toBe(200);
    expect(response.headers.get("location")).toBeNull();
    expect(rewrittenTo(response)).toBe("/en/signed-out?kind=operator&error=signin_failed");
  });

  it("does not localise the BFF or health check but still sets headers", () => {
    for (const path of ["/healthz", "/bff/api/v1/me", "/bff/api/v1/files/report.pdf"]) {
      const response = proxy(request(path));
      expect(response.status, path).toBe(200);
      expect(response.headers.get("location"), path).toBeNull();
      expect(response.headers.get("content-security-policy"), path).toContain("default-src 'self'");
    }
  });

  it("leaves the correction memo's CSP to the BFF handler, and only that path (FR-CR-005)", () => {
    const memo = proxy(
      request("/bff/api/v1/change-requests/0192f3a4-0000-7000-8000-00000000c001/memo"),
    );
    expect(memo.headers.get("content-security-policy")).toBeNull();
    expect(memo.headers.get("x-content-type-options")).toBe("nosniff");
    expect(memo.headers.get("cross-origin-opener-policy")).toBe("same-origin");
    for (const path of [
      "/bff/api/v1/change-requests/0192f3a4-0000-7000-8000-00000000c001",
      "/bff/api/v1/change-requests/0192f3a4-0000-7000-8000-00000000c001/memo/x",
      "/bff/api/v1/change-requests/../memo",
    ]) {
      expect(proxy(request(path)).headers.get("content-security-policy"), path).toContain(
        "default-src 'self'",
      );
    }
  });

  it("leaves certificate and register print views' CSP to the API, and only those paths (FR-CERT-011, FR-REG-004)", () => {
    for (const path of [
      "/bff/api/v1/certificates/0192f3a4-0000-7000-8000-0000000ce001/print",
      "/bff/api/v1/registers/transfer-certificates",
      "/bff/api/v1/registers/certificates",
      "/bff/api/v1/registers/admission-withdrawal",
    ]) {
      const response = proxy(request(path));
      expect(response.headers.get("content-security-policy"), path).toBeNull();
      expect(response.headers.get("x-content-type-options"), path).toBe("nosniff");
    }
    for (const path of [
      "/bff/api/v1/certificates/0192f3a4-0000-7000-8000-0000000ce001",
      "/bff/api/v1/certificates/0192f3a4-0000-7000-8000-0000000ce001/print/x",
      "/bff/api/v1/certificates/../print",
      "/bff/api/v1/registers/other",
      "/bff/api/v1/registers/certificates/x",
    ]) {
      expect(proxy(request(path)).headers.get("content-security-policy"), path).toContain(
        "default-src 'self'",
      );
    }
  });

  it("XB-01 (SEC-010): every API print page opened in the browser keeps its own hashed-style CSP", () => {
    const id = "0192f3a4-0000-7000-8000-0000000ab001";
    // Each of these answers text/html with a `<style>` block pinned by hash in the API's own
    // policy; under the page-wide `style-src 'self'` the A4 layout is lost in production.
    for (const path of [
      `/bff/api/v1/fees/receipts/${id}/print`,
      `/bff/api/v1/fees/refunds/${id}/print`,
      "/bff/api/v1/fees/reports/daily/print",
      // FM-07 hand-over slip and FM-10 fee structure notice (FR-FEE-110).
      "/bff/api/v1/fees/family-payments/slip",
      // FR-FIT-050, FR-FIT-051, FR-FIT-057: due slips, a fee statement, a family's receipts.
      "/bff/api/v1/fees/family-payments/receipts",
      "/bff/api/v1/fees/dues/slips/print",
      `/bff/api/v1/fees/accounts/${id}/statement/print`,
      "/bff/api/v1/fees/structure-notice/print",
      "/bff/api/v1/fees/cheques/deposit-slip/print",
      "/bff/api/v1/fees/before-exams/print",
      "/bff/api/v1/fees/before-exams/summary/print",
      `/bff/api/v1/students/${id}/apaar-consent/form`,
      `/bff/api/v1/sections/${id}/apaar-consent-forms`,
      `/bff/api/v1/sections/${id}/join-slips`,
      "/bff/api/v1/consents/forms",
      "/bff/api/v1/privacy/templates/notice_parents/preview",
      `/bff/api/v1/privacy/requests/${id}/letters/acknowledgement`,
      // FO-06, FO-11: enrolment statistics sheet and scheme attendance list.
      "/bff/api/v1/reports/enrolment-statistics/print",
      "/bff/api/v1/scheme-packs/attendance/print",
      `/bff/api/v1/compliance/inspection-packs/${id}/index`,
      "/bff/api/v1/compliance/dates/print",
      "/bff/api/v1/compliance/checks/print",
      // FR-APC-015: the APAAR on board forms list.
      "/bff/api/v1/dq/apaar-board/print",
      // FT-04 (FR-RC-014): report-card print views.
      `/bff/api/v1/report-card-batches/${id}/print`,
      `/bff/api/v1/report-cards/${id}/print`,
      // ADR-0066 (FR-HPC-024): holistic progress card print views.
      `/bff/api/v1/hpc-batches/${id}/print`,
      `/bff/api/v1/hpc-cards/${id}/print`,
      // FR-WEL-018..020: wellbeing checklist, helpline notice, policy template.
      "/bff/api/v1/compliance/wellbeing/print",
      "/bff/api/v1/compliance/wellbeing/helplines/print",
      "/bff/api/v1/compliance/wellbeing/policy-template",
      // FT-07 (FR-ATT-043, FR-ATT-055): eligibility sheet and condonation register.
      `/bff/api/v1/sections/${id}/attendance-eligibility/print`,
      "/bff/api/v1/attendance-condonations/print",
      // FT-07 (FR-ATT-064, FR-ATT-065): attendance letters.
      `/bff/api/v1/attendance-letters/${id}/print`,
      `/bff/api/v1/attendance-letter-batches/${id}/print`,
      // Wave F10 (ADR-0074): hall tickets, door lists and the duty chart.
      `/bff/api/v1/exams/${id}/sections/${id}/hall-tickets/print`,
      `/bff/api/v1/seating-plans/${id}/door-lists/print`,
      `/bff/api/v1/exams/${id}/duty-chart/print`,
    ]) {
      const response = proxy(request(path));
      expect(response.headers.get("content-security-policy"), path).toBeNull();
      expect(response.headers.get("x-content-type-options"), path).toBe("nosniff");
    }
    for (const path of [
      `/bff/api/v1/fees/receipts/${id}`,
      `/bff/api/v1/fees/receipts/${id}/print/x`,
      "/bff/api/v1/fees/receipts/../print",
      "/bff/api/v1/fees/reports/daily",
      "/bff/api/v1/fees/family-payments",
      "/bff/api/v1/fees/structure-notice",
      "/bff/api/v1/fees/cheques",
      "/bff/api/v1/fees/cheques/deposit-slip/print/x",
      "/bff/api/v1/fees/before-exams",
      "/bff/api/v1/fees/before-exams/summary",
      `/bff/api/v1/students/${id}/apaar-consent`,
      `/bff/api/v1/sections/${id}/join-slips/x`,
      "/bff/api/v1/consents/summary",
      "/bff/api/v1/privacy/templates/notice_parents/pdf",
      `/bff/api/v1/privacy/requests/${id}`,
      "/bff/api/v1/reports/enrolment-statistics",
      "/bff/api/v1/scheme-packs/attendance",
      `/bff/api/v1/compliance/inspection-packs/${id}`,
      "/bff/api/v1/dq/apaar-board",
      "/bff/api/v1/dq/apaar-board/print/x",
      `/bff/api/v1/compliance/inspection-packs/${id}/index/x`,
      "/bff/api/v1/compliance/wellbeing",
      "/bff/api/v1/compliance/wellbeing/print/x",
      "/bff/api/v1/compliance/wellbeing/sessions",
      `/bff/api/v1/sections/${id}/attendance-eligibility`,
      "/bff/api/v1/attendance-condonations",
      "/bff/api/v1/attendance-letters",
      `/bff/api/v1/attendance-letters/${id}`,
      `/bff/api/v1/attendance-letter-batches/${id}/print/x`,
      `/bff/api/v1/exams/${id}/schedule`,
      `/bff/api/v1/seating-plans/${id}`,
    ]) {
      expect(proxy(request(path)).headers.get("content-security-policy"), path).toContain(
        "default-src 'self'",
      );
    }
  });

  it("XB-01 (SEC-010): no HTML page of the API (apps/api/openapi.json) is left under the page-wide CSP", async () => {
    const { readFile } = await import("node:fs/promises");
    const openapi = JSON.parse(
      await readFile(new URL("../../api/openapi.json", import.meta.url), "utf8"),
    ) as {
      paths: Record<string, { get?: { responses?: Record<string, { content?: object }> } }>;
    };
    const sample: Record<string, string> = {
      profile_key: "bseap-ssc-2027",
      key: "notice_parents",
      letter: "acknowledgement",
    };
    const htmlPages = Object.entries(openapi.paths)
      .filter(([, item]) => "text/html" in (item.get?.responses?.["200"]?.content ?? {}))
      .map(([path]) =>
        path.replace(
          /\{([a-z_]+)\}/g,
          (_, name: string) => sample[name] ?? "0192f3a4-0000-7000-8000-0000000ab001",
        ),
      );
    expect(htmlPages.length).toBeGreaterThan(10);
    for (const path of htmlPages) {
      expect(proxy(request(`/bff${path}`)).headers.get("content-security-policy"), path).toBeNull();
    }
  });

  it("leaves the readiness slips' CSP to the API, and only that path (FR-DQ-045)", () => {
    const slips = proxy(request("/bff/api/v1/dq/readiness/bseap-ssc-2027/slips"));
    expect(slips.headers.get("content-security-policy")).toBeNull();
    expect(slips.headers.get("x-content-type-options")).toBe("nosniff");
    for (const path of [
      "/bff/api/v1/dq/readiness/bseap-ssc-2027",
      "/bff/api/v1/dq/readiness/bseap-ssc-2027/slips/x",
      "/bff/api/v1/dq/readiness/../slips",
    ]) {
      expect(proxy(request(path)).headers.get("content-security-policy"), path).toContain(
        "default-src 'self'",
      );
    }
  });

  it("leaves the fix-owner letters' CSP to the API, and only those paths (FA-08)", () => {
    for (const path of [
      "/bff/api/v1/dq/readiness/bseap-ssc-2027/parent-letters",
      "/bff/api/v1/dq/readiness/bseap-ssc-2027/board-letter",
    ]) {
      const page = proxy(request(path));
      expect(page.headers.get("content-security-policy"), path).toBeNull();
      expect(page.headers.get("x-content-type-options"), path).toBe("nosniff");
    }
    for (const path of [
      "/bff/api/v1/dq/readiness/bseap-ssc-2027/fix-letters",
      "/bff/api/v1/dq/readiness/bseap-ssc-2027/parent-letters/x",
      "/bff/api/v1/dq/readiness/../board-letter",
    ]) {
      expect(proxy(request(path)).headers.get("content-security-policy"), path).toContain(
        "default-src 'self'",
      );
    }
  });
});

describe("proxy with Telugu switched off (ADR-0036, the default)", () => {
  it("redirects every /te URL with 308 to the same path without a prefix, query kept, no cookie", () => {
    for (const [path, target] of [
      ["/te", "/"],
      ["/te/", "/"],
      ["/te/students", "/students"],
      ["/te/settings/users?page=2", "/settings/users?page=2"],
      ["/te/platform/schools/abc", "/platform/schools/abc"],
    ] as const) {
      const response = proxy(request(path, { cookie: "NEXT_LOCALE=te" }));
      expect(response.status, path).toBe(308);
      expect(response.headers.get("location"), path).toBe(`https://office.school.example${target}`);
      expect(response.headers.get("content-security-policy"), path).toContain("default-src 'self'");
      expect(response.headers.get("x-content-type-options"), path).toBe("nosniff");
      expect(localeCookieSet(response), path).toBeNull();
    }
  });

  it("treats an unrecognised or empty switch value as off", () => {
    for (const value of ["", "false", "0", "no", "off", "maybe"]) {
      vi.stubEnv("SOS_TELUGU_ENABLED", value);
      const redirected = proxy(request("/te/students"));
      expect(redirected.headers.get("location"), value).toBe(
        "https://office.school.example/students",
      );
      expect(localeCookieSet(redirected), value).toBeNull();
      expect(rewrittenTo(proxy(request("/students", { cookie: "NEXT_LOCALE=te" }))), value).toBe(
        "/en/students",
      );
    }
  });

  it("never selects Telugu from Accept-Language or a stored locale cookie", () => {
    const fromHeader = proxy(request("/", { "accept-language": "te-IN,te;q=0.9" }));
    expect(fromHeader.headers.get("location")).toBeNull();
    expect(rewrittenTo(fromHeader)).toBe("/en");
    const fromCookie = proxy(request("/", { cookie: "NEXT_LOCALE=te" }));
    expect(rewrittenTo(fromCookie)).toBe("/en");
    const both = proxy(request("/students", { cookie: "NEXT_LOCALE=te", "accept-language": "te" }));
    expect(both.headers.get("location")).toBeNull();
    expect(rewrittenTo(both)).toBe("/en/students");
    // The stored choice is left alone for when Telugu returns (no Set-Cookie while off).
    expect(localeCookieSet(both)).toBeNull();
  });

  it("serves pages in English and names no alternate at all", () => {
    const response = proxy(request("/students", { "accept-language": "te" }));
    expect(response.headers.get("location")).toBeNull();
    expect(response.headers.get("link")).toBeNull();
  });

  it("does not treat paths that merely start with en or te as prefixed", () => {
    for (const path of ["/tests", "/teachers", "/entries", "/students/en", "/students/te"]) {
      const response = proxy(request(path));
      expect(response.headers.get("location"), path).toBeNull();
      expect(rewrittenTo(response), path).toBe(`/en${path}`);
    }
  });
});

describe("every page comes with its policy (FR-ACC-046, SEC-010)", () => {
  const seen = (url: string) => reaches({ config, url });

  it("also a page whose address has a dot", () => {
    for (const path of [
      "/",
      "/sign-in",
      "/en/students/x.y",
      "/students/x.y",
      "/settings/users/a.b",
      "/platform/schools/x.svg",
      "/en/illustrations/x.svg",
      "/p/x.y",
      "/x.y/sign-in",
      "/bff/auth/sign-in",
      "/bff/api/v1/documents/x.pdf",
    ]) {
      expect(seen(path), path).toBe(true);
    }
  });

  it("not our own static files", () => {
    for (const path of [
      "/_next/static/chunks/a.js",
      "/illustrations/office-register.svg",
      "/fonts/telugu/noto-sans-telugu-telugu-400-normal.woff2",
      "/p/fonts/telugu/noto-sans-telugu-telugu-400-normal.woff2",
    ]) {
      expect(seen(path), path).toBe(false);
    }
  });
});

describe("one address for the staff and operator pages (FR-ACC-045)", () => {
  const at = (url: string, method = "GET") =>
    proxy(new NextRequest(url, { method, headers: { host: new URL(url).host } }));

  it("the operators' host and a school's own domain lead to APP_BASE_URL, where posts are taken", () => {
    vi.stubEnv("APP_BASE_URL", "https://office.school.example");
    for (const [from, to] of [
      [
        "https://admin.school.example/platform/sign-in?next=%2Fplatform%2Ffleet",
        "/platform/sign-in?next=%2Fplatform%2Ffleet",
      ],
      ["https://erp.sunrise.example/set-password", "/set-password"],
      ["https://erp.sunrise.example/", "/"],
      ["https://erp.sunrise.example//evil.example/x", "//evil.example/x"],
    ] as const) {
      const response = at(from);
      expect(response.status, from).toBe(307);
      expect(response.headers.get("location"), from).toBe(`https://office.school.example${to}`);
      expect(response.headers.get("strict-transport-security")).toContain("max-age");
    }
  });

  it("leaves its own address, posts, the BFF, health checks and a local run alone", () => {
    vi.stubEnv("APP_BASE_URL", "https://office.school.example");
    expect(at("https://office.school.example/sign-in").status).toBe(200);
    expect(at("https://erp.sunrise.example/sign-in", "POST").headers.get("location")).toBeNull();
    expect(at("https://erp.sunrise.example/bff/auth/session").headers.get("location")).toBeNull();
    expect(at("http://10.0.1.7:3000/healthz").headers.get("location")).toBeNull();
    vi.stubEnv("APP_BASE_URL", "http://localhost:3000");
    expect(at("http://127.0.0.1:3000/sign-in").headers.get("location")).toBeNull();
  });
});
