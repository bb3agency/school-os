import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { IdleWarning, SessionControls } from "@/components/session/SessionControls";
import { Badge } from "@/components/ui/Badge";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";
import type { NavItem, NavSection } from "@/components/ui/SidebarNav";
import { AppShell } from "./AppShell";

export type PlatformNavItem = NavItem & { anyOf?: readonly string[] };
export interface PlatformNavGroup {
  id: string;
  items: PlatformNavItem[];
}

/** `t` from `useTranslations()` (the labels of the menu). */
type NavTranslate = ReturnType<typeof useTranslations<never>>;

/**
 * The operator sidebar, each entry with the platform permissions (any of) its landing page's
 * calls need; nav-access.test.ts checks it for every operator role against
 * route-permissions.json (FR-UX-NAV-001).
 */
export function platformNavGroups(t: NavTranslate): PlatformNavGroup[] {
  const groups: PlatformNavGroup[] = [
    {
      id: "overview",
      items: [
        { href: "/platform", label: t("platform.nav.dashboard"), exact: true, icon: "chart" },
      ],
    },
    {
      id: "schools",
      items: [
        {
          href: "/platform/schools",
          label: t("platform.nav.schools"),
          anyOf: ["platform.tenants.read"],
          icon: "building",
        },
        {
          // FA-09 (ADR-0069): trusts and societies running several schools.
          href: "/platform/groups",
          label: t("platform.nav.groups"),
          anyOf: ["platform.groups.read"],
          icon: "users",
        },
        {
          href: "/platform/provision",
          label: t("platform.nav.provision"),
          anyOf: ["platform.tenants.provision"],
          icon: "plus",
        },
        {
          href: "/platform/plans",
          label: t("platform.nav.plans"),
          anyOf: ["platform.subscriptions.read", "platform.plans.manage"],
          icon: "layers",
        },
        {
          href: "/platform/subscriptions",
          label: t("platform.nav.subscriptions"),
          anyOf: ["platform.subscriptions.read"],
          icon: "creditCard",
        },
        {
          href: "/platform/invoices",
          label: t("platform.nav.invoices"),
          anyOf: ["platform.invoices.read"],
          icon: "receipt",
        },
        {
          href: "/platform/usage",
          label: t("platform.nav.usage"),
          anyOf: ["platform.usage.read"],
          icon: "activity",
        },
      ],
    },
    {
      id: "operations",
      items: [
        {
          href: "/platform/flags",
          label: t("platform.nav.flags"),
          anyOf: ["platform.flags.read"],
          icon: "flag",
        },
        {
          href: "/platform/fleet",
          label: t("platform.nav.fleet"),
          anyOf: ["platform.fleet.read"],
          icon: "server",
        },
        {
          // ADR-0070, ADR-0072: WhatsApp for dedicated schools through the sealed relay.
          href: "/platform/whatsapp-relay",
          label: t("platform.nav.whatsappRelay"),
          anyOf: ["platform.fleet.read"],
          icon: "message",
        },
        {
          href: "/platform/announcements",
          label: t("platform.nav.announcements"),
          icon: "megaphone",
        },
        {
          href: "/platform/support",
          label: t("platform.nav.support"),
          anyOf: ["platform.support.read"],
          icon: "lifeBuoy",
        },
      ],
    },
    {
      id: "access",
      items: [
        { href: "/platform/break-glass", label: t("platform.nav.breakGlass"), icon: "key" },
        {
          // R3-1B (ADR-0050): SchoolOS incident records, CERT-In clock, school notices.
          href: "/platform/incidents",
          label: t("platform.nav.incidents"),
          anyOf: ["platform.incidents.read"],
          icon: "alert",
        },
        {
          // F11-E: the CERT-In point of contact and restore drills (RPO/RTO).
          href: "/platform/drills",
          label: t("platform.nav.drills"),
          anyOf: ["platform.drills.read", "platform.incidents.read"],
          icon: "clock",
        },
        {
          href: "/platform/operators",
          label: t("platform.nav.operators"),
          anyOf: ["platform.operators.manage"],
          icon: "users",
        },
        {
          href: "/platform/audit",
          label: t("platform.nav.audit"),
          anyOf: ["platform.audit.read"],
          icon: "clipboard",
        },
      ],
    },
  ];
  return groups;
}

