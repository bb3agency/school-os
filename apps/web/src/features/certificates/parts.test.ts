import { afterEach, describe, expect, it } from "vitest";
import { setSchoolDateFormat } from "@/lib/date-format";
import { inputText } from "./parts";
import type { CertificateTypeInfo } from "./types";

describe("inputText (FR-TEN-012, FR-UX-OFF-033)", () => {
  afterEach(() => setSchoolDateFormat(null));

  it("shows a requested date in the school's format, as every other date", () => {
    const types = [
      {
        key: "transfer",
        inputs: [{ key: "date_of_leaving", kind: "date", choices: [] }],
      },
    ] as unknown as CertificateTypeInfo[];
    setSchoolDateFormat("YYYY-MM-DD");
    expect(
      inputText(types, { certificate_type: "transfer" }, "date_of_leaving", "2027-03-31", "en"),
    ).toBe("2027-03-31");
  });
});
