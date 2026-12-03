"use client";

import type { ReactNode } from "react";
import { SelectField } from "@/components/ui/Select";
import { Combobox } from "./Combobox";

/** Up to this many options the native list is quicker, above all on a phone. */
export const SELECT_UP_TO = 12;

/**
 * One choice from the school's own list whose length differs from school to school: staff,
 * sections, documents. A small school gets the native select, a school with 60 teachers a box to
 * type the name in (`Combobox`). Both submit the option's value under `name`, "" for none.
 *
 *   <PickField name="owner_membership_id" label={t("owner")} empty={t("chooseOwner")}
 *     options={staff} error={errors.owner_membership_id} />
 *
 * A list that is always short is a `SelectField`; one that is always long, or searched on the
 * server, a `Combobox`.
 */
export function PickField({
  label,
  options,
  empty,
  name,
  id,
  value,
  defaultValue,
  onValueChange,
  hint,
  error,
  disabled = false,
  className,
}: {
  label: string;
  options: readonly { value: string; label: string }[];
  /** What nothing chosen reads ("Choose a person", "Nobody"). It can be chosen again. */
  empty: string;
  name?: string;
  id?: string;
  value?: string;
  defaultValue?: string;
  onValueChange?: (value: string) => void;
  hint?: ReactNode;
  error?: ReactNode;
  disabled?: boolean;
  className?: string;
}) {
  const common = {
    label,
    hint,
    error,
    disabled,
    ...(id ? { id } : {}),
    ...(name ? { name } : {}),
    ...(className ? { className } : {}),
  };
  if (options.length > SELECT_UP_TO) {
    return (
      <Combobox
        {...common}
        options={options}
        placeholder={empty}
        {...(value !== undefined ? { value } : {})}
        {...(defaultValue !== undefined ? { defaultValue } : {})}
        {...(onValueChange ? { onValueChange: (next: string) => onValueChange(next) } : {})}
      />
    );
  }
  return (
    <SelectField
      {...common}
      {...(value !== undefined ? { value } : { defaultValue: defaultValue ?? "" })}
      {...(onValueChange
        ? { onChange: (event: { target: { value: string } }) => onValueChange(event.target.value) }
        : {})}
      options={[{ value: "", label: empty }, ...options]}
    />
  );
}
