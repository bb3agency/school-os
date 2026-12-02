import type { ReactNode } from "react";
import { buttonClasses } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { Illustration, type IllustrationName } from "@/components/ui/Illustration";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/cn";
import { SIGN_IN_HREF, mailtoHref } from "./links";
import { WhatsAppLink } from "./WhatsAppLink";

/**
 * Layout pieces of the public pages (docs/17 §5.6). One spacing scale: sections are
 * py-20/md:py-28, section intros mb-12/md:mb-16, card grids gap-4/md:gap-5; the content
 * column is max-w-7xl (80rem) inside the page gutter.
 */
export function Container({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("px-page mx-auto w-full max-w-7xl", className)}>{children}</div>;
}

export function Section({
  id,
  labelledBy,
  children,
  className,
  tone = "plain",
}: {
  id?: string;
  labelledBy: string;
  children: ReactNode;
  className?: string;
  tone?: "plain" | "white" | "night";
}) {
  return (
    <section
      id={id}
      aria-labelledby={labelledBy}
      className={cn(
        "py-16 md:py-28 print:py-6",
        tone === "white" && "border-y border-border bg-surface",
        tone === "night" && "mk-night",
        className,
      )}
    >
      {children}
    </section>
  );
}

/** The section's h2 and an optional intro. No label above it: the heading says it. */
export function SectionIntro({
  id,
  title,
  intro,
  night = false,
  below = "section",
}: {
  id: string;
  title: string;
  intro?: string | undefined;
  night?: boolean;
  /** The space below it: `tight` before a list in the same column, `none` in a two-column row. */
  below?: "section" | "tight" | "none";
}) {
  return (
    <div
      className={cn(
        "max-w-3xl",
        below === "section" ? "mb-10 md:mb-14" : below === "tight" ? "mb-8" : null,
      )}
    >
      <h2
        id={id}
        className={cn(
          "mk-title text-4xl font-normal md:text-5xl lg:text-[3.5rem]",
          night ? "text-white" : "text-ink",
        )}
      >
        {title}
      </h2>
      {intro ? (
        <p
          className={cn(
            "mk-lede mt-5 text-lg md:text-xl",
            night ? "mk-night-muted" : "text-ink-muted",
          )}
        >
          {intro}
        </p>
      ) : null}
    </div>
  );
}

/**
 * Top of an inner page: the page's one h1 on the ruled paper, with room for extras and an
 * optional decorative line illustration beside it from lg (hidden on phones, where it would
 * push the content down).
 */
export function PageHero({
  id,
  title,
  intro,
  illustration,
  children,
}: {
  id: string;
  title: string;
  intro: string;
  illustration?: IllustrationName;
  children?: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="mk-hero-bg relative -mt-16 overflow-hidden pt-16">
      <div aria-hidden="true" className="mk-grid pointer-events-none absolute inset-0" />
      <Container
        className={cn(
          "relative pt-10 pb-14 md:pt-16 md:pb-20",
          illustration && "lg:grid lg:grid-cols-[1.4fr_1fr] lg:items-end lg:gap-12",
        )}
      >
        <div>
          <h1
            id={id}
            className="mk-display max-w-4xl text-[2.75rem] text-ink sm:text-[3.5rem] lg:text-[4.5rem]"
          >
            {title}
          </h1>
          <p className="mk-lede mt-6 max-w-2xl text-lg text-ink-muted md:text-xl">{intro}</p>
          {children}
        </div>
        {illustration ? (
          <Illustration name={illustration} priority className="hidden w-full max-w-md lg:block" />
        ) : null}
      </Container>
    </section>
  );
}

export function PlannedBadge({ label }: { label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-info-border bg-info-soft px-2.5 py-0.5 text-xs font-semibold text-info-ink">
      <Icon name="clock" className="size-3.5" />
      {label}
    </span>
  );
}

