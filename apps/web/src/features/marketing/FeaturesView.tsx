import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";
import { FEATURE_GROUPS, isPlanned, type FeatureGroup, type FeatureSection } from "./links";
import { MarketingShell } from "./MarketingShell";
import {
  AskCard,
  AttendancePhone,
  AuditCard,
  BriefPage,
  CertificateCard,
  ChangeRequestCard,
  FeeCounter,
  FindingCard,
  ImportCard,
  Mock,
  NoticeToParents,
} from "./mockups";
import { Scene } from "./Scene";
import type { MarketingSettings } from "./settings";
import { CheckList, Container, CtaGroup, PageHero, PlannedBadge } from "./ui";

const POINTS = ["one", "two", "three"] as const;
const GROUPS = Object.keys(FEATURE_GROUPS) as FeatureGroup[];

/** Each feature's mock-up (sample data, described for screen readers) and the desk it lies on. */
const MOCKS: Record<FeatureSection, { mock: ReactNode; desk: string }> = {
  records: { mock: <ImportCard className="mx-auto max-w-md" />, desk: "mk-desk-sand" },
  checks: { mock: <FindingCard className="mx-auto max-w-md" />, desk: "mk-desk-rose" },
  corrections: { mock: <ChangeRequestCard />, desk: "mk-desk-mint" },
  certificates: { mock: <CertificateCard />, desk: "mk-desk-amber" },
  attendance: { mock: <AttendancePhone />, desk: "mk-desk-blue" },
  fees: { mock: <FeeCounter />, desk: "mk-desk-amber" },
  messages: { mock: <NoticeToParents />, desk: "mk-desk-sand" },
  ask: { mock: <AskCard notFound />, desk: "mk-desk-mint" },
  brief: { mock: <BriefPage />, desk: "mk-desk-blue" },
  audit: { mock: <AuditCard />, desk: "mk-desk-rose" },
};

/**
 * /features: every capability in three groups (docs/17 §5.6; FR-UI-061), one anchored section
 * each, with the product's own screen telling it. A "Planned" badge shows only where
 * `FEATURE_STATUS` (links.ts) says so (FR-MKT-001).
 */
export function FeaturesView({ settings }: { settings: MarketingSettings }) {
  const t = useTranslations("marketing");
  return (
    <MarketingShell current="features" settings={settings}>
      <PageHero
        id="features-title"
        title={t("features.headline")}
        intro={t("features.intro")}
        illustration="certificate-check"
      />

      <nav aria-label={t("features.jumpLabel")} className="mk-night" data-print="hide">
        <Container className="grid gap-x-10 gap-y-8 py-10 md:grid-cols-3">
          {GROUPS.map((group) => (
            <div key={group}>
              <p id={`jump-${group}`} className="font-display text-2xl text-white">
                {t(`features.groups.${group}`)}
              </p>
              <ul aria-labelledby={`jump-${group}`} className="mt-2">
                {FEATURE_GROUPS[group].map((feature) => (
                  <li key={feature}>
                    <a
                      href={`#${feature}`}
                      className="mk-night-muted inline-flex min-h-11 items-center underline-offset-4 hover:text-white hover:underline md:min-h-9"
                    >
                      {t(`features.${feature}.nav`)}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </Container>
      </nav>

      {GROUPS.map((group, groupIndex) => (
        <div
          key={group}
          className={cn(
            "py-16 md:py-24 print:py-6",
            groupIndex % 2 === 1 && "border-y border-border bg-surface",
          )}
        >
          <Container className="space-y-20 md:space-y-28">
            {FEATURE_GROUPS[group].map((feature, index) => (
              <section
                key={feature}
                id={feature}
                aria-labelledby={`${feature}-title`}
                className="grid items-center gap-x-16 gap-y-8 print:break-inside-avoid lg:grid-cols-2"
              >
                <div className={cn(index % 2 === 1 && "lg:order-2")}>
                  <h2
                    id={`${feature}-title`}
                    className="mk-title text-4xl font-normal text-ink md:text-5xl"
                  >
                    {t(`features.${feature}.title`)}
                  </h2>
                  {isPlanned(feature) ? (
                    <p className="mt-4">
                      <PlannedBadge label={t("planned")} />
                    </p>
                  ) : null}
                  <p className="mk-lede mt-5 text-lg text-ink-muted">
                    {t(`features.${feature}.body`)}
                  </p>
                  <div className="mt-7">
                    <CheckList
                      items={POINTS.map((point) => t(`features.${feature}.points.${point}`))}
                    />
                  </div>
                </div>
                <Scene
                  className={cn(
                    "mk-desk flex items-center justify-center rounded-2xl px-4 py-8 sm:p-10 lg:min-h-[28rem]",
                    MOCKS[feature].desk,
                    index % 2 === 1 && "lg:order-1",
                  )}
                >
                  <Mock
                    caption={`${t("mock.label")}: ${t(`features.${feature}.title`)}`}
                    className="w-full"
                  >
                    {MOCKS[feature].mock}
                  </Mock>
                </Scene>
              </section>
            ))}
          </Container>
        </div>
      ))}

      <section
        aria-labelledby="features-cta"
        className="border-t border-border bg-surface py-20 md:py-24"
        data-print="hide"
      >
        <Container className="flex flex-col items-start gap-6 md:flex-row md:items-center md:justify-between">
          <h2 id="features-cta" className="mk-title max-w-xl text-4xl font-normal text-ink">
            {t("home.closing.title")}
          </h2>
          <CtaGroup
            contactEmail={settings.contactEmail}
            whatsappNumber={settings.whatsappNumber}
            talkLabel={t("cta.talk")}
            signInLabel={t("cta.signIn")}
          />
        </Container>
      </section>
    </MarketingShell>
  );
}
