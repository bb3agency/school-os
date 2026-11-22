"use client";

import { useTranslations } from "next-intl";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { relayState, type RelayRoute, type RelayState } from "./data";

const STATE_PILL: Record<RelayState, PillVariant> = {
  off: "tag",
  waiting: "progress",
  stale: "negative",
  on: "done",
};

/**
 * The relay's state as a chip: on the WhatsApp relay screen and on the deployment page
 * (FR-DED-023, FR-PLT-116). Text always names the state; colour only supports it.
 */
export function RelayStatePill({
  row,
}: {
  row: Pick<RelayRoute, "enabled" | "stale" | "last_pull_at">;
}) {
  const t = useTranslations("platform.whatsappRelay.states");
  const state = relayState(row);
  return (
    <Pill
      variant={STATE_PILL[state]}
      size="sm"
      {...(state === "stale" ? { icon: "alert" as const } : {})}
    >
      {t(state)}
    </Pill>
  );
}