/** Tag on every illustration: the data in it is made up. */
export function SampleTag({ label, className }: { label: string; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center rounded-full border border-border-soft bg-surface px-2 py-0.5 text-xs whitespace-nowrap text-ink-muted",
        className,
      )}
    >
      {label}
    </span>
  );
}

export function CheckList({ items, night = false }: { items: string[]; night?: boolean }) {
  return (
    <ul className="space-y-3">
      {items.map((item) => (
        <li key={item} className="flex gap-3">
          <span
            className={cn(
              "mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full",
              night ? "bg-white/10 text-white" : "bg-success-soft text-success-ink",
            )}
          >
            <Icon name="check" className="size-3.5" />
          </span>
          <span className={night ? "mk-night-muted" : "text-ink"}>{item}</span>
        </li>
      ))}
    </ul>
  );
}

/** Native disclosures: keyboard, find-in-page and no-JS all work; closed by default. */
export function Faq({ items }: { items: { q: string; a: string }[] }) {
  return (
    <div className="divide-y divide-border border-y border-border">
      {items.map((item) => (
        <details key={item.q} className="mk-faq group">
          <summary className="flex min-h-14 cursor-pointer list-none items-center justify-between gap-6 rounded-md py-5 text-lg font-semibold text-ink hover:text-primary">
            {item.q}
            <Icon name="chevronDown" className="mk-chevron size-5 shrink-0 print:hidden" />
          </summary>
          <p className="max-w-2xl pb-6 text-ink-muted">{item.a}</p>
        </details>
      ))}
    </div>
  );
}

/** Text link with an arrow that nudges on hover (pointer devices only). */
export function ArrowLink({
  href,
  children,
  night = false,
}: {
  href: string;
  children: ReactNode;
  night?: boolean;
}) {
  return (
    <Link
      href={href}
      className={cn(
        "inline-flex min-h-11 items-center gap-1.5 font-semibold underline-offset-4 hover:underline",
        night ? "text-white" : "text-primary",
      )}
    >
      {children}
      <Icon name="arrowRight" className="mk-arrow size-4" />
    </Link>
  );
}

/**
 * The page's calls to action: "Talk to us" (mailto, only when an address is configured),
 * "Ask on WhatsApp" beside it (only when a number is configured) and "Sign in" for existing
 * schools. Without an address, "Sign in" becomes the primary button.
 */
export function CtaGroup({
  contactEmail,
  whatsappNumber = null,
  talkLabel,
  signInLabel,
  secondary,
  inverse = false,
  className,
}: {
  contactEmail: string | null;
  whatsappNumber?: string | null;
  talkLabel: string;
  signInLabel: string;
  secondary?: { href: string; label: string };
  inverse?: boolean;
  className?: string;
}) {
  const first = inverse ? "inverse" : "primary";
  const quiet = inverse ? "inverse" : "secondary";
  return (
    <div className={cn("flex flex-wrap gap-3", className)} data-print="hide">
      {contactEmail ? (
        <a href={mailtoHref(contactEmail)} className={cn(buttonClasses(first, "lg"), "mk-press")}>
          {talkLabel}
          <Icon name="arrowRight" className="mk-arrow size-4.5" />
        </a>
      ) : null}
      {/* WhatsApp sits beside "Talk to us"; without an address, after the primary "Sign in". */}
      {whatsappNumber && contactEmail ? (
        <WhatsAppLink number={whatsappNumber} variant={quiet} />
      ) : null}
      <a
        href={SIGN_IN_HREF}
        className={cn(buttonClasses(contactEmail ? quiet : first, "lg"), "mk-press")}
      >
        {signInLabel}
      </a>
      {whatsappNumber && !contactEmail ? (
        <WhatsAppLink number={whatsappNumber} variant={quiet} />
      ) : null}
      {secondary && !contactEmail ? (
        // An in-page anchor: a plain link (no locale handling needed).
        <a href={secondary.href} className={cn(buttonClasses(quiet, "lg"), "mk-press")}>
          {secondary.label}
        </a>
      ) : null}
    </div>
  );
}
