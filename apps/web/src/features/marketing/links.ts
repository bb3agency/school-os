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

/** Feature sections on /features, in page order (their ids are the anchors). */
export const FEATURE_SECTIONS = [
  "records",
  "checks",
  "corrections",
  "ask",
  "audit",
  "certificates",
] as const;
export type FeatureSection = (typeof FEATURE_SECTIONS)[number];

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
