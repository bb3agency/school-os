import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * FR-UI-083: the office screens read and show every date in the school's format and take every
 * file through the same field. A native date input shows the month first on a PC whose browser
 * is set to US English; a native file input says nothing about a file that cannot be sent.
 */
const OFFICE = [
  "academic-structure",
  "admissions",
  "apaar",
  "breaches",
  "certificates",
  "change-requests",
  "completeness",
  "compliance",
  "consents",
  "documents",
  "export-packs",
  "exports",
  "extraction",
  "findings",
  "fix-letters",
  "holds",
  "imports",
  // FR-DDA-328: the behaviour note's date is typed on the office PC too.
  "insights",
  "portal-calendar",
  "privacy",
  "readiness",
  "school-calendar",
  "staff",
  "students",
  "udise",
  "udise-followup",
];

function screens(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return screens(path);
    return /\.tsx$/.test(entry.name) && !/\.test\.tsx$/.test(entry.name) ? [path] : [];
  });
}

describe("office forms", () => {
  const files = OFFICE.flatMap((name) => screens(join(__dirname, name)));

  it("FR-UI-083: no office screen has a native date or file input", () => {
    expect(files.length).toBeGreaterThan(60);
    const native = files.filter((path) => /type="(date|file)"/.test(readFileSync(path, "utf8")));
    expect(native).toEqual([]);
  });
});
