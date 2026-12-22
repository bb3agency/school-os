import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { IdleWarning, SessionControls } from "@/components/session/SessionControls";
import { Icon } from "@/components/ui/Icon";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";
import type { NavItem, NavSection } from "@/components/ui/SidebarNav";
import { AskRecents } from "@/features/ask/AskRecents";
import { Link } from "@/i18n/navigation";
import type { SessionKind } from "@/lib/bff/session-client";
import { AppShell } from "./AppShell";
import { dailyPagesFor } from "./daily-menu";
import { NAV_WORDS } from "./nav-words";
import { SCHOOL_ACTIONS, SCHOOL_PAGES, bottomBarFor } from "./school-actions";
import { SCHOOL_SUBPAGES } from "./school-subpages";

export interface SchoolNavItem extends NavItem {
  /** Effective permission (or any of several) needed to see the item (UX only: the API checks every call). */
  permission?: string | readonly string[];
  /** A per-school feature the item belongs to: shown only while it is on for the school. */
  feature?: keyof SchoolFeatures;
  /**
   * Where the entry opens, by permission, tried in order (e.g. a counts-only holder opens the
   * reports page of the same area); none held: `href`.
   */
  landing?: ReadonlyArray<{ permission: string | readonly string[]; href: string }>;
  /** Who may open the page without finding it in the menu (it has a read-only view for them). */
  readers?: readonly string[];
}

/** Per-school features switched on by SchoolOS (UX only: their API routes answer 404 while off). */
export interface SchoolFeatures {
  /** M6 Tally connector (`tally.connector.enabled`, ADR-0032 Proposed). */
  tally?: boolean;
  /** R2-1C WhatsApp messages (ADR-0043): shared tier with SOS_MESSAGING_ENABLED only. */
  messaging?: boolean;
  /** R2-1B fee ledger and receipts (`fees.enabled` plus the school's own switch, FR-FEE-001). */
  fees?: boolean;
  /** R3-1C CBSE Appendix IX disclosure (ADR-0051): schools whose boards include CBSE only. */
  disclosure?: boolean;
  /** ADR-0061 admissions desk: the school's own switch `admissions_enabled` (default off). */
  admissions?: boolean;
  /** ADR-0066 holistic progress cards: the school's own switch `hpc_enabled` (default off). */
  hpc?: boolean;
  /** ADR-0067 staff register: the school's own switch `staff_register_enabled` (default off). */
  staff?: boolean;
  /** ADR-0071 CBSE Classes XI and XII: Class XI or XII of the school follows CBSE. */
  senior?: boolean;
}

export interface SchoolNavSection {
  id: string;
  items: SchoolNavItem[];
}

/** Who is signed in, for the account area at the foot of the sidebar. */
export interface ShellAccount {
  kind: SessionKind;
  displayName?: string | null;
  /** Role keys from GET /me; system roles are shown by name, others are left out. */
  roles?: readonly string[] | null;
}

/** The lists behind these pages are open to everyone who reads students; only changing is not. */
const LIST_READERS = ["student.read_basic"];

/** `t` from `useTranslations()` (the labels of the menu). */
export type NavTranslate = ReturnType<typeof useTranslations<never>>;

/**
 * The school sidebar, every entry with the permission (any of several) and per-school feature
 * it needs. Each entry's permission matches what the API asks of its landing page's calls; the
 * vitest suite nav-access.test.ts checks it for every system role against
 * route-permissions.json (generated from the API, FR-UX-NAV-001).
 */
