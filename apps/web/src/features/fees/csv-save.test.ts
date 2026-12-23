/**
 * Excel reads a CSV as UTF-8 only when the file starts with a byte-order mark. The API sends one,
 * but reading a response as text drops it, so the saved file must get it back (FR-DDA-438).
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { saveText } from "./data";

afterEach(() => vi.restoreAllMocks());

/** The bytes of the file `saveText` hands to the browser. */
async function saved(text: string, type?: string): Promise<number[]> {
  let blob: Blob | undefined;
  URL.createObjectURL = vi.fn((value: Blob) => {
    blob = value;
    return "blob:test";
  });
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
  saveText("day-book.csv", text, type);
  const buffer = await new Promise<ArrayBuffer>((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as ArrayBuffer);
    reader.readAsArrayBuffer(blob as Blob);
  });
  return [...new Uint8Array(buffer)];
}

describe("FR-DDA-438: a saved CSV opens in Excel with names as typed", () => {
  it("FR-DDA-438: the byte-order mark the API sent is in the saved file, once", async () => {
    // What `parseAs: "text"` gives: the mark the API sent is gone.
    const text = await new Response("\uFEFFname\r\nSai \u2013 A\r\n").text();
    const bytes = await saved(text);
    expect(bytes.slice(0, 3)).toEqual([0xef, 0xbb, 0xbf]);
    expect(bytes.slice(3, 7)).toEqual([...new TextEncoder().encode("name")]);
    expect((await saved("\uFEFFname\r\n")).slice(3, 6)).not.toEqual([0xef, 0xbb, 0xbf]);
  });

  it("FR-DDA-438: an XML file for Tally is saved as it is", async () => {
    const bytes = await saved("<ENVELOPE/>", "application/xml;charset=utf-8");
    expect(bytes[0]).toBe("<".charCodeAt(0));
  });
});
