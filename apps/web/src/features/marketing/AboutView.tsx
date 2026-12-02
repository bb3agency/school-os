import { useTranslations } from "next-intl";
import { mailtoHref } from "./links";
import { MarketingShell } from "./MarketingShell";
import type { MarketingSettings } from "./settings";
import { Container, PageHero, Section, SectionIntro } from "./ui";

const PRINCIPLES = ["register", "evidence", "grounded", "children"] as const;

/**
 * /about: what SchoolOS is and for whom, what it holds to, and the company's contact details
 * from the settings. Every contact line is shown only when its setting is present; with none
 * set the Contact section is left out and the page still reads well.
 */
export function AboutView({ settings }: { settings: MarketingSettings }) {
  const t = useTranslations("marketing");
  const { contactEmail, companyName, companyAddress } = settings;
  const hasContact = Boolean(contactEmail || companyName || companyAddress);

  return (
    <MarketingShell current="about" settings={settings}>
      <PageHero
        id="about-title"
        title={t("about.headline")}
        intro={t("about.intro")}
        illustration="timetable-board"
      />

      <Section id="who" labelledBy="who-title" tone="white">
        <Container className="grid gap-x-16 gap-y-5 lg:grid-cols-2">
          <SectionIntro id="who-title" title={t("about.who.title")} below="none" />
          <p className="mk-lede text-xl text-ink md:text-2xl">{t("about.who.body")}</p>
        </Container>
      </Section>

      <Section id="principles" labelledBy="principles-title">
        <Container>
          <SectionIntro id="principles-title" title={t("about.principles.title")} />
          <ul className="border-t border-border">
            {PRINCIPLES.map((principle) => (
              <li
                key={principle}
                className="grid gap-x-16 gap-y-2 border-b border-border py-7 md:grid-cols-2 md:items-baseline"
              >
                <h3 className="mk-title text-2xl text-ink md:text-3xl">
                  {t(`about.principles.${principle}.title`)}
                </h3>
                <p className="max-w-prose text-lg text-ink-muted">
                  {t(`about.principles.${principle}.body`)}
                </p>
              </li>
            ))}
          </ul>
        </Container>
      </Section>

      {hasContact ? (
        <Section id="contact" labelledBy="contact-title" tone="white">
          <Container className="grid gap-10 lg:grid-cols-2 lg:gap-20">
            <SectionIntro
              id="contact-title"
              title={t("about.contact.title")}
              intro={contactEmail ? t("about.contact.body") : undefined}
            />
            <dl className="grid gap-6 rounded-2xl border border-border bg-canvas p-6 md:p-8">
              {companyName ? (
                <div>
                  <dt className="eyebrow text-ink-subtle">{t("about.contact.company")}</dt>
                  <dd className="mt-1 text-lg font-semibold text-ink">{companyName}</dd>
                </div>
              ) : null}
              {companyAddress ? (
                <div>
                  <dt className="eyebrow text-ink-subtle">{t("about.contact.address")}</dt>
                  <dd className="mt-1 text-ink">
                    <address className="not-italic">
                      {companyAddress.map((line) => (
                        <span key={line} className="block">
                          {line}
                        </span>
                      ))}
                    </address>
                  </dd>
                </div>
              ) : null}
              {contactEmail ? (
                <div>
                  <dt className="eyebrow text-ink-subtle">{t("about.contact.email")}</dt>
                  <dd className="mt-1">
                    <a
                      href={mailtoHref(contactEmail)}
                      className="break-anywhere inline-flex min-h-11 items-center text-lg font-semibold text-primary underline underline-offset-4"
                    >
                      {contactEmail}
                    </a>
                  </dd>
                </div>
              ) : null}
            </dl>
          </Container>
        </Section>
      ) : null}
    </MarketingShell>
  );
}