export function schoolNavGroups(t: NavTranslate): SchoolNavSection[] {
  const groups: SchoolNavSection[] = [
    {
      id: "overview",
      items: [
        { href: "/", label: t("school.nav.home"), exact: true, icon: "home" },
        // FA-05 (FR-BRF-001): the weekly management brief, owner and principal only.
        { href: "/brief", label: t("brief.nav"), permission: "brief.read", icon: "chart" },
        {
          // FA-11 school side (FR-ONB-001): the go-live checklist for those who set the school up.
          href: "/go-live",
          label: t("goLive.nav"),
          permission: "tenant.structure.manage",
          icon: "checkCircle",
        },
        {
          // FT-13 (FR-EW-026): early-warning follow-up counts for management, no names.
          href: "/follow-up-counts",
          label: t("followUpCounts.nav"),
          permission: "insights.counts_read",
          icon: "flag",
        },
      ],
    },
    {
      id: "records",
      items: [
        {
          href: "/students",
          label: t("students.nav"),
          permission: "student.read_basic",
          icon: "users",
        },
        {
          // ADR-0061 (FR-ENQ-002): the admissions desk, while the school's switch is on. A
          // counts-only holder (the owner, admissions.reports) opens the reports (F13, D99).
          href: "/admissions",
          label: t("admissions.nav"),
          permission: ["admissions.read", "admissions.reports"],
          landing: [
            { permission: "admissions.read", href: "/admissions" },
            { permission: "admissions.reports", href: "/admissions/reports" },
          ],
          feature: "admissions",
          icon: "clipboard",
        },
        {
          // ADR-0061 (FR-ENQ-001): where the school's settings holder turns the desk on.
          href: "/admissions/settings",
          label: t("admissions.navSettings"),
          permission: "tenant.settings.manage",
          icon: "settings",
        },
        {
          // R3-1B (ADR-0049, US-2603): families' answers on the school's optional purposes.
          href: "/consents",
          label: t("consents.nav"),
          permission: ["consent.read", "consent.record"],
          icon: "checkCircle",
        },
        { href: "/imports", label: t("imports.nav"), permission: "import.run", icon: "upload" },
        {
          href: "/register-photos",
          label: t("extraction.nav"),
          permission: "import.run",
          icon: "camera",
        },
        {
          href: "/documents",
          label: t("documents.nav"),
          permission: "document.read",
          icon: "folder",
        },
        {
          // US-1101..US-1107: certificates and their register.
          href: "/certificates",
          label: t("certificates.nav"),
          permission: ["certificate.read", "certificate.issue", "certificate.approve"],
          icon: "receipt",
        },
        {
          // US-1106, FR-REG-001..004: register print views.
          href: "/registers",
          label: t("certificates.registers.nav"),
          permission: "register.read",
          icon: "clipboard",
        },
      ],
    },
    {
      // M5 (US-1701..US-1709): attendance, marks and early-warning flags.
      id: "classroom",
      items: [
        {
          href: "/attendance",
          label: t("attendance.nav"),
          permission: "attendance.read",
          icon: "check",
        },
        {
          href: "/marks",
          label: t("marks.nav"),
          // The marks grid needs a read permission (GET .../marks); exam.manage sets up exams.
          permission: ["marks.read", "exam.manage", "marks.subject.read"],
          icon: "chart",
        },
        {
          // FT-14 (FR-ATT-024): attendance and marks entry completeness per section.
          href: "/completeness",
          label: t("completeness.nav"),
          permission: "completeness.read",
          icon: "clipboard",
        },
        {
          // FT-03 / FT-04 (D89): results, remarks and printed report cards.
          href: "/report-cards",
          label: t("reportCards.nav"),
          // Every tab hangs off GET /sections/{id}/results (report_card.read or marks.read).
          permission: ["report_card.read", "marks.read"],
          icon: "file",
        },
        {
          // ADR-0066 (FR-HPC-039): holistic progress cards, while the school's switch is on.
          href: "/hpc",
          label: t("hpc.nav"),
          // hpc.setup alone has no class progress to show: it opens the setup (below).
          permission: ["hpc.read", "hpc.record", "hpc.generate", "hpc.approve"],
          feature: "hpc",
          icon: "file",
        },
        {
          // ADR-0066 (FR-HPC-031): where the school's settings holder turns progress cards on
          // and the exam coordinator (hpc.setup) picks each class's stage format.
          href: "/hpc/setup",
          label: t("hpc.navSetup"),
          permission: ["tenant.settings.manage", "hpc.setup"],
          readers: ["hpc.read", "hpc.record", "hpc.generate", "hpc.approve"],
          icon: "settings",
        },
        {
          // ADR-0067 (FR-STF-039): the staff register, while the school's switch is on.
          href: "/staff-register",
          label: t("staffRegister.nav"),
          // GET /staff-register needs staff.read (staff.safety.read alone has no list).
          permission: "staff.read",
          feature: "staff",
          icon: "users",
        },
        {
          // FR-STF-001 (lead decision D103): where the school's settings holder turns the staff
          // register on or off (the register's own entry shows only while it is on).
          href: "/staff-register/settings",
          label: t("staffRegister.navSettings"),
          permission: "tenant.settings.manage",
          icon: "settings",
        },
        {
          // Wave F7 (FR-PTM-030): parent-teacher meetings, slots, who came and the PTM pack.
          href: "/ptm",
          label: t("ptm.nav"),
          permission: "ptm.read",
          icon: "calendar",
        },
        {
          // FT-08 (FR-YRE-019): year-end results and the UDISE+ progression sheet.
          href: "/year-end",
          label: t("yearEnd.nav"),
          permission: "year_result.read",
          icon: "clipboard",
        },
        {
          // Wave F10 (ADR-0074): the internal exam schedule, seating plans and hall tickets.
          href: "/exam-schedule",
          label: t("examSchedule.nav"),
          permission: "exam.schedule.read",
          icon: "calendar",
        },
        {
          // FT-07 (FR-ATT-060): CBSE attendance eligibility and the condonation register.
          href: "/attendance-eligibility",
          label: t("attendanceEligibility.nav"),
          permission: "attendance_eligibility.read",
          icon: "calendar",
        },
        { href: "/flags", label: t("insights.nav"), permission: "insights.read", icon: "flag" },
      ],
    },
    {
      id: "checks",
      items: [
        {
          href: "/findings",
          label: t("findings.nav"),
          permission: "dq.findings.read",
          icon: "shieldCheck",
        },
        {
          // US-504..US-506 (ADR-0040): board and portal readiness (AP SSC 2027, APAAR).
          href: "/findings/readiness",
          label: t("readiness.nav"),
          permission: "dq.readiness.read",
          icon: "checkCircle",
        },
        {
          // FO-10 (FR-STU-026..029): board candidate medium, languages, subjects, photo tick.
          href: "/students/board-candidates",
          label: t("boardCandidates.nav"),
          permission: ["student.update_nonidentity", "dq.readiness.read"],
          readers: LIST_READERS,
          icon: "clipboard",
        },
        {
          // ADR-0071 (FR-SNR-018): Class XI and XII streams and subjects in order (CBSE).
          href: "/students/senior-subjects",
          feature: "senior",
          label: t("seniorSecondary.nav.subjects"),
          permission: ["student.update_nonidentity", "dq.readiness.read"],
          readers: LIST_READERS,
          icon: "clipboard",
        },
        {
          // ADR-0071 (FR-SNR-031): the Class XI registration and Class XII LOC pre-check.
          href: "/students/senior-precheck",
          feature: "senior",
          label: t("seniorSecondary.nav.precheck"),
          permission: ["student.update_nonidentity", "dq.readiness.read"],
          readers: LIST_READERS,
          icon: "checkCircle",
        },
        {
          // ADR-0071 (FR-SNR-012): the school's Class XI and XII streams.
          href: "/students/senior-streams",
          feature: "senior",
          label: t("seniorSecondary.nav.streams"),
          permission: "tenant.structure.manage",
          readers: LIST_READERS,
          icon: "settings",
        },
        {
          // FT-10 (FR-EXP-031..040): board internal-assessment pre-check and check sheets.
          href: "/marks/board-marks",
          label: t("boardMarks.nav"),
          permission: "dq.findings.read",
          icon: "checkCircle",
        },
        {
          // FT-10 (FR-EXP-041..047): CBSE Class X second (May) board exam list.
          href: "/marks/second-exam",
          label: t("boardMarks.second.nav"),
          permission: ["student.update_nonidentity", "export.board"],
          readers: LIST_READERS,
          icon: "clipboard",
        },
        {
          // FO-03 (FR-UDI-031..040): what to repeat in UDISE+ after a TC, a leaver, an
          // admission or a promotion.
          href: "/findings/udise-todo",
          label: t("udiseTodo.nav"),
          permission: "dq.readiness.read",
          icon: "checkCircle",
        },
        {
          // R3-1D (US-3101, ADR-0053): portal and board windows with reminders to staff.
          href: "/findings/calendar",
          label: t("portalCalendar.nav"),
          permission: "dq.readiness.read",
          icon: "calendar",
        },
        {
          // FO-02 (FR-UDI-001..008): UDISE+ correction requests to the MEO office.
          href: "/findings/udise-corrections",
          label: t("udise.nav"),
          permission: "dq.readiness.manage",
          icon: "file",
        },
        {
          // FA-08 (FR-DQ-049..060): fix-owner letters to parents and the board office.
          href: "/findings/fix-letters",
          label: t("fixLetters.nav"),
          permission: "dq.readiness.manage",
          icon: "file",
        },
        {
          href: "/change-requests",
          label: t("changeRequests.nav"),
          permission: ["student.identity_change.request", "student.identity_change.approve"],
          icon: "clipboard",
        },
        {
          // ADR-0039, US-1901..US-1903: parents' APAAR consent decisions and forms. The lists
          // need apaar.consent.read (GET /apaar/consents); recording happens from them.
          href: "/apaar",
          label: t("apaar.nav"),
          permission: "apaar.consent.read",
          icon: "check",
        },
        {
          href: "/exports",
          label: t("exports.nav"),
          permission: ["export.board", "export.portal", "student.export", "export.read_all"],
          // The files a person made themselves (a consent list, an attendance register).
          readers: [
            "dq.readiness.read",
            "apaar.consent.read",
            "apaar.consent.record",
            "consent.read",
            "consent.record",
            "attendance.read",
          ],
          icon: "file",
        },
        {
          // FO-06 (FR-EXP-009..019): enrolment statistics in the UDISE+ table shapes.
          href: "/exports/enrolment-statistics",
          label: t("enrolmentStats.nav"),
          permission: "export.portal",
          icon: "file",
        },
        {
          // FO-11 (FR-EXP-020..028): scheme verification attendance lists and certificates.
          href: "/exports/scheme-packs",
          label: t("schemePacks.nav"),
          permission: ["attendance.read", "certificate.issue"],
          icon: "file",
        },
      ],
    },
    {
      // R3 privacy duties (docs/17 §5.10): requests, complaints and notices (R3-1A, ADR-0048),
      // the breach register and consent purposes (R3-1B, ADR-0049/0050). One section: the
      // sidebar keys sections by id.
      id: "privacy",
      items: [
        {
          href: "/privacy/requests",
          label: t("privacy.nav.requests"),
          permission: "privacy.read",
          icon: "shieldCheck",
        },
        {
          href: "/privacy/notices",
          label: t("privacy.nav.notices"),
          permission: "privacy.read",
          icon: "file",
        },
        {
          // FC-03: DPDP readiness checklist (not legal advice).
          href: "/privacy/readiness",
          label: t("privacy.nav.readiness"),
          permission: "privacy.read",
          icon: "checkCircle",
        },
        {
          href: "/privacy/breaches",
          label: t("breaches.nav"),
          permission: "privacy.breach.read",
          icon: "alert",
        },
        {
          // FC-12 legal holds (ADR-0059): owner and principal only.
          href: "/privacy/holds",
          label: t("holds.nav"),
          permission: "privacy.hold.manage",
          icon: "lock",
        },
        {
          href: "/settings/consent-purposes",
          label: t("consents.purposes.nav"),
          permission: "tenant.settings.manage",
          readers: ["consent.read", "consent.record"],
          icon: "checkCircle",
        },
      ],
    },
    {
      id: "ask",
      items: [
        {
          href: "/ask",
          label: t("ask.nav"),
          permission: "kb.ask",
          icon: "sparkles",
          // FR-KB-012: New chat, recent chats, All chats and Memory, while an Ask page is open.
          sub: <AskRecents />,
          subActivePattern: "^/ask/(c/[^/]+|history|memory)/?$",
        },
      ],
    },
    {
      // M4 (US-1601..US-1606): circulars read with AI, the tasks they become, parent notices.
      id: "work",
      items: [
        { href: "/tasks", label: t("tasks.nav"), permission: "task.read", icon: "calendar" },
        {
          href: "/circulars",
          label: t("circulars.nav"),
          permission: "document.read",
          icon: "inbox",
        },
        {
          href: "/notices",
          label: t("notices.nav"),
          permission: "notice.draft",
          icon: "megaphone",
        },
        {
          // R2-1C (US-2208): WhatsApp message history and delivery log.
          href: "/messages",
          label: t("messaging.nav.messages"),
          permission: "message.read",
          feature: "messaging",
          icon: "inbox",
        },
        {
          // M6 (US-1804, FR-TALLY-007): fee dues synced from Tally; behind the school's flag.
          href: "/fees",
          label: t("tally.nav.dues"),
          permission: "finance.read",
          feature: "tally",
          icon: "chart",
        },
      ],
    },
    {
      // R2-1B (ADR-0042; docs/17 §5.8): fee counter, receipts, approvals, reports and setup.
      id: "fees",
      items: [
        {
          href: "/fees/collect",
          label: t("fees.nav.collect"),
          permission: "fee.collect",
          feature: "fees",
          icon: "receipt",
        },
        {
          href: "/fees/receipts",
          label: t("fees.nav.receipts"),
          permission: ["fee.collect", "finance.read"],
          feature: "fees",
          icon: "file",
          activePattern: "^/fees/(receipts|accounts)(/.*)?$",
        },
        {
          // FM-06 (FR-FEE-055): tuition fee certificates for income tax.
          href: "/fees/tax-certificates",
          label: t("fees.nav.taxCertificates"),
          permission: ["fee.collect", "finance.read"],
          feature: "fees",
          icon: "file",
        },
        {
          href: "/fees/approvals",
          label: t("fees.nav.approvals"),
          permission: [
            "fee.concession.approve",
            "fee.receipt.cancel",
            "fee.refund.approve",
            "fee.concession.request",
            "fee.refund.request",
            "fee.manage",
            "fee.collect",
            "finance.read",
          ],
          feature: "fees",
          icon: "check",
        },
        {
          href: "/fees/daily",
          label: t("fees.nav.daily"),
          permission: "finance.read",
          feature: "fees",
          icon: "calendar",
        },
        {
          href: "/fees/dues",
          label: t("fees.nav.dues"),
          permission: "finance.read",
          feature: "fees",
          icon: "chart",
        },
        {
          // FM-09 (FR-FEE-265): promises to pay that are due or broken (fee follow-up log).
          href: "/fees/promises",
          label: t("fees.nav.promises"),
          permission: "finance.read",
          feature: "fees",
          icon: "calendar",
        },
        {
          // FM-02 (FR-FEE-095): add-on fees; a transport in-charge reads who is on them.
          href: "/fees/addons",
          label: t("fees.nav.addons"),
          permission: ["fee.addon.read", "finance.read", "fee.manage"],
          feature: "fees",
          icon: "layers",
        },
        {
          // FR-FEE-143..159 (D89): fees due before an exam and the polite reminder wave.
          href: "/fees/before-exams",
          label: t("fees.nav.beforeExams"),
          permission: "finance.read",
          feature: "fees",
          icon: "calendar",
        },
        {
          // FM-01 (FR-FEE-038): students who left with fees still open.
          href: "/fees/left-with-dues",
          label: t("fees.nav.leftWithDues"),
          permission: "finance.read",
          feature: "fees",
          icon: "chart",
        },
        {
          // FM-04 (FR-FEE-061..074): period, DCB, registers, ageing and the year-end pack.
          href: "/fees/reports/collections",
          label: t("fees.nav.reports"),
          permission: "finance.read",
          feature: "fees",
          icon: "chart",
          activePattern: "^/fees/reports(/|$)",
        },
        {
          // R2-2E (US-2109): bank statements, UPI confirmations and exceptions.
          href: "/fees/reconcile",
          label: t("fees.nav.reconcile"),
          permission: "fee.reconcile",
          feature: "fees",
          icon: "refresh",
          activePattern: "^/fees/reconcile/?$",
        },
        {
          // ADR-0063 (FR-FEE-160..179): settlements of fee financing partners.
          href: "/fees/financing",
          label: t("fees.nav.financing"),
          permission: ["fee.collect", "fee.manage", "fee.reconcile", "finance.read"],
          feature: "fees",
          icon: "layers",
        },
        {
          // FM-11 (FR-FEE-200..220): sponsors and scheme payers.
          href: "/fees/sponsors",
          label: t("fees.nav.sponsors"),
          permission: [
            "finance.read",
            "fee.manage",
            "fee.collect",
            "fee.concession.request",
            "fee.concession.approve",
          ],
          feature: "fees",
          icon: "users",
        },
        {
          // FR-FEE-226..245: sibling concessions suggested by the school's rule.
          href: "/fees/siblings",
          label: t("fees.nav.siblings"),
          permission: [
            "fee.manage",
            "fee.concession.request",
            "fee.concession.approve",
            "finance.read",
          ],
          feature: "fees",
          icon: "users",
        },
        {
          // FM-08 (FR-FEE-131..141): cheques received, deposited, cleared or returned.
          href: "/fees/cheques",
          label: t("fees.nav.cheques"),
          permission: ["fee.collect", "fee.reconcile"],
          feature: "fees",
          icon: "file",
        },
        {
          // ADR-0064 (FR-FEE-180..199): UPI Autopay switches and mandates.
          href: "/fees/autopay",
          label: t("fees.nav.autopay"),
          permission: ["fee.collect", "fee.manage", "finance.read"],
          feature: "fees",
          icon: "calendar",
        },
        {
          // R2-2D (US-2111, FR-PAY-010): online payment exceptions and the daily check.
          href: "/fees/reconcile/online",
          label: t("payments.nav.reconcile"),
          permission: ["fee.reconcile", "finance.read"],
          feature: "fees",
          icon: "check",
        },
        {
          href: "/fees/setup",
          label: t("fees.nav.setup"),
          permission: ["fee.manage", "finance.read"],
          feature: "fees",
          icon: "layers",
        },
      ],
    },
    {
      id: "admin",
      items: [
        { href: "/settings/school", label: t("schoolSettings.nav"), icon: "building" },
        {
          // GET /academic-years, /classes and /sections need student.read_basic.
          href: "/settings/structure",
          label: t("school.nav.structure"),
          permission: "student.read_basic",
          icon: "layers",
        },
        {
          // FR-TEN-011, US-202 AC2: year-end promotion, under the structure it changes.
          href: "/settings/structure/promotions",
          label: t("school.nav.promotions"),
          permission: "tenant.structure.manage",
          nested: true,
          activePattern: "^/settings/structure/years/[^/]+/promotions/?$",
        },
        {
          // FT-02 (FR-MRK-026..029, 036): each class's subjects; old subject names in marks.
          href: "/settings/structure/subjects",
          label: t("school.nav.subjects"),
          permission: ["tenant.structure.manage", "exam.manage", "subject.allocate"],
          readers: LIST_READERS,
          nested: true,
        },
        {
          // FT-02 (ADR-0060; FR-MRK-030, 031): who enters the marks of each subject.
          href: "/settings/structure/subject-teachers",
          label: t("school.nav.subjectTeachers"),
          permission: "subject.allocate",
          nested: true,
        },
        {
          href: "/settings/users",
          label: t("school.nav.users"),
          permission: "user.manage",
          icon: "users",
        },
        {
          href: "/settings/billing",
          label: t("school.nav.billing"),
          permission: "tenant.billing.read",
          icon: "creditCard",
        },
        {
          // FR-ADM-002: how long working data is kept (owner, principal).
          href: "/settings/retention",
          label: t("admin.nav.retention"),
          permission: "tenant.settings.manage",
          icon: "clock",
        },
        {
          // D89 (FR-KB-118): how SchoolOS AI handles the school's data (facts from config).
          href: "/settings/ai-data",
          label: t("admin.nav.aiData"),
          permission: ["tenant.settings.manage", "kb.ask"],
          icon: "sparkles",
        },
        {
          // FR-DPDP-004/006: the privacy contact, the request target and the record classes.
          href: "/settings/privacy",
          label: t("privacy.nav.settings"),
          permission: ["tenant.settings.manage", "privacy.read"],
          icon: "lock",
        },
        {
          // FR-ADM-001: the school's full data export (owner).
          href: "/settings/data-export",
          label: t("admin.nav.dataExport"),
          permission: "tenant.export_all",
          icon: "inbox",
        },
        {
          // M6 (US-1801..US-1803): the Tally connector; behind the school's flag.
          href: "/settings/tally",
          label: t("tally.nav.connector"),
          permission: ["tally.device.manage", "tally.configure", "finance.read"],
          feature: "tally",
          icon: "server",
        },
        {
          // FM-03 (FR-TALLY-011..030): the Tally voucher file; needs fees, not the connector.
          href: "/settings/tally/vouchers",
          label: t("tally.nav.vouchers"),
          permission: ["tally.configure", "fee.report"],
          feature: "fees",
          icon: "inbox",
        },
        {
          // R2-3J (FR-MSG-014, US-2205): receipt paper, GST line and fee reminder days.
          href: "/settings/fees",
          label: t("fees.nav.feeSettings"),
          permission: ["fee.manage", "finance.read"],
          feature: "fees",
          icon: "settings",
          activePattern: "^/settings/fees/?$",
        },
        {
          // ADR-0063 (FR-FEE-160..162): the school's switch for fee financing and its partners.
          href: "/settings/fees/financing",
          label: t("fees.nav.financingSettings"),
          permission: ["fee.manage", "fee.collect", "fee.reconcile", "finance.read"],
          feature: "fees",
          icon: "settings",
        },
        {
          // R2-2E (US-2109 AC1, FR-FEE-015): the school's UPI ID and static QR.
          href: "/settings/upi",
          label: t("fees.nav.upiSettings"),
          permission: ["fee.manage", "fee.collect", "finance.read", "fee.reconcile"],
          feature: "fees",
          icon: "creditCard",
        },
        {
          // R2-2D (US-2107, ADR-0042): the school's own Razorpay account (online fee payments).
          href: "/settings/payments",
          label: t("payments.nav.settings"),
          permission: ["payments.configure", "finance.read"],
          feature: "fees",
          icon: "creditCard",
        },
        {
          // FC-01: the school's compliance certificates (fire NOC, recognition, affiliation).
          href: "/compliance",
          label: t("compliance.nav"),
          permission: "compliance.read",
          icon: "checkCircle",
        },
        {
          // FC-09: safety drills and periodic checks (fire drills, extinguishers, CCTV).
          href: "/compliance/checks",
          label: t("complianceChecks.nav"),
          permission: "compliance.read",
          icon: "checkCircle",
        },
        {
          // FC-10: the school's policy library (review dates, who has read each policy).
          href: "/compliance/policies",
          label: t("compliancePolicies.nav"),
          permission: "compliance.read",
          icon: "file",
        },
        {
          // FC-05 (ADR-0068): the school's committees (safety, POSH, SMC, PTA, ...).
          href: "/compliance/committees",
          label: t("committees.nav"),
          permission: "committees.read",
          icon: "users",
        },
        {
          // FR-WEL-002: the Supreme Court's student mental-health guidelines checklist.
          href: "/compliance/wellbeing",
          label: t("wellbeing.nav"),
          permission: "compliance.read",
          icon: "checkCircle",
        },
        {
          // ADR-0062: the restricted referral register (principal, designated counsellor).
          href: "/compliance/wellbeing/referrals",
          label: t("wellbeingReferrals.nav"),
          permission: "wellbeing.referral.manage",
          icon: "file",
        },
        {
          // FC-10 (FR-COMP-063): policies the signed-in member is asked to read; any member.
          href: "/compliance/acknowledge",
          label: t("myPolicies.nav"),
          icon: "file",
        },
        {
          // R3-1C (US-2901, ADR-0051): the CBSE Appendix IX disclosure, CBSE schools only.
          href: "/settings/disclosure",
          label: t("disclosure.nav"),
          permission: "disclosure.edit",
          feature: "disclosure",
          icon: "file",
        },
        {
          // R2-1C (US-2201, ADR-0043): the school's own WhatsApp number and its settings.
          href: "/settings/whatsapp",
          label: t("messaging.nav.settings"),
          permission: ["messaging.configure", "message.read"],
          feature: "messaging",
          icon: "megaphone",
        },
        {
          href: "/break-glass",
          label: t("breakGlass.nav"),
          permission: "breakglass.approve",
          icon: "key",
        },
        {
          href: "/support",
          label: t("school.nav.support"),
          permission: "support.ticket.create",
          icon: "lifeBuoy",
        },
        {
          href: "/audit",
          label: t("school.nav.audit"),
          permission: "audit.read",
          icon: "activity",
        },
      ],
    },
  ];
  return groups;
}

