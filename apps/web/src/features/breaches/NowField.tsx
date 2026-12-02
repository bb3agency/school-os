"use client";

import { useState, type ComponentProps } from "react";
import { TextField } from "@/components/ui/Input";
import { istLocalInput } from "./schema";

/**
 * A date and time (IST) up to now, "now" being when the field appears: dialog bodies mount when
 * the dialog opens. Taken from the page, it was the time the page was opened, hours ago, and a
 * CERT-In report was prefilled (and limited) to that.
 */
export function NowField({
  prefill = true,
  ...props
}: Omit<ComponentProps<typeof TextField>, "type" | "max" | "defaultValue"> & {
  /** Start with the current time (default); false leaves the field empty. */
  prefill?: boolean;
}) {
  const [now] = useState(() => istLocalInput());
  return (
    <TextField
      type="datetime-local"
      max={now}
      {...(prefill ? { defaultValue: now } : {})}
      {...props}
    />
  );
}
