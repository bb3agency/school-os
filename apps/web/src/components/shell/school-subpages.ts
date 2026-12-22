/**
 * Pages below a menu entry that need a permission of their own, or the entry's, to show anything
 * (FR-SHW-001). `reads` names the API calls the page opens with; nav-access.test.ts checks for
 * every role that the page is closed exactly to those the API would refuse. A page that has its
 * own words for people who may not use it ("You can't add students") does not belong here.
 */
export interface SchoolSubpage {
  href: string;
  permission: string | readonly string[];
  reads: readonly string[];
}

export const SCHOOL_SUBPAGES: readonly SchoolSubpage[] = [
  {
    href: "/attendance-eligibility/condonations",
    permission: "attendance_eligibility.read",
    reads: ["GET /api/v1/attendance-condonations"],
  },
  {
    href: "/attendance-eligibility/letters",
    permission: "attendance_eligibility.read",
    reads: ["GET /api/v1/attendance-letters"],
  },
  {
    href: "/exam-schedule/rooms",
    permission: "exam.schedule.read",
    reads: ["GET /api/v1/exam-rooms"],
  },
];
