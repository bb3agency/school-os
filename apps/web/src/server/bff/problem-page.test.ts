// @vitest-environment node
import { beforeEach, describe, expect, it } from "vitest";
import { GET } from "@/app/bff/api/v1/[...path]/route";
import { createHarness, type Harness } from "@/test/bff-harness";
import { setAuthRuntimeForTesting } from "@/server/runtime";

let h: Harness;

beforeEach(async () => {
  h = await createHarness();
  setAuthRuntimeForTesting(h.runtime);
});

const PRINT = "/bff/api/v1/fees/receipts/0192f3a4-0000-7000-8000-000000000001/print";
/** What a browser sends when a link opens a page of its own. */
const asPage = () => ({
  "sec-fetch-dest": "document",
  "sec-fetch-mode": "navigate",
  "sec-fetch-site": "same-origin",
  referer: `${h.runtime.config.appBaseUrl.origin}/fees/receipts`,
});

describe("a print view or download that is refused (FR-DDA-186)", () => {
  it("FR-DDA-186: shows a page that says to sign in again, not raw JSON", async () => {
    const response = await GET(h.request(PRINT, { headers: asPage() }));
    expect(response.status).toBe(401);
    expect(response.headers.get("content-type")).toBe("text/html; charset=utf-8");
    expect(response.headers.get("content-security-policy")).toContain("default-src 'none'");
    const page = await response.text();
    expect(page).toContain("<h1>Sign in to continue</h1>");
    expect(page).toContain('href="/bff/auth/login?next=%2Ffees%2Freceipts"');
    // printPage() prints a window only when it has a style block: an error must not print.
    expect(page).not.toContain("<style");
  });

  it("FR-DDA-186: keeps the status, escapes what the API says and offers another try", async () => {
    await h.signIn("staff", { sub: "staff-sub-1", name: "Office Clerk" });
    h.setApi(
      () =>
        new Response(
          JSON.stringify({ code: "busy", status: 503, title: "Busy <b>", detail: "Wait." }),
          { status: 503, headers: { "content-type": "application/problem+json" } },
        ),
    );
    const response = await GET(h.request(PRINT, { headers: asPage() }));
    expect(response.status).toBe(503);
    const page = await response.text();
    expect(page).toContain("<h1>Busy &lt;b&gt;</h1>");
    expect(page).toContain(`href="${PRINT}">Try again</a>`);
  });

  it("leaves the app's own requests and good pages as they are", async () => {
    const data = await GET(h.request(PRINT, { headers: { "sec-fetch-dest": "empty" } }));
    expect(data.headers.get("content-type")).toContain("application/problem+json");
    await h.signIn("staff", { sub: "staff-sub-1", name: "Office Clerk" });
    h.setApi(() => new Response("<p>receipt</p>", { headers: { "content-type": "text/html" } }));
    const good = await GET(h.request(PRINT, { headers: asPage() }));
    await expect(good.text()).resolves.toBe("<p>receipt</p>");
  });
});
