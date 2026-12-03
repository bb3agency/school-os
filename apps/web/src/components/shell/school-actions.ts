import type { IconName } from "@/components/ui/Icon";
import type { NavItem, NavSection } from "@/components/ui/SidebarNav";

/**
 * Command palette quick actions and the phone bottom bars for the school console
 * (docs/17 §5.2, §5.9). Every href is an existing page; every entry carries the permission
 * (and per-school feature) of that page, filtered with the SAME rule as the sidebar
 * (SchoolShell `allowed`). UX only: the API checks every call.
 */
export interface SchoolAction {
  id: string;
  /** Key under `ui.palette`. */
  labelKey:
    | "addStudent"
    | "newChangeRequest"
    | "uploadDocument"
    | "collectFee"
    | "takeAttendance"
    | "enterMarks"
    | "askSchool"
    | "inviteUser"
    | "studentList"
    | "addCircular";
  href: string;
  icon: IconName;
  permission: string | readonly string[];
  feature?: "fees" | "tally" | "messaging";
  /** Other words people type for it. */
  words?: string;
}

export const SCHOOL_ACTIONS: readonly SchoolAction[] = [
  {
    id: "add-student",
    labelKey: "addStudent",
    href: "/students/new",
    icon: "plus",
    permission: "student.create",
  },
  {
    id: "collect-fee",
    labelKey: "collectFee",
    href: "/fees/collect",
    icon: "receipt",
    permission: "fee.collect",
    feature: "fees",
  },
  {
    id: "take-attendance",
    labelKey: "takeAttendance",
    href: "/attendance",
    icon: "check",
    permission: "attendance.record",
  },
  {
    id: "enter-marks",
    labelKey: "enterMarks",
    href: "/marks",
    icon: "chart",
    // FT-02 (ADR-0060): subject teachers enter their own subjects' marks.
    permission: ["marks.record", "marks.subject.record"],
  },
  {
    id: "new-change-request",
    labelKey: "newChangeRequest",
    href: "/change-requests/new",
    icon: "clipboard",
    permission: "student.identity_change.request",
  },
  {
    id: "upload-document",
    labelKey: "uploadDocument",
    href: "/documents/new",
    icon: "upload",
    permission: "document.upload",
  },
  {
    id: "add-circular",
    labelKey: "addCircular",
    href: "/documents/new?type=circular",
    icon: "inbox",
    permission: "document.upload",
    words: "upload photo whatsapp deo meo letter",
  },
  { id: "ask", labelKey: "askSchool", href: "/ask", icon: "sparkles", permission: "kb.ask" },
  {
    id: "student-list",
    labelKey: "studentList",
    href: "/exports/new/student-list",
    icon: "file",
    permission: "student.export",
  },
  {
    id: "invite-user",
    labelKey: "inviteUser",
    href: "/settings/users/new",
    icon: "users",
    permission: "user.manage",
  },
];

/** A tab or page under another one that people ask for by its own name (FR-FIT-133). */
export interface SchoolPage {
  href: string;
  labelKey:
    | "holidays"
    | "tcRequests"
    | "dcb"
    | "ageing"
    | "feeRegisters"
    | "staffList"
    | "searchInside"
    | "myAccount";
  icon: IconName;
  words: string;
  permission?: string | readonly string[];
  feature?: "fees" | "tally" | "messaging";
}

export const SCHOOL_PAGES: readonly SchoolPage[] = [
  {
    href: "/settings/structure/calendar",
    labelKey: "holidays",
    icon: "calendar",
    words: "school calendar working days sankranti dasara",
    permission: "student.read_basic",
  },
  {
    href: "/certificates/tc-requests",
    labelKey: "tcRequests",
    icon: "clipboard",
    words: "transfer leaving asked waiting",
    permission: ["certificate.read", "certificate.issue", "certificate.approve"],
  },
  {
    href: "/fees/reports/dcb",
    labelKey: "dcb",
    icon: "chart",
    words: "demand collection balance class wise",
    permission: "finance.read",
    feature: "fees",
  },
  {
    href: "/fees/reports/ageing",
    labelKey: "ageing",
    icon: "chart",
    words: "old dues how long days overdue",
    permission: "finance.read",
    feature: "fees",
  },
  {
    href: "/fees/reports/registers",
    labelKey: "feeRegisters",
    icon: "chart",
    words: "concession register refund register cancelled receipts",
    permission: "finance.read",
    feature: "fees",
  },
  {
    href: "/settings/users/list",
    labelKey: "staffList",
    icon: "users",
    words: "many teachers bulk excel",
    permission: "user.manage",
  },
  {
    href: "/ask/search",
    labelKey: "searchInside",
    icon: "search",
    words: "text inside circular find word",
    permission: "document.read",
  },
  {
    href: "/account",
    labelKey: "myAccount",
    icon: "key",
    words: "change my password phone two step sign out email",
  },
];

/** Roles with a phone-first job and the destinations of their bottom bar (report §2). */
const BOTTOM_BARS: ReadonlyArray<{ roles: readonly string[]; hrefs: readonly string[] }> = [
  { roles: ["class_teacher", "teacher"], hrefs: ["/", "/attendance", "/marks", "/ask"] },
  { roles: ["principal", "owner"], hrefs: ["/", "/change-requests", "/ask", "/messages"] },
];

/**
 * The bottom bar for this person: the first matching role's destinations, keeping only the
 * pages their (already permission-filtered) sidebar shows. Fewer than two left: no bar.
 */
export function bottomBarFor(
  roles: readonly string[] | null | undefined,
  sections: readonly NavSection[],
): NavItem[] {
  const bar = BOTTOM_BARS.find((entry) => entry.roles.some((role) => roles?.includes(role)));
  if (!bar) return [];
  const items = sections.flatMap((section) => section.items);
  const picked = bar.hrefs
    .map((href) => items.find((item) => item.href === href))
    .filter((item): item is NavItem => item !== undefined)
    .map(({ href, label, icon, exact }) => ({
      href,
      label,
      ...(icon ? { icon } : {}),
      ...(exact ? { exact } : {}),
    }));
  return picked.length >= 2 ? picked : [];
}