/** The entries an operator holding `permissions` sees (null: unknown, all shown). UX only. */
export function visiblePlatformNav(
  groups: readonly PlatformNavGroup[],
  permissions: readonly string[] | null,
): PlatformNavGroup[] {
  return groups.map((group) => ({
    ...group,
    items: group.items.filter(
      (item) =>
        !item.anyOf ||
        permissions === null ||
        item.anyOf.some((permission) => permissions.includes(permission)),
    ),
  }));
}

/**
 * The pages closed to an operator holding `permissions` (FR-SHW-001): the entries the menu leaves
 * out. A typed address opened a list saying "We couldn't load this information". Unknown (null) or
 * no permissions close nothing.
 */
export function closedPlatformPages(
  groups: readonly PlatformNavGroup[],
  permissions: readonly string[] | null,
): string[] {
  if (permissions === null || permissions.length === 0) return [];
  const shown = new Set(
    visiblePlatformNav(groups, permissions).flatMap((group) => group.items.map(({ href }) => href)),
  );
  return groups.flatMap((g) => g.items.map(({ href }) => href)).filter((href) => !shown.has(href));
}

/**
 * Platform admin panel chrome (C14). Same single sidebar as the school console (AppShell,
 * docs/17 §5.2), but deliberately different: a dark neutral sidebar and top bar, an amber
 * "Platform admin" badge, amber active markers and an amber focus ring, so an operator
 * always knows they are in the control plane.
 */
export function PlatformShell({
  children,
  account = null,
  permissions = null,
}: {
  children: ReactNode;
  /** The signed-in operator (name, role keys); "Sign out" and the idle warning come with it. */
  account?: { displayName?: string | null; roles?: readonly string[] | null } | null;
  /** Effective permissions from GET /platform/me; null shows every item. UX only. */
  permissions?: readonly string[] | null;
}) {
  const t = useTranslations();
  const tr = useTranslations("platform.operators.roles");
  const sections: NavSection[] = visiblePlatformNav(platformNavGroups(t), permissions).map(
    (group) => ({
      id: group.id,
      label: t(`platform.nav.sections.${group.id}` as "platform.nav.sections.overview"),
      items: group.items.map(({ href, label, exact, icon }) => ({
        href,
        label,
        ...(exact ? { exact } : {}),
        ...(icon ? { icon } : {}),
      })),
    }),
  );
  const role =
    (account?.roles ?? [])
      .filter((key) => tr.has(key as "platform_owner"))
      .map((key) => tr(key as "platform_owner"))
      .join(", ") || null;
  // Palette quick actions, filtered like the menu.
  const actions =
    permissions === null || permissions.includes("platform.tenants.provision")
      ? [
          {
            id: "provision",
            label: t("ui.palette.provisionSchool"),
            href: "/platform/provision",
            icon: "plus" as const,
          },
        ]
      : [];
  const badge = <Badge tone="platform">{t("platform.badge")}</Badge>;
  return (
    <AppShell
      theme="platform"
      homeHref="/platform"
      navLabel={t("platform.nav.label")}
      sections={sections}
      actions={actions}
      closed={closedPlatformPages(platformNavGroups(t), permissions)}
      context={<div className="px-1.5 collapsed:sr-only">{badge}</div>}
      brandBadge={badge}
      account={
        account ? (
          <SessionControls
            variant="sidebar"
            kind="operator"
            tone="dark"
            displayName={account.displayName ?? null}
            role={role}
          />
        ) : null
      }
      session={account ? <IdleWarning kind="operator" /> : null}
      topbarActions={<LanguageSwitcher tone="dark" />}
    >
      {children}
    </AppShell>
  );
}
