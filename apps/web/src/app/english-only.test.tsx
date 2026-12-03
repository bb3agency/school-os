import { act, cleanup, waitFor } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { isValidElement, type ReactElement } from "react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { PlatformShell } from "@/components/shell/PlatformShell";
import { SchoolShell } from "@/components/shell/SchoolShell";
import { NextIntlClientProvider } from "next-intl";
import { ClientMessages } from "@/i18n/ClientMessages";
import { CLIENT_NAMESPACES, pickMessages } from "@/i18n/client-messages";
import { SCHOOL_AREAS, type SchoolArea } from "@/i18n/school-areas";
import { intlErrors, messages, renderWithIntl, testQueryClient } from "@/test/render";

/**
 * ADR-0036 (English first, Telugu hidden): with SOS_TELUGU_ENABLED off (the default) no page
 * shows Telugu. Every page under app/[locale] is rendered inside its shell, with the school's
 * languages set to Telugu and English, the API answering 404 (empty and error states), and
 * the DOM is scanned for Telugu script (U+0C00–U+0C7F), the word "Telugu", `lang="te"`,
 * `hreflang="te"`, links to /te and any address with a locale prefix. Pages that need a live session (server layouts are
 * covered in layouts.node.test.tsx) are skipped here, and the count of pages scanned is pinned.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/en/students",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
    notFound: () => {
      throw new Error("NEXT_NOT_FOUND");
    },
    redirect: (url: string) => {
      throw new Error(`NEXT_REDIRECT ${url}`);
    },
  };
});

vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => undefined, getAll: () => [] }),
  headers: async () => new Headers({ "x-sos-path": "/" }),
}));

const UUID = "0192f3a4-0000-7000-8000-00000000c101";
/** Any route parameter the page asks for: `locale` is English, every id a synthetic UUID. */
const params = () =>
  Promise.resolve(
    new Proxy({ locale: "en" } as Record<string, string>, {
      get: (target, key) => (typeof key === "string" ? (target[key] ?? UUID) : undefined),
    }),
  );

type PageModule = { default: (props: object) => unknown };
const modules = import.meta.glob("./\\[locale\\]/**/page.tsx") as Record<
  string,
  () => Promise<PageModule>
>;

const TELUGU_SCRIPT = /[ఀ-౿]/;

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => Response.json({ status: 404, code: "not_found" }, { status: 404 })),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

/**
 * Every page module, imported once before the scan. Transforming a page and its feature graph
 * is the slow part, and under a full parallel run one page could pay for a whole feature in its
 * own 60 s budget (once 133 s for ask/search); one shared budget for all imports is stable.
 */
const loaded = new Map<string, PageModule>();
beforeAll(async () => {
  for (const [path, load] of Object.entries(modules)) loaded.set(path, await load());
}, 600_000);

async function element(path: string): Promise<ReactElement | null> {
  const pageModule = loaded.get(path) ?? (await modules[path]?.());
  if (!pageModule) return null;
  const Page = pageModule.default;
  try {
    const result = await Page({ params: params(), searchParams: Promise.resolve({}) });
    return isValidElement(result) ? result : null;
  } catch {
    return null;
  }
}

function offenders(root: HTMLElement): string[] {
  const found: string[] = [];
  const text = root.textContent ?? "";
  if (TELUGU_SCRIPT.test(text)) found.push(`script: ${text.match(/.{0,20}[ఀ-౿]+/)?.[0]}`);
  if (/Telugu/i.test(text)) found.push(`word: ${text.match(/.{0,40}Telugu.{0,20}/i)?.[0]}`);
  const attrs = root.querySelectorAll("[lang='te'], [hreflang='te'], a[href^='/te']");
  if (attrs.length > 0) found.push(`attributes: ${attrs.length}`);
  for (const input of root.querySelectorAll<HTMLInputElement>("input, textarea, option")) {
    if (TELUGU_SCRIPT.test(input.value ?? "") || /_te$/.test(input.name ?? "")) {
      found.push(`field: ${input.name || input.value}`);
    }
  }
  return found;
}

/**
 * Links, forms and resources whose address names a locale (`/en`, `/te`, `/en/...`): no URL
 * carries a locale in any language (product owner 2026-09-30, ADR-0036 note).
 */
