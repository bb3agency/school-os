"use client";

import { useTranslations } from "next-intl";
import { formatDate } from "@/lib/format";
import { aadhaarDisplay } from "./aadhaar";
import type { Attribute } from "./types";

type Loose = ((key: string) => string) & { has: (key: string) => boolean };

/**
 * A stored value for display: ISO dates in the school's format, known codes (gender…) in words.
 * In a file of its own so that the findings screens use it without the student pages' texts.
 */
export function useValueFormatter() {
  const t = useTranslations("students.enumValues") as unknown as Loose;
  return (value: string | null | undefined, attribute: Attribute | undefined): string | null => {
    if (value === null || value === undefined || value === "") return null;
    // Aadhaar is only ever shown as XXXX XXXX 1234 (ADR-0007, invariant 4).
    if (attribute?.data_type === "digits4") return aadhaarDisplay(value);
    if (attribute?.data_type === "date") return formatDate(value) ?? value;
    if (attribute?.data_type === "enum" && t.has(value)) return t(value);
    return value;
  };
}
