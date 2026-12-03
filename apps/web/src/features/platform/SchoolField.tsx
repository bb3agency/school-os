"use client";

import type { TenantSummary } from "@schoolos/api-client";
import { useMemo } from "react";
import { Combobox } from "@/components/form/Combobox";

/**
 * Choosing one school (FR-UI-076): typed by name or short code, because the list grows with
 * every sale and a native select of 150 long names is searched by its first letter only. It
 * submits the school's id under `name`, as the select did, so forms and GET filters are the same.
 */
export function SchoolField({
  name,
  label,
  schools,
  placeholder,
  defaultValue = "",
  error,
  hint,
  className,
}: {
  name: string;
  label: string;
  schools: readonly Pick<TenantSummary, "tenant_id" | "school_name" | "code">[];
  /** What an empty box means ("All"). */
  placeholder?: string;
  defaultValue?: string;
  error?: string | undefined;
  hint?: string;
  className?: string;
}) {
  const options = useMemo(
    () =>
      schools.map((school) => ({
        value: school.tenant_id,
        label: school.school_name,
        description: school.code,
      })),
    [schools],
  );
  return (
    <Combobox
      name={name}
      label={label}
      options={options}
      defaultValue={defaultValue}
      error={error}
      {...(placeholder ? { placeholder } : {})}
      {...(hint ? { hint } : {})}
      className={className}
    />
  );
}
