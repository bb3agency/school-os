// @vitest-environment node
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

/**
 * FR-UI-065: punctuation has the weight of the letters around it, on every screen and on paper.
 * The PP Mori files hold complete marks at every weight; their stylistic set "ss01" replaces
 * + ? ' ( ) - @ % / and the quotes with hairlines. The body once switched it on for Inter, whose
 * "ss01" means something else, and "UDISE+" looked broken everywhere. Nothing may switch font
 * features on again: tabular figures come from `font-variant-numeric` and SOS Figures.
 */
const src = resolve(dirname(fileURLToPath(import.meta.url)), "..");

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? files(path) : [path];
  });
}

const sources = files(src).filter(
  (file) => /\.(css|tsx?)$/.test(file) && !/\.test\.tsx?$/.test(file),
);
const withoutComments = (file: string) =>
  readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

describe("punctuation in PP Mori (FR-UI-065)", () => {
  it("no stylesheet or class switches font features on", () => {
    expect(sources.length).toBeGreaterThan(300);
    const found = sources.filter((file) =>
      /font-feature-settings|fontFeatureSettings|font-variant-alternates|font-features-/.test(
        withoutComments(file),
      ),
    );
    expect(found.map((file) => relative(src, file))).toEqual([]);
  });

  it("no second font stands in for the marks: one definition, nothing more to download", () => {
    const css = sources.filter((file) => file.endsWith(".css")).map(withoutComments);
    expect(css.join("\n")).not.toContain("SOS Marks");
  });
});
