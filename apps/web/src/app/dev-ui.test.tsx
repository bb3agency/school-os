import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { screen } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, describe, expect, it, vi } from "vitest";
import { intlErrors, renderWithIntl } from "@/test/render";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/dev/ui",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
    notFound: () => {
      throw new Error("NEXT_NOT_FOUND");
    },
  };
});

import DevUiPage, { generateMetadata } from "./[locale]/dev/ui/page";

afterEach(() => {
  vi.unstubAllEnvs();
});

/**
 * The design-system reference page is local development only (features/dev-ui/enabled.ts):
 * a 404 in production builds and on any address but this computer. When shown it is CSP-safe
 * (SEC-010: no style attributes, images or scripts) and complete in both languages
 * (NFR-I18N-001).
 */
describe("dev UI reference (/[locale]/dev/ui)", () => {
  it("is a 404 in a production build, even on this computer", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("APP_BASE_URL", "http://localhost:3000");
    expect(() => DevUiPage()).toThrow("NEXT_NOT_FOUND");
    await expect(generateMetadata({ params: Promise.resolve({ locale: "en" }) })).resolves.toEqual(
      {},
    );
  });

  it("is a 404 under next dev on any other address", () => {
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("APP_BASE_URL", "https://app.schoolos.example");
    expect(() => DevUiPage()).toThrow("NEXT_NOT_FOUND");
  });

  for (const locale of ["en", "te"] as const) {
    it(`renders every section, CSP-safe, no missing keys [${locale}]`, () => {
      vi.stubEnv("NODE_ENV", "development");
      vi.stubEnv("APP_BASE_URL", "http://localhost:3000");
      // The Telugu render needs Telugu switched on explicitly (ADR-0036).
      if (locale === "te") vi.stubEnv("SOS_TELUGU_ENABLED", "true");
      const { container } = renderWithIntl(DevUiPage(), locale);
      expect(intlErrors).toEqual([]);
      expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
      expect(screen.getAllByRole("heading", { level: 2 }).length).toBeGreaterThanOrEqual(18);
      expect(screen.getByRole("main")).toHaveAttribute("id", "main");
      expect(container.querySelectorAll("[style]")).toHaveLength(0);
      expect(container.querySelectorAll("script, iframe, link")).toHaveLength(0);
      // The only images are the line illustrations from 'self' (docs/17 §5.6).
      for (const img of container.querySelectorAll("img")) {
        expect(img.getAttribute("src") ?? "").toMatch(/^\/illustrations\/[a-z-]+\.svg$/);
      }
      const ids = [...container.querySelectorAll("[id]")].map((element) => element.id);
      expect(new Set(ids).size).toBe(ids.length);
    });
  }

  it("shows the Telugu sample only when Telugu is switched on (ADR-0036)", () => {
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("APP_BASE_URL", "http://localhost:3000");
    const off = renderWithIntl(DevUiPage());
    expect(off.container.querySelector("#ui-telugu")).toBeNull();
    expect(off.container.textContent ?? "").not.toMatch(/Telugu|[\u0C00-\u0C7F]/);
    off.unmount();
    vi.stubEnv("SOS_TELUGU_ENABLED", "true");
    const on = renderWithIntl(DevUiPage(), { telugu: true });
    expect(on.container.querySelector("#ui-telugu")).not.toBeNull();
  });

  it("nothing links to it", () => {
    const src = resolve(dirname(fileURLToPath(import.meta.url)), "..");
    const files = (dir: string): string[] =>
      readdirSync(dir).flatMap((name) => {
        const path = join(dir, name);
        return statSync(path).isDirectory() ? files(path) : [path];
      });
    const linkers = files(src)
      .filter((file) => /\.tsx?$/.test(file) && !/\.test\.tsx?$/.test(file))
      // Any string literal with the path (href, redirect, fetch); prose comments are fine.
      .filter((file) => /["'`][^"'`\n]*\/dev\/ui/.test(readFileSync(file, "utf8")))
      .map((file) => relative(src, file).replaceAll("\\", "/"));
    expect(linkers).toEqual([]);
  });
});
