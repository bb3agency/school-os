import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { importersOf } from "@/test/namespace-scan";

/**
 * What the pages opened every day must not carry before they show (docs/perf/web-budgets.md).
 * `make web-budgets` measures the bytes after a build; this names the import that brought them
 * back, without a build.
 */

const APP = path.join(import.meta.dirname, "[locale]", "(school)");
const EVERY_DAY = [
  "page.tsx",
  "students/page.tsx",
  "students/new/page.tsx",
  "students/[studentId]/page.tsx",
  "attendance/page.tsx",
  "marks/page.tsx",
  "fees/page.tsx",
  "fees/collect/page.tsx",
  "fees/dues/page.tsx",
  "fees/accounts/[accountId]/page.tsx",
  "fees/receipts/[receiptId]/page.tsx",
  "fees/cheques/page.tsx",
  "fees/daily/page.tsx",
  "fees/approvals/page.tsx",
  "certificates/page.tsx",
  "certificates/[certificateId]/page.tsx",
  "students/[studentId]/certificates/new/page.tsx",
  "imports/page.tsx",
  "imports/[importId]/page.tsx",
  "messages/page.tsx",
  "tasks/page.tsx",
  "documents/page.tsx",
];

describe("the first load of everyday pages", () => {
  it.each(EVERY_DAY)("FR-SHW-061: %s does not bring the validation library", (page) => {
    const file = path.join(APP, page);
    expect(fs.existsSync(file), page).toBe(true);
    const by = importersOf([file, path.join(APP, "layout.tsx")], "src/lib/zod.ts");
    expect(by, "give the form a function: schema={(z) => z.object({ … })}").toEqual([]);
  });

  it("FR-SHW-060: no animation library (lib/motion.ts and CSS do what the screens need)", () => {
    const manifest = JSON.parse(fs.readFileSync(path.resolve("package.json"), "utf8")) as {
      dependencies: Record<string, string>;
    };
    expect(Object.keys(manifest.dependencies)).not.toContain("motion");
  });

  it("FR-SHW-062: the crash and not-found screens come with every page, without the router's link", () => {
    for (const screen of ["error.tsx", "not-found.tsx"]) {
      const file = path.join(import.meta.dirname, "[locale]", screen);
      expect(importersOf([file], "src/i18n/navigation.ts"), screen).toEqual([]);
    }
  });
});
