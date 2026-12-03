import type { AnnouncementBrief, Me, SchoolChoices, TenantProfile } from "@schoolos/api-client";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import { StepUpHost } from "@/components/session/StepUpHost";
import { SchoolShell } from "@/components/shell/SchoolShell";
import { NotificationBell } from "@/features/notifications/NotificationBell";
import { ClientMessages } from "@/i18n/ClientMessages";
import { PrivacyContactFooter } from "@/features/privacy/PrivacyContactFooter";
import { AnnouncementBanner } from "@/features/school/AnnouncementBanner";
import { SuspendedBanner, type SchoolStatus } from "@/features/school-status/SuspendedBanner";
import { SupportAccessBanner } from "@/features/support-access/SupportAccessBanner";
import { apiGetAsSession, PATH_HEADER, requireStaff } from "@/server/session/rsc";

/** Permissions that use the Tally connector screens (M6); nobody else needs its status. */
const TALLY_PERMISSIONS = ["finance.read", "tally.device.manage", "tally.configure"];

/**
 * Permissions that use the fee screens (R2-1B); nobody else needs the fee status. Every
 * permission of a shell item behind `feature: "fees"` is here, or the item stays hidden from a
 * role holding only that one (wave Q3-4: a transport in-charge with `fee.addon.read`, FR-FEE-095;
 * a reconciler with `fee.reconcile`; the payments set-up with `payments.configure`; the Tally
 * voucher file with `tally.configure`).
 */
const FEE_PERMISSIONS = [
  "finance.read",
  "fee.collect",
  "fee.manage",
  "fee.concession.request",
  "fee.concession.approve",
  "fee.receipt.cancel",
  "fee.refund.request",
  "fee.refund.approve",
  "fee.report",
  "fee.reconcile",
  "fee.addon.read",
  "payments.configure",
  "tally.configure",
];
/** Permissions that use the WhatsApp screens (R2-1C, ADR-0043). */
const MESSAGING_PERMISSIONS = ["message.read", "messaging.configure"];
// R3-1C (ADR-0051): the CBSE disclosure editors.
const DISCLOSURE_PERMISSION = "disclosure.edit";
/** ADR-0061: the admissions desk's readers (the register and the counts). */
const ADMISSIONS_PERMISSIONS = ["admissions.read", "admissions.reports"];
/** ADR-0066: holistic progress card holders (any hpc.* permission). */
const HPC_PERMISSIONS = ["hpc.read", "hpc.record", "hpc.setup", "hpc.generate", "hpc.approve"];
// ADR-0067 (FR-STF-001): who sees the staff register item while the school's switch is on.
const STAFF_PERMISSIONS = ["staff.read", "staff.safety.read", "tenant.settings.manage"];
// ADR-0071 (FR-SNR-017): who sees the Class XI and XII items, in schools where XI or XII is CBSE.
const SENIOR_PERMISSIONS = [
  "student.update_nonidentity",
  "dq.readiness.read",
  "tenant.structure.manage",
];

/** Codes that mean "this session has no usable school right now: pick one". */
const CHOOSE_AGAIN = new Set(["active_tenant_required", "no_membership", "invalid_active_tenant"]);

/**
 * School console: needs a staff session (FR-IAM-001) with an active school (FR-IAM-013), or a
 * SchoolOS support session pinned to the school of its break-glass grant (ADR-0023: read-only
 * banner; when the grant is over the operator lands on the support signed-out page);
 * otherwise the visitor goes to sign-in or the school picker and comes back here. The shell
 * hides menu items using the effective permissions from GET /me (UX only; the BFF and API
 * check every call).
 */
