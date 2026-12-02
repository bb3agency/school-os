// @vitest-environment node
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { FEATURE_SECTIONS, FEATURE_STATUS, isPlanned } from "./links";

/**
 * Feature statuses on the public pages come from one typed source, `FEATURE_STATUS` in links.ts
 * (FR-MKT-001..003, FR-UI-061). The web app cannot ask the API what is built, so each status names the repo
 * paths that exist once the feature is built, and this test checks them against the tree: a
 * feature marked available must have them, a feature marked planned must not. Building or
 * removing a module therefore fails here until the public pages say the same.
 */
const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, "../../../../..");

describe("feature statuses follow the code (FR-MKT-001..003)", () => {
  it("every feature section has exactly one status, with evidence", () => {
    expect(Object.keys(FEATURE_STATUS).sort()).toEqual([...FEATURE_SECTIONS].sort());
    for (const feature of FEATURE_SECTIONS) {
      expect(["available", "planned"], feature).toContain(FEATURE_STATUS[feature].status);
      expect(FEATURE_STATUS[feature].evidence.length, feature).toBeGreaterThan(0);
    }
  });

  it("an available feature's module and screen exist", () => {
    for (const feature of FEATURE_SECTIONS.filter((f) => !isPlanned(f))) {
      for (const path of FEATURE_STATUS[feature].evidence) {
        expect(existsSync(resolve(repo, path)), `${feature}: ${path} is missing`).toBe(true);
      }
    }
  });

  it("a planned feature is not built yet (otherwise its status is stale)", () => {
    for (const feature of FEATURE_SECTIONS.filter((f) => isPlanned(f))) {
      const built = FEATURE_STATUS[feature].evidence.filter((p) => existsSync(resolve(repo, p)));
      expect(built, `${feature} is built: mark it available in links.ts`).toEqual([]);
    }
  });

  it("no marketing component hard-codes a status: the Planned text is only rendered via isPlanned", () => {
    const sources = readdirSync(here).filter((f) => /\.tsx?$/.test(f) && !/\.test\./.test(f));
    for (const file of sources) {
      const text = readFileSync(resolve(here, file), "utf8");
      if (/\(\s*"planned"\s*\)|PlannedBadge\s/.test(text) && file !== "ui.tsx") {
        expect(text, `${file} shows "Planned" without isPlanned()`).toMatch(/isPlanned\(/);
      }
    }
  });
});
