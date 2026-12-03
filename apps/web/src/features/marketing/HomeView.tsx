import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Icon } from "@/components/ui/Icon";
import { Illustration } from "@/components/ui/Illustration";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/cn";
import {
  DAY_STORIES,
  PAGE_HREF,
  RECORD_FEATURES,
  ROLES,
  ROLE_FEATURES,
  isPlanned,
  type FeatureSection,
} from "./links";
import { MarketingShell } from "./MarketingShell";
import {
  AskCard,
  AttendancePhone,
  BriefPage,
  ChangeRequestCard,
  FeeCounter,
  FindingCard,
  ImportCard,
  Mock,
  NoticeToParents,
  OpenRegister,
  PreCheckCard,
  StudentChip,
} from "./mockups";
import { PlanCards } from "./PlanCards";
import { Reveal } from "./Reveal";
import { Scene } from "./Scene";
import type { MarketingSettings } from "./settings";
import { SmoothScroll } from "./SmoothScroll";
import { ArrowLink, Container, CtaGroup, Faq, PlannedBadge, Section, SectionIntro } from "./ui";

const SOURCES = ["register", "aadhaar", "udise", "board"] as const;
const STEPS = ["import", "check", "submit"] as const;
const STEP_MOCKS: Record<(typeof STEPS)[number], { mock: ReactNode; desk: string }> = {
  import: { mock: <ImportCard />, desk: "mk-desk-sand" },
  check: { mock: <FindingCard />, desk: "mk-desk-rose" },
  submit: { mock: <PreCheckCard />, desk: "mk-desk-mint" },
};
const STORIES: Record<(typeof DAY_STORIES)[number], { mock: ReactNode; desk: string }> = {
  attendance: { mock: <AttendancePhone />, desk: "mk-desk-blue" },
  fees: { mock: <FeeCounter />, desk: "mk-desk-amber" },
  corrections: { mock: <ChangeRequestCard />, desk: "mk-desk-rose" },
  ask: { mock: <AskCard />, desk: "mk-desk-mint" },
  messages: { mock: <NoticeToParents />, desk: "mk-desk-sand" },
  brief: { mock: <BriefPage />, desk: "mk-desk-blue" },
};
const ACCESS = ["school", "teacher", "otherTeacher", "otherSchool", "ai", "staff"] as const;
const ALLOWED: readonly (typeof ACCESS)[number][] = ["school", "teacher"];
const FACTS = ["india", "aadhaar", "audit", "purpose"] as const;
const FAQ = ["portal", "register", "tools", "training", "exit"] as const;

const featureHref = (feature: FeatureSection) => `${PAGE_HREF.features}#${feature}`;

/**
 * Public home page (/welcome; FR-IAM-001 entry point, FR-UI-055..060), "Register paper". The
 * story, top to bottom: the school's admission register catches a wrong spelling on the board
 * list (hero) → how the records get in, checked and out → one school day told by the clock,
 * each moment a small live mock-up of the real screen → each reader's own way in → who can
 * open a child's record → plans with their prices → questions.
 *
 * Honest content only (docs/01, 07, 08, 14, 16): prices only from catalogue.ts, no logos,
 * testimonials, ratings or counts; badges follow `FEATURE_STATUS`. Lenis smooth wheel
 * scrolling is mounted here only (SmoothScroll).
 */