export default async function SchoolLayout({ children }: { children: ReactNode }) {
  const session = await requireStaff();
  const support = session.kind === "support";
  // No locale in any URL (ADR-0036 note): the language stays in the NEXT_LOCALE cookie.
  const path = (await headers()).get(PATH_HEADER) ?? "/";
  const picker = `/choose-school?next=${encodeURIComponent(path)}`;
  const supportEnded = "/signed-out?kind=support&error=support_ended";
  if (!session.activeTenantId) redirect(support ? supportEnded : picker);

  // The school's name for the sidebar comes from the picker's list (no personal data); the
  // calls run at once. Without it the sidebar simply shows no name. The announcements are part of
  // the first HTML, so they never push the page down after it has been drawn (FR-UI-051).
  const [me, schools, announcements] = await Promise.all([
    apiGetAsSession<Me>("staff", "/api/v1/me"),
    apiGetAsSession<SchoolChoices>("staff", "/api/v1/me/schools"),
    apiGetAsSession<AnnouncementBrief[]>("staff", "/api/v1/announcements"),
  ]);
  // The grant ended or was revoked: the API refuses the support session everywhere.
  if (support && me && (me.status === 401 || me.status === 403)) redirect(supportEnded);
  if (me && me.code && CHOOSE_AGAIN.has(me.code)) redirect(picker);
  const profile = me?.data ?? null;
  // School settings (FR-TEN-012); an older API answer may not carry them.
  const settings: Partial<Me["settings"]> | undefined = profile?.settings;
  // BR-08 / 16 §5.5: while the school is paused, /me works only for the owner and principal.
  const suspended = me?.code === "tenant_suspended";
  const schoolStatus: SchoolStatus = profile?.tenant_status ?? (suspended ? "suspended" : "active");
  // M6 (ADR-0032 Proposed): the Tally menu items show only while the school's connector flag is
  // on; its status route answers 404 while it is off. Asked only for people who could use it.
  const tallyUser =
    !suspended && (profile?.permissions ?? []).some((key) => TALLY_PERMISSIONS.includes(key));
  // FR-TEN-022 (ADR-0041): a school running SchoolOS alongside its current ERP hides them too.
  const [tallyStatus, tenant] = tallyUser
    ? await Promise.all([
        apiGetAsSession<unknown>("staff", "/api/v1/tally/status"),
        apiGetAsSession<TenantProfile>("staff", "/api/v1/tenant"),
      ])
    : [null, null];
  const tally =
    tallyStatus?.status === 200 && !(tenant?.data?.modules_hidden ?? []).includes("tally");
  // R2-1B (FR-FEE-001): the fee menu shows while fees are on for the school; its status route
  // answers 404 module_hidden while the flag or the school's own switch is off.
  const feeUser =
    !suspended && (profile?.permissions ?? []).some((key) => FEE_PERMISSIONS.includes(key));
  const feeStatus = feeUser ? await apiGetAsSession<unknown>("staff", "/api/v1/fees/status") : null;
  const fees = feeStatus?.status === 200;
  // R2-1C (FR-MSG-024): the WhatsApp items show only where messaging is offered (shared tier,
  // SOS_MESSAGING_ENABLED); the settings route answers 404 module_unavailable otherwise.
  const messagingUser =
    !suspended && (profile?.permissions ?? []).some((key) => MESSAGING_PERMISSIONS.includes(key));
  const messagingSettings = messagingUser
    ? await apiGetAsSession<unknown>("staff", "/api/v1/messaging/settings")
    : null;
  const messaging = messagingSettings?.status === 200;
  // R3-1C (FR-DISC-001): the CBSE disclosure item shows only in CBSE schools; its link route
  // answers 404 module_hidden elsewhere. Asked only for people who can edit it.
  const disclosureUser = !suspended && (profile?.permissions ?? []).includes(DISCLOSURE_PERMISSION);
  const disclosureLink = disclosureUser
    ? await apiGetAsSession<unknown>("staff", "/api/v1/disclosure/link")
    : null;
  const disclosure = disclosureLink?.status === 200;
  // ADR-0061 (FR-ENQ-001): the admissions items show while the school's own switch is on; the
  // school answer lists `admissions` in modules_hidden while it is off.
  const admissionsUser =
    !suspended && (profile?.permissions ?? []).some((key) => ADMISSIONS_PERMISSIONS.includes(key));
  const admissionsTenant = admissionsUser
    ? (tenant ?? (await apiGetAsSession<TenantProfile>("staff", "/api/v1/tenant")))
    : null;
  const admissions =
    admissionsTenant?.status === 200 &&
    !(admissionsTenant.data?.modules_hidden ?? []).includes("admissions");
  // ADR-0066 (FR-HPC-031): the progress card item shows while the school's own switch is on.
  const hpcUser =
    !suspended && (profile?.permissions ?? []).some((key) => HPC_PERMISSIONS.includes(key));
  const hpcTenant = hpcUser
    ? (admissionsTenant ??
      tenant ??
      (await apiGetAsSession<TenantProfile>("staff", "/api/v1/tenant")))
    : null;
  const hpc = hpcTenant?.status === 200 && !(hpcTenant.data?.modules_hidden ?? []).includes("hpc");
  // ADR-0067 (FR-STF-001): the staff register item shows while the school's own switch is on.
  const staffUser =
    !suspended && (profile?.permissions ?? []).some((key) => STAFF_PERMISSIONS.includes(key));
  const staffTenant = staffUser
    ? (hpcTenant ??
      admissionsTenant ??
      tenant ??
      (await apiGetAsSession<TenantProfile>("staff", "/api/v1/tenant")))
    : null;
  const staff =
    staffTenant?.status === 200 && !(staffTenant.data?.modules_hidden ?? []).includes("staff");
  // ADR-0071 (FR-SNR-017): the Class XI and XII items show only where Class XI or XII follows
  // CBSE (nothing changes for state-board schools); the streams answer says whether it applies.
  const seniorUser =
    !suspended && (profile?.permissions ?? []).some((key) => SENIOR_PERMISSIONS.includes(key));
  const seniorStreams = seniorUser
    ? await apiGetAsSession<{ applies?: boolean }>("staff", "/api/v1/senior-secondary/streams")
    : null;
  const senior = seniorStreams?.status === 200 && seniorStreams.data?.applies === true;

  const activeTenantId = profile?.tenant_id ?? session.activeTenantId;
  const schoolName =
    schools?.data?.data?.find((school) => school.tenant_id === activeTenantId)?.name ?? null;

  // WP-04: the browser gets the shell's messages here; each area's layout sends its own.
  return (
    <ClientMessages scope="schoolBase">
      <SchoolShell
        topbarActions={suspended ? null : <NotificationBell />}
        account={{
          kind: support ? "support" : "staff",
          displayName: profile?.display_name ?? session.displayName,
          roles: profile?.roles ?? null,
        }}
        schoolName={schoolName}
        permissions={profile?.permissions ?? (suspended ? [] : null)}
        canSwitchSchool={(profile?.tenant_ids.length ?? 0) > 1}
        languages={settings?.languages ?? null}
        features={{ tally, fees, messaging, disclosure, admissions, hpc, staff, senior }}
        banner={
          <>
            {support ? <SupportAccessBanner /> : null}
            <SuspendedBanner initialStatus={schoolStatus} />
            <AnnouncementBanner initial={announcements?.data ?? null} />
            {/* A support session has no password here: it is confirmed in the operator console. */}
            {support ? null : <StepUpHost />}
          </>
        }
      >
        {children}
        {/* FR-DPDP-004: the school's privacy contact, small, at the foot of every page. */}
        <PrivacyContactFooter contact={settings?.privacy_contact ?? null} />
      </SchoolShell>
    </ClientMessages>
  );
}