/** Whether the holder of `permissions` (null: unknown, all shown) holds any of `permission`. */
function holds(permissions: readonly string[] | null, permission?: string | readonly string[]) {
  return (
    !permission ||
    permissions === null ||
    (typeof permission === "string" ? [permission] : permission).some((key) =>
      permissions.includes(key),
    )
  );
}

/**
 * The entries this person sees (UX only; the API checks every call) and where each one opens:
 * the first `landing` page whose permission they hold, else the entry's own page.
 */
export function visibleSchoolNav(
  groups: readonly SchoolNavSection[],
  permissions: readonly string[] | null,
  features: SchoolFeatures,
): SchoolNavSection[] {
  return groups.map((group) => ({
    ...group,
    items: group.items
      .filter((item) => allowedFor(item, permissions, features))
      .map((item) => ({
        ...item,
        href:
          permissions === null
            ? item.href
            : (item.landing?.find((l) => holds(permissions, l.permission))?.href ?? item.href),
      })),
  }));
}

function allowedFor(
  item: Pick<SchoolNavItem, "permission" | "feature">,
  permissions: readonly string[] | null,
  features: SchoolFeatures,
): boolean {
  return (!item.feature || features[item.feature] === true) && holds(permissions, item.permission);
}

/**
 * The pages this person's role does not include: a menu entry they do not hold, or a page under
 * one (`SCHOOL_SUBPAGES`). A page of a feature that is off is not here: it says so itself.
 * Unknown permissions (null) and a paused school (none at all) close nothing.
 */