function localePrefixed(root: HTMLElement): string[] {
  const found: string[] = [];
  for (const node of root.querySelectorAll("[href], [action], [src]")) {
    for (const attr of ["href", "action", "src"]) {
      const value = node.getAttribute(attr);
      if (value && /^\/(en|te)(\/|$|\?|#)/i.test(value)) {
        found.push(`locale in URL: ${node.tagName.toLowerCase()} ${attr}=${value}`);
      }
    }
  }
  return found;
}

/**
 * One test per page: importing and rendering ~90 pages took one long test (about 10 s alone,
 * minutes on a loaded machine where the 120 s budget ran out). Each page now has its own
 * budget and names itself when it fails; the last test checks the scan's coverage. Tests in
 * a file run in order, so run the whole file (a `-t` filter leaves the coverage test short).
 */
const PATHS = Object.keys(modules).sort();
/** Pages that render `<ClientMessages scope="marketing" | "dev">` themselves (WP-04). */
const SELF_SCOPED = /^\.\/\[locale\]\/(welcome|features|pricing|security|about|dev)\//;
/** The school area of a page: its folder under (school), settings pages by subfolder. */
function schoolArea(path: string): SchoolArea {
  const rest = path.split("/(school)/")[1] ?? "";
  if (rest === "page.tsx") return "home";
  const [first, second] = rest.split("/");
  const area = first === "settings" ? `settings/${second}` : first;
  if (!area || !(area in SCHOOL_AREAS)) throw new Error(`${path}: no school area`);
  return area as SchoolArea;
}
const scanned: string[] = [];
let links = 0;

describe("English only while Telugu is switched off (ADR-0036)", () => {
  it("finds the pages under app/[locale]", () => {
    expect(PATHS.length).toBeGreaterThan(60);
  });

  it.each(PATHS)(
    "%s shows no Telugu, Telugu field, language switch or locale in a URL",
    async (path) => {
      const page = await element(path);
      if (!page) return;
      // WP-04: each page renders with only the message namespaces its area sends to the
      // browser (CLIENT_NAMESPACES), as under its layout; a missing one fails below.
      const shell = path.includes("/(sign-in)/") ? (
        <ClientMessages scope="signIn">{page}</ClientMessages>
      ) : path.includes("/platform/") ? (
        <ClientMessages scope="platform">
          <PlatformShell permissions={null}>{page}</PlatformShell>
        </ClientMessages>
      ) : path.includes("/(school)/") ? (
        // The school layout sends the shell's list and the area's layout its own (PERF-014).
        // Here a nested ClientMessages would pick from the shell's list, so the area's list is
        // picked from the whole catalogue, as on the server.
        <ClientMessages scope="schoolBase">
          <SchoolShell permissions={null} languages={["te", "en"]}>
            <NextIntlClientProvider
              locale="en"
              messages={pickMessages(messages.englishOnly, CLIENT_NAMESPACES[schoolArea(path)])}
            >
              {page}
            </NextIntlClientProvider>
          </SchoolShell>
        </ClientMessages>
      ) : SELF_SCOPED.test(path) ? (
        // Marketing and dev pages wrap themselves in their scope. On the server that picks
        // from the whole catalogue; in this client render it picks from the nearest provider,
        // so the same scope goes outside (picking it again changes nothing).
        <ClientMessages scope={path.includes("/dev/") ? "dev" : "marketing"}>{page}</ClientMessages>
      ) : (
        // The other pages outside an area (sign-in states, school picker) have the root
        // layout's namespaces only.
        <ClientMessages scope="root">{page}</ClientMessages>
      );
      const queryClient = testQueryClient();
      const { container } = renderWithIntl(shell, "en", queryClient);
      // Let every query settle into its error or empty state before scanning (one timer tick
      // was not always enough on a loaded machine, so some pages were scanned while loading).
      await waitFor(() => expect(queryClient.isFetching()).toBe(0), { timeout: 20_000 });
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 0));
      });
      expect([...offenders(container), ...localePrefixed(container)]).toEqual([]);
      links += container.querySelectorAll("a[href^='/']").length;
      expect(container.querySelector("nav[aria-label='Language']"), path).toBeNull();
      // No message missing from the area's namespaces (WP-04), and no ICU errors.
      expect(intlErrors, path).toEqual([]);
      // WA-04: a page whose queries all fail settles; it does not fetch in a loop (a failed
      // /me refetched on every remount, hundreds of calls, and timed this scan out under load).
      const settled = vi.mocked(fetch).mock.calls.length;
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 50));
      });
      expect(vi.mocked(fetch).mock.calls.length - settled, `${path}: requests after settling`).toBe(
        0,
      );
      expect(settled, `${path}: requests`).toBeLessThan(40);
      scanned.push(path);
    },
    60_000,
  );

  it("the scan covered the pages and their links", () => {
    // The scan really looked at in-app links (none may name a locale).
    expect(links).toBeGreaterThan(50);
    // Most pages render without a session; pinned so a broken import cannot empty the scan.
    expect(scanned.length).toBeGreaterThan(75);
    // The public marketing pages (docs/17 §5.6) are always part of the scan.
    expect(scanned).toEqual(
      expect.arrayContaining(
        ["welcome", "features", "security", "pricing", "about"].map(
          (page) => `./[locale]/${page}/page.tsx`,
        ),
      ),
    );
  });

  it("the scan finds Telugu when it is switched on (the check itself works)", async () => {
    const page = await element("./[locale]/welcome/page.tsx");
    expect(page).not.toBeNull();
    const { container } = renderWithIntl(
      <SchoolShell permissions={null} languages={["te", "en"]}>
        {page}
      </SchoolShell>,
      { telugu: true },
    );
    expect(offenders(container).length).toBeGreaterThan(0);
  });
});
