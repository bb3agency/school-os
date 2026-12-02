import { useTranslations } from "next-intl";
import { Icon } from "@/components/ui/Icon";
import { AccessTable } from "./HomeView";
import { MarketingShell } from "./MarketingShell";
import { AccessRequestCard, AskCard, Mock, RegionDiagram } from "./mockups";
import { Reveal } from "./Reveal";
import { Scene } from "./Scene";
import type { MarketingSettings } from "./settings";
import { CheckList, Container, CtaGroup, PageHero, Section, SectionIntro } from "./ui";

const CONTROLS = ["isolation", "encryption", "aadhaar", "access", "audit", "logs"] as const;
const AI_POINTS = ["filter", "sources", "readOnly", "training"] as const;
const STEPS = ["request", "approve", "access", "record"] as const;
const PRIVACY = ["purpose", "export", "exit"] as const;

/**
 * /security: only claims documented in docs/07, docs/08 and docs/10 (data location, isolation,
 * encryption, no Aadhaar numbers, access control, the audit log, AI limits, support access
 * with the school's approval, DPDP roles, export and exit). No certifications are claimed.
 */
export function SecurityView({ settings }: { settings: MarketingSettings }) {
  const t = useTranslations("marketing");
  return (
    <MarketingShell current="security" settings={settings}>
      <PageHero
        id="security-page-title"
        title={t("security.headline")}
        intro={t("security.intro")}
        illustration="records-almirah"
      />

      {/* The question a parent or an owner asks first */}
      <Section id="who" labelledBy="who-title" tone="night">
        <Container className="grid items-center gap-x-16 gap-y-8 lg:grid-cols-[1fr_1.25fr]">
          <SectionIntro
            id="who-title"
            title={t("home.security.accessTitle")}
            intro={t("home.security.intro")}
            night
            below="none"
          />
          <AccessTable />
        </Container>
      </Section>

      {/* Where the data lives */}
      <Section id="where" labelledBy="where-title" tone="white">
        <Container className="grid items-center gap-x-16 gap-y-8 lg:grid-cols-2">
          <SectionIntro
            id="where-title"
            title={t("security.where.title")}
            intro={t("security.where.body")}
            below="none"
          />
          <RegionDiagram
            primary={t("security.where.primary")}
            primaryNote={t("security.where.primaryNote")}
            backup={t("security.where.backup")}
            backupNote={t("security.where.backupNote")}
          />
        </Container>
      </Section>

      {/* Controls */}
      <Section id="controls" labelledBy="controls-title">
        <Container>
          <SectionIntro id="controls-title" title={t("security.controls.title")} />
          <Reveal as="ul" stagger className="grid gap-x-16 border-t border-border md:grid-cols-2">
            {CONTROLS.map((control) => (
              <li key={control} className="border-b border-border py-7">
                <h3 className="mk-title text-2xl text-ink md:text-3xl">
                  {t(`security.controls.${control}.title`)}
                </h3>
                <p className="mt-2 max-w-prose text-ink-muted">
                  {t(`security.controls.${control}.body`)}
                </p>
              </li>
            ))}
          </Reveal>
        </Container>
      </Section>

      {/* AI */}
      <Section id="ai" labelledBy="ai-title" tone="night">
        <Container className="grid items-center gap-x-16 gap-y-10 lg:grid-cols-2">
          <div>
            <SectionIntro
              below="tight"
              id="ai-title"
              title={t("security.ai.title")}
              intro={t("security.ai.body")}
              night
            />
            <CheckList night items={AI_POINTS.map((point) => t(`security.ai.${point}`))} />
          </div>
          <Scene className="mk-desk flex items-center justify-center rounded-2xl px-4 py-8 sm:p-10">
            <Mock caption={`${t("mock.label")}: ${t("security.ai.title")}`} className="w-full">
              <AskCard notFound />
            </Mock>
          </Scene>
        </Container>
      </Section>

      {/* Support access */}
      <Section id="support" labelledBy="support-title">
        <Container>
          <SectionIntro
            id="support-title"
            title={t("security.support.title")}
            intro={t("security.support.body")}
          />
          <div className="grid items-start gap-10 lg:grid-cols-[1.5fr_1fr] lg:gap-16">
            <ol className="grid gap-x-10 gap-y-8 sm:grid-cols-2">
              {STEPS.map((step) => (
                <li key={step} className="border-t-2 border-primary pt-5">
                  <h3 className="mk-title text-2xl text-ink">
                    {t(`security.support.steps.${step}.title`)}
                  </h3>
                  <p className="mt-2 text-ink-muted">{t(`security.support.steps.${step}.body`)}</p>
                </li>
              ))}
            </ol>
            <div className="grid gap-5">
              <Mock caption={`${t("mock.label")}: ${t("mock.access.title")}`}>
                <AccessRequestCard />
              </Mock>
              <p className="flex gap-3 rounded-xl bg-surface-muted p-4 text-sm text-ink">
                <Icon name="info" className="mt-0.5 size-4 text-ink" />
                {t("security.support.emergency")}
              </p>
            </div>
          </div>
        </Container>
      </Section>

      {/* Privacy (DPDP) */}
      <Section id="privacy" labelledBy="privacy-title" tone="white">
        <Container className="grid gap-10 lg:grid-cols-2 lg:gap-20">
          <SectionIntro
            id="privacy-title"
            title={t("security.privacy.title")}
            intro={t("security.privacy.body")}
          />
          <div className="lg:pt-2">
            <CheckList items={PRIVACY.map((point) => t(`security.privacy.${point}`))} />
          </div>
        </Container>
      </Section>

      <section aria-labelledby="security-cta" className="py-20 md:py-24" data-print="hide">
        <Container className="flex flex-col items-start gap-6 md:flex-row md:items-center md:justify-between">
          <h2 id="security-cta" className="mk-title max-w-xl text-4xl font-normal text-ink">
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