export function closedSchoolPages(
  groups: readonly SchoolNavSection[],
  permissions: readonly string[] | null,
): string[] {
  if (permissions === null || permissions.length === 0) return [];
  return [
    ...groups
      .flatMap((group) => group.items)
      .filter(
        (i) => !holds(permissions, i.permission) && !(i.readers && holds(permissions, i.readers)),
      )
      .map((item) => item.href),
    ...SCHOOL_SUBPAGES.filter((page) => !holds(permissions, page.permission)).map((p) => p.href),
  ];
}

/**
 * School office console chrome (AppShell, docs/17 §5.2): one sidebar with the school, the
 * grouped menu and the signed-in account; a top bar with the bell and the language switch.
 * `permissions` (from GET /me) hides menu items the user cannot use; null shows all.
 * Hiding is never a security control: every API route checks its permission.
 */
export function SchoolShell({
  children,
  topbarActions,
  account = null,
  schoolName = null,
  permissions = null,
  canSwitchSchool = false,
  languages = null,
  features = {},
  banner,
}: {
  children: ReactNode;
  /** Top bar tools before the language switch (the notification bell). */
  topbarActions?: ReactNode;
  /** Who is signed in ("Lock now" and the idle warning come with it); null: none shown. */
  account?: ShellAccount | null;
  /** The active school's name (GET /me/schools), shown at the top of the sidebar. */
  schoolName?: string | null;
  permissions?: readonly string[] | null;
  canSwitchSchool?: boolean;
  /** The school's languages from GET /me `settings` (first is the default; FR-TEN-012). */
  languages?: readonly string[] | null;
  /** Features switched on for this school; items of a feature that is off are hidden. */
  features?: SchoolFeatures;
  /** Platform announcements (FR-PLT-026), shown above the page. */
  banner?: ReactNode;
}) {
  const t = useTranslations();
  const tr = useTranslations("school.users.roles");
  const allowed = (item: Pick<SchoolNavItem, "permission" | "feature">) =>
    allowedFor(item, permissions, features);
  const groups = schoolNavGroups(t);
  const visible = visibleSchoolNav(groups, permissions, features);
  const sections: NavSection[] = visible.map((group) => ({
    id: group.id,
    label: t(`school.nav.sections.${group.id}` as "school.nav.sections.overview"),
    items: group.items.map(
      ({ href, label, exact, nested, activePattern, icon, sub, subActivePattern }) => ({
        href,
        label,
        ...(NAV_WORDS[href] ? { words: NAV_WORDS[href] } : {}),
        ...(exact ? { exact } : {}),
        ...(nested ? { nested } : {}),
        ...(activePattern ? { activePattern } : {}),
        ...(icon ? { icon } : {}),
        ...(sub ? { sub } : {}),
        ...(subActivePattern ? { subActivePattern } : {}),
      }),
    ),
  }));
  // Palette quick actions and the phone bottom bar: the same filter as the menu (docs/17 §5.9).
  const actions = SCHOOL_ACTIONS.filter(allowed).map((action) => ({
    id: action.id,
    label: t(`ui.palette.${action.labelKey}`),
    href: action.href,
    icon: action.icon,
    ...(action.words ? { words: action.words } : {}),
  }));
  // Tabs of other pages that people ask for by name; the menu does not list them.
  const pages = SCHOOL_PAGES.filter(allowed).map((page) => ({
    label: t(`ui.palette.pages.${page.labelKey}`),
    href: page.href,
    icon: page.icon,
    words: page.words,
  }));
  const held = (permission: string) => permissions?.includes(permission) === true;
  const bottomBar = bottomBarFor(account?.roles, sections);
  // System roles by name ("Principal, Class teacher"); custom roles have no fixed label here.
  const role =
    (account?.roles ?? [])
      .filter((key) => tr.has(key as "owner"))
      .map((key) => tr(key as "owner"))
      .join(", ") || null;
  const context =
    schoolName || canSwitchSchool ? (
      <div className="rounded-lg bg-surface-muted px-3 py-2.5 collapsed:bg-transparent collapsed:p-0">
        {schoolName ? (
          <p className="collapsed:sr-only">
            <span className="block text-xs text-ink-subtle">{t("shell.currentSchool")}</span>
            <span className="block text-sm font-semibold text-ink break-anywhere">
              {schoolName}
            </span>
          </p>
        ) : null}
        {canSwitchSchool ? (
          <Link
            href="/choose-school"
            data-tooltip={t("school.switchSchool")}
            className="-mx-1 mt-1 inline-flex min-h-8 items-center gap-1.5 pointer-coarse:min-h-11 rounded-md px-1 text-sm font-semibold text-primary hover:underline collapsed:mx-0 collapsed:mt-0 collapsed:flex collapsed:size-10 collapsed:justify-center collapsed:px-0 collapsed:hover:bg-surface-muted"
          >
            <Icon name="swap" className="size-4" />
            <span className="collapsed:sr-only">{t("school.switchSchool")}</span>
          </Link>
        ) : null}
      </div>
    ) : null;
  return (
    <AppShell
      theme="school"
      homeHref="/"
      navLabel={t("school.nav.label")}
      sections={sections}
      actions={actions}
      pages={pages}
      daily={{ label: t("school.nav.sections.daily"), hrefs: dailyPagesFor(account?.roles) }}
      // D72, FR-FIT-133: the palette looks only for records of screens this person can open (UX
      // only; each API checks the permission and the caller's scope). Unknown permissions (null)
      // offer none.
      recordSearch={{
        kind: account?.kind ?? "staff",
        students: held("student.read_basic"),
        receipts: features.fees === true && (held("fee.collect") || held("finance.read")),
        certificates:
          held("certificate.read") || held("certificate.issue") || held("certificate.approve"),
        documents: held("document.read"),
      }}
      bottomBar={bottomBar}
      context={context}
      account={
        account ? (
          <SessionControls
            variant="sidebar"
            kind={account.kind}
            displayName={account.displayName ?? null}
            role={role}
          />
        ) : null
      }
      session={account ? <IdleWarning kind={account.kind} /> : null}
      topbarActions={
        <>
          {topbarActions}
          <LanguageSwitcher languages={languages} />
        </>
      }
      banner={banner}
      closed={closedSchoolPages(groups, permissions)}
    >
      {children}
    </AppShell>
  );
}
