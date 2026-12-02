/** Staff sign-in: a plain link; the BFF route leads to the sign-in page, or on when signed in. */
export const SIGN_IN_HREF = "/bff/auth/login";

/** The public pages, in header order. Paths are locale-free (`Link` from @/i18n/navigation). */
export const MARKETING_PAGES = ["features", "security", "pricing", "about"] as const;
export type MarketingPage = (typeof MARKETING_PAGES)[number] | "home";

export const PAGE_HREF: Record<MarketingPage, string> = {
  home: "/welcome",
  features: "/features",
  security: "/security",
  pricing: "/pricing",
  about: "/about",
};

/** Feature sections on /features, in page order and by group (their ids are the anchors). */
export const FEATURE_GROUPS = {
  records: ["records", "checks", "corrections", "certificates"],
  day: ["attendance", "fees", "messages"],
  oversight: ["ask", "brief", "audit"],
} as const;
export type FeatureGroup = keyof typeof FEATURE_GROUPS;
export type FeatureSection = (typeof FEATURE_GROUPS)[FeatureGroup][number];
export const FEATURE_SECTIONS: readonly FeatureSection[] = Object.values(FEATURE_GROUPS).flat();

/**
 * The home page tells six features as one school day, in the order of the clock (FR-UI-057);
 * the others are listed under it. Together they are every feature section.
 */
export const DAY_STORIES = [
  "attendance",
  "fees",
  "corrections",
  "ask",
  "messages",
  "brief",
] as const satisfies readonly FeatureSection[];
export const RECORD_FEATURES = [
  "records",
  "checks",
  "certificates",
  "audit",
] as const satisfies readonly FeatureSection[];

/** Each reader's way in: the feature sections that do their job (FR-UI-059). */
export const ROLE_FEATURES = {
  owner: ["brief", "audit"],
  principal: ["corrections", "ask"],
  office: ["records", "checks", "certificates"],
  accountant: ["fees"],
  teacher: ["attendance"],
} as const satisfies Record<string, readonly FeatureSection[]>;
export type Role = keyof typeof ROLE_FEATURES;
export const ROLES = Object.keys(ROLE_FEATURES) as Role[];

/** "available": built and usable by schools; "planned": not built yet, shown with a badge. */
export type FeatureStatus = "available" | "planned";

export interface FeatureStatusEntry {
  readonly status: FeatureStatus;
  /**
   * Repo paths (from the repository root) that exist once the feature is built: the API module's
   * routes and the school console screen. `feature-status.test.ts` checks them both ways: an
   * available feature whose paths are gone fails, and so does a planned one whose paths exist,
   * so a status cannot drift silently from the code (FR-MKT-001..003).
   */
  readonly evidence: readonly string[];
}

/**
 * The one source of every feature status on the public pages (FR-MKT-001). Badges on /welcome
 * and /features read it through `isPlanned`; no page or mock-up hard-codes a status.
 */
export const FEATURE_STATUS: Readonly<Record<FeatureSection, FeatureStatusEntry>> = {
  records: {
    status: "available",
    evidence: ["apps/api/app/imports/api.py", "apps/web/src/app/[locale]/(school)/imports"],
  },
  checks: {
    status: "available",
    evidence: ["apps/api/app/dq/api.py", "apps/web/src/app/[locale]/(school)/findings"],
  },
  corrections: {
    status: "available",
    evidence: ["apps/api/app/changes/api.py", "apps/web/src/app/[locale]/(school)/change-requests"],
  },
  ask: {
    status: "available",
    evidence: ["apps/api/app/knowledge/api.py", "apps/web/src/app/[locale]/(school)/ask"],
  },
  audit: {
    status: "available",
    evidence: ["apps/api/app/audit/api.py", "apps/web/src/app/[locale]/(school)/audit"],
  },
  // Built in M3 (docs/14; certificates, serials, maker-checker TC, register print views).
  // Lead decision D101 (PO to confirm): no longer "Planned".
  certificates: {
    status: "available",
    evidence: [
      "apps/api/app/certificates/api.py",
      "apps/web/src/app/[locale]/(school)/certificates",
      "apps/web/src/app/[locale]/(school)/registers",
    ],
  },
  attendance: {
    status: "available",
    evidence: ["apps/api/app/academics/api.py", "apps/web/src/app/[locale]/(school)/attendance"],
  },
  fees: {
    status: "available",
    evidence: [
      "apps/api/app/fees/api.py",
      "apps/web/src/app/[locale]/(school)/fees/collect",
      "apps/web/src/app/[locale]/(school)/fees/daily",
    ],
  },
  messages: {
    status: "available",
    evidence: [
      "apps/api/app/messaging/api.py",
      "apps/api/app/messaging/templates.yaml",
      "apps/web/src/app/[locale]/(school)/messages",
    ],
  },
  brief: {
    status: "available",
    evidence: ["apps/api/app/brief/api.py", "apps/web/src/app/[locale]/(school)/brief"],
  },
};

/** Whether a feature shows the "Planned" badge (FR-MKT-001). */
export function isPlanned(feature: FeatureSection): boolean {
  return FEATURE_STATUS[feature].status === "planned";
}

/** "Talk to us": a plain mailto link (owner decision: no form, no lead data stored). */
export function mailtoHref(email: string): string {
  return `mailto:${email}`;
}

/**
 * "Ask on WhatsApp": a plain wa.me link with a prefilled greeting (owner decision). `digits`
 * comes from `readMarketingSettings` (validated); the message is fixed UI text and never
 * carries student or other personal data.
 */
export function whatsappHref(digits: string, message: string): string {
  return `https://wa.me/${digits}?text=${encodeURIComponent(message)}`;
}
