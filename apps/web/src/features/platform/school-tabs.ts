/** School detail tabs (docs/16 §5.3). Shared by the server page and the client screen. */
export const SCHOOL_TABS = [
  "overview",
  "subscription",
  "invoices",
  "usage",
  "deployment",
  "flags",
  "tickets",
  "owners",
] as const;
export type SchoolTab = (typeof SCHOOL_TABS)[number];

/** What a tab's own calls need; the others work with `platform.tenants.read`. */
export const SCHOOL_TAB_PERMISSION: Partial<Record<SchoolTab, string>> = {
  deployment: "platform.fleet.read",
  flags: "platform.flags.read",
  tickets: "platform.support.read",
  owners: "platform.identity.recover",
};

export function parseSchoolTab(value: string | string[] | undefined): SchoolTab {
  const candidate = Array.isArray(value) ? value[0] : value;
  return (SCHOOL_TABS as readonly string[]).includes(candidate ?? "")
    ? (candidate as SchoolTab)
    : "overview";
}
