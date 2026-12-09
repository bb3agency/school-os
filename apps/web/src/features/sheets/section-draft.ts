"use client";

import { useCallback, useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { useUnsavedChangesWarning } from "./unsaved";

/**
 * A list that is filled in for one section at a time and saved by a button (board candidates, the
 * second exam, Class XI and XII subjects; FR-QA5-063). Leaving the page or choosing another section
 * asks first while something is not saved: the choices of a whole class are only on the screen.
 */
export function useSectionDraft(): {
  /** Give it to the list: whether it holds changes that are not saved yet. */
  onDirty: (dirty: boolean) => void;
  /** Do `change` (another section), after asking when changes would be lost. */
  leave: (change: () => void) => void;
} {
  const t = useTranslations("entryRecovery");
  const [dirty, setDirty] = useState(false);
  const onDirty = useCallback((value: boolean) => setDirty(value), []);
  useUnsavedChangesWarning(dirty, t("leaveWarning"));
  return {
    onDirty,
    leave: (change) => {
      if (!dirty || window.confirm(t("switchWarning"))) change();
    },
  };
}

/** Tell the page whether the list is unsaved, and that it is gone when it closes. */
export function useReportDirty(dirty: boolean, onDirty: (dirty: boolean) => void): void {
  useEffect(() => {
    onDirty(dirty);
    return () => onDirty(false);
  }, [dirty, onDirty]);
}
