"use client";

import { createContext, useContext } from "react";
import type { IconName } from "@/components/ui/Icon";

/** A page of the console this person may open (already filtered by permission and feature). */
export interface ReachablePage {
  href: string;
  label: string;
  /** The group it stands in ("Fees"). */
  hint?: string;
  words?: string;
  icon?: IconName;
}

/** The pages the menu and the search offer, for screens that point elsewhere (Ask, FR-FIT-134). */
export const ShellPages = createContext<readonly ReachablePage[]>([]);

export function useShellPages(): readonly ReachablePage[] {
  return useContext(ShellPages);
}