export function HomeView({ settings }: { settings: MarketingSettings }) {
  const t = useTranslations("marketing");
  const email = settings.contactEmail;

  return (
    <MarketingShell current="home" settings={settings}>
      <SmoothScroll />
      {/* Hero */}
      <section
        aria-labelledby="home-title"
        className="mk-hero-bg relative -mt-16 overflow-hidden pt-16"
      >
        <Container className="relative grid items-center gap-x-10 gap-y-12 pt-8 pb-16 md:pt-12 lg:min-h-[37rem] lg:grid-cols-[1fr_1.16fr] lg:pt-4 lg:pb-8">
          <div>
            <h1
              id="home-title"
              className="mk-display text-[2.875rem] text-ink sm:text-[3.75rem] lg:text-[3.5rem] xl:text-[4rem] 2xl:text-[4.25rem]"
            >
              {t("home.headlineLead")}{" "}
              <span className="text-primary">{t("home.headlineAccent")}</span>
            </h1>
            <p className="mk-lede mt-6 max-w-xl text-lg text-ink md:text-xl">{t("home.body")}</p>
            <CtaGroup
              className="mt-8"
              contactEmail={email}
              whatsappNumber={settings.whatsappNumber}
              talkLabel={t("cta.talk")}
              signInLabel={t("cta.signIn")}
              secondary={{ href: "#how", label: t("home.secondary") }}
            />
            <p className="mt-5 max-w-md text-sm text-ink-muted">
              {email ? t("cta.existing") : t("home.note")}
            </p>
          </div>
          <OpenRegister />
        </Container>
      </section>

      {/* The four sources */}
      <section aria-labelledby="sources-title" className="mk-night">
        <Container className="flex flex-col gap-4 py-8 lg:flex-row lg:items-baseline lg:justify-between lg:gap-8">
          <h2 id="sources-title" className="mk-night-muted shrink-0">
            {t("home.sourcesLabel")}
          </h2>
          <ul className="grid grid-cols-2 gap-x-6 gap-y-3 md:flex md:justify-between lg:contents">
            {SOURCES.map((source) => (
              <li key={source} className="font-display text-xl text-white md:text-2xl">
                {t(`home.sources.${source}`)}
              </li>
            ))}
          </ul>
        </Container>
      </section>

      {/* How the records get in, checked and out */}
      <Section id="how" labelledBy="how-title">
        <Container>
          <SectionIntro id="how-title" title={t("home.how.title")} />
          <ol className="grid gap-x-5 gap-y-8 md:gap-y-12 lg:grid-cols-3">
            {STEPS.map((step) => (
              <li
                key={step}
                className="grid gap-5 md:grid-cols-2 md:items-center lg:row-span-2 lg:grid-cols-1 lg:grid-rows-subgrid lg:items-stretch lg:gap-6"
              >
                <Scene
                  className={cn(
                    "mk-desk flex items-center justify-center rounded-2xl p-5 max-md:hidden sm:p-7",
                    STEP_MOCKS[step].desk,
                  )}
                >
                  <Mock
                    caption={`${t("mock.label")}: ${t(`home.how.${step}.title`)}`}
                    className="w-full max-w-sm"
                  >
                    {STEP_MOCKS[step].mock}
                  </Mock>
                </Scene>
                <div>
                  <h3 className="mk-title text-2xl font-normal text-ink md:text-3xl">
                    {t(`home.how.${step}.title`)}
                  </h3>
                  <p className="mt-2 max-w-prose text-ink-muted">{t(`home.how.${step}.body`)}</p>
                </div>
              </li>
            ))}
          </ol>
        </Container>
      </Section>

      {/* One school day, by the clock, then the records underneath */}
      <Section id="highlights" labelledBy="highlights-title" tone="white">
        <Container>
          <SectionIntro
            id="highlights-title"
            title={t("home.highlights.title")}
            intro={t("home.highlights.intro")}
          />
          <ol className="space-y-16 lg:space-y-0">
            {DAY_STORIES.map((feature) => (
              <li
                key={feature}
                className="grid gap-6 lg:grid-cols-[11rem_1fr_1.35fr] lg:items-stretch lg:gap-0"
              >
                <p className="font-display text-2xl text-ink max-lg:-mb-5 lg:pt-8 lg:text-3xl">
                  {t(`home.highlights.${feature}.when`)}
                </p>
                <div className="border-primary/40 lg:border-s lg:pt-9 lg:pb-10 lg:ps-10 lg:pe-12">
                  <p className="font-semibold text-primary">
                    {t(`home.highlights.${feature}.who`)}
                  </p>
                  <h3 className="mk-title mt-3 text-3xl font-normal text-ink md:text-4xl">
                    {t(`home.highlights.${feature}.title`)}
                  </h3>
                  {isPlanned(feature) ? (
                    <p className="mt-3">
                      <PlannedBadge label={t("planned")} />
                    </p>
                  ) : null}
                  <p className="mt-4 max-w-prose text-lg text-ink-muted">
                    {t(`home.highlights.${feature}.body`)}
                  </p>
                  <p className="mt-3">
                    <ArrowLink href={featureHref(feature)}>
                      {t("cta.learnMore")}
                      <span className="sr-only">: {t(`home.highlights.${feature}.title`)}</span>
                    </ArrowLink>
                  </p>
                </div>
                <Scene
                  className={cn(
                    "mk-desk flex items-center justify-center rounded-2xl px-4 py-8 sm:p-9 lg:my-2.5 lg:min-h-[26rem]",
                    STORIES[feature].desk,
                  )}
                >
                  <Mock
                    caption={`${t("mock.label")}: ${t(`home.highlights.${feature}.title`)}`}
                    className="w-full"
                  >
                    {STORIES[feature].mock}
                  </Mock>
                </Scene>
              </li>
            ))}
          </ol>

          <h3 className="mk-title mt-20 text-3xl font-normal text-ink md:mt-28 md:text-4xl">
            {t("home.highlights.alsoTitle")}
          </h3>
          <Reveal
            as="ul"
            stagger
            className="mt-6 grid gap-x-12 border-t border-border md:grid-cols-2"
          >
            {RECORD_FEATURES.map((feature) => (
              <li key={feature} className="border-b border-border">
                <Link
                  href={featureHref(feature)}
                  className="group flex h-full items-start justify-between gap-6 rounded-md py-6"
                >
                  <span>
                    <span className="block text-xl font-semibold text-ink group-hover:text-primary">
                      {t(`home.highlights.${feature}.title`)}
                    </span>
                    <span className="mt-1.5 block max-w-prose text-ink-muted">
                      {t(`home.highlights.${feature}.body`)}
                    </span>
                    {isPlanned(feature) ? (
                      <span className="mt-3 block">
                        <PlannedBadge label={t("planned")} />
                      </span>
                    ) : null}
                  </span>
                  <Icon
                    name="arrowRight"
                    className="mk-arrow mt-1.5 size-5 shrink-0 text-primary"
                  />
                </Link>
              </li>
            ))}
          </Reveal>
        </Container>
      </Section>

      {/* Each reader's own way in */}
      <Section id="roles" labelledBy="roles-title">
        <Container className="grid gap-x-16 gap-y-10 lg:grid-cols-[1fr_1.7fr]">
          <div className="lg:sticky lg:top-24 lg:self-start">
            <SectionIntro
              id="roles-title"
              title={t("home.roles.title")}
              intro={t("home.roles.intro")}
              below="tight"
            />
            <Illustration name="timetable-board" className="hidden w-full max-w-sm lg:block" />
          </div>
          <dl className="border-t border-border">
            {ROLES.map((role) => (
              <div
                key={role}
                className="grid gap-x-8 gap-y-2 border-b border-border py-7 sm:grid-cols-[9.5rem_1fr]"
              >
                <dt className="mk-title text-3xl text-ink">{t(`home.roles.${role}.name`)}</dt>
                <dd>
                  <p className="max-w-prose text-lg text-ink">{t(`home.roles.${role}.body`)}</p>
                  <ul className="mt-2 flex flex-wrap gap-x-6">
                    {ROLE_FEATURES[role].map((feature) => (
                      <li key={feature}>
                        <ArrowLink href={featureHref(feature)}>
                          {t(`features.${feature}.nav`)}
                        </ArrowLink>
                      </li>
                    ))}
                  </ul>
                </dd>
              </div>
            ))}
          </dl>
        </Container>
      </Section>

      {/* Who can open a child's record */}
      <Section id="security" labelledBy="security-title" tone="night">
        <Container>
          <div className="grid items-center gap-x-16 gap-y-10 lg:grid-cols-[1fr_1.25fr]">
            <div>
              <SectionIntro
                id="security-title"
                title={t("home.security.title")}
                intro={t("home.security.intro")}
                night
                below="tight"
              />
              <ArrowLink href={PAGE_HREF.security} night>
                {t("home.security.link")}
              </ArrowLink>
            </div>
            <AccessTable />
          </div>
          <dl className="mt-14 grid gap-x-10 gap-y-8 sm:grid-cols-2 md:mt-20 lg:grid-cols-4">
            {FACTS.map((fact) => (
              <div key={fact}>
                <dt className="mk-title text-2xl text-white">
                  {t(`home.security.facts.${fact}.title`)}
                </dt>
                <dd className="mk-night-muted mt-2">{t(`home.security.facts.${fact}.body`)}</dd>
              </div>
            ))}
          </dl>
        </Container>
      </Section>

      {/* Plans teaser */}
      <Section id="plans" labelledBy="plans-title">
        <Container>
          <SectionIntro
            id="plans-title"
            title={t("home.plans.title")}
            intro={t("home.plans.intro")}
          />
          <div className="grid gap-4 md:grid-cols-2 md:gap-5">
            <PlanCards headingLevel={3} compact />
          </div>
          <p className="mt-8">
            <ArrowLink href={PAGE_HREF.pricing}>{t("home.plans.link")}</ArrowLink>
          </p>
        </Container>
      </Section>

      {/* FAQ */}
      <Section id="faq" labelledBy="faq-title" tone="white">
        <Container className="grid gap-x-16 lg:grid-cols-[1fr_1.6fr]">
          <SectionIntro id="faq-title" title={t("home.faq.title")} />
          <Faq
            items={FAQ.map((item) => ({ q: t(`home.faq.${item}.q`), a: t(`home.faq.${item}.a`) }))}
          />
        </Container>
      </Section>

      {/* Closing call to action */}
      <section aria-labelledby="closing-title" className="py-20 md:py-28" data-print="hide">
        <Container className="grid items-center gap-x-16 gap-y-10 lg:grid-cols-[1.3fr_1fr]">
          <div>
            <h2
              id="closing-title"
              className="mk-title text-4xl font-normal text-ink md:text-5xl lg:text-[3.5rem]"
            >
              {t("home.closing.title")}
            </h2>
            <p className="mt-5 max-w-xl text-lg text-ink-muted md:text-xl">
              {email ? t("home.closing.body") : t("home.closing.bodyNoContact")}
            </p>
            <CtaGroup
              className="mt-8"
              contactEmail={email}
              whatsappNumber={settings.whatsappNumber}
              talkLabel={t("cta.talk")}
              signInLabel={t("cta.signIn")}
            />
          </div>
          <Illustration name="office-register" className="w-full max-w-md max-lg:hidden" />
        </Container>
      </section>
    </MarketingShell>
  );
}

/** Who can open one child's record: a real table, because it is the answer, not a picture. */
export function AccessTable() {
  const t = useTranslations("marketing");
  return (
    <div className="mk-app mk-float overflow-hidden rounded-2xl bg-surface">
      <StudentChip className="border-b border-border p-5" />
      <table className="w-full text-start">
        <caption className="sr-only">{t("home.security.accessTitle")}</caption>
        <thead className="sr-only">
          <tr>
            <th scope="col">{t("home.security.accessWho")}</th>
            <th scope="col">{t("home.security.accessAnswer")}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {ACCESS.map((who) => (
            <tr key={who} className="align-top">
              <th
                scope="row"
                className="w-[42%] py-3.5 ps-5 pe-3 text-start font-semibold text-ink"
              >
                {t(`home.security.access.${who}.who`)}
              </th>
              <td className="py-3.5 pe-5 text-ink">
                <span className="flex gap-2.5">
                  <Icon
                    name={ALLOWED.includes(who) ? "check" : who === "ai" ? "eye" : "lock"}
                    className={cn(
                      "mt-1 size-4 shrink-0",
                      ALLOWED.includes(who) ? "text-success" : "text-ink-muted",
                    )}
                  />
                  {t(`home.security.access.${who}.answer`)}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
