import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Wordmark } from "@/components/shell/Brand";
import { SkipLink } from "@/components/shell/SkipLink";
import { Badge } from "@/components/ui/Badge";
import { Illustration } from "@/components/ui/Illustration";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";
import { Link } from "@/i18n/navigation";
import type { Realm } from "./client";

/**
 * Every page of signing in (docs/17 §5.10): the form in one quiet column, and from lg a panel
 * beside it. For a school: a drawing of its own office and one line about shared computers, the
 * thing a clerk most needs to remember. For operators: the admin panel's dark chrome and amber
 * badge, so nobody types a school password there by mistake. Phones show the form only.
 */
export function SignInShell({ realm, children }: { realm: Realm; children: ReactNode }) {
  const t = useTranslations("signIn.shell");
  const tc = useTranslations("common");
  const operator = realm === "operator";
  return (
    <div className="grid min-h-viewport grid-cols-1 lg:grid-cols-[minmax(28rem,5fr)_6fr]">
      <SkipLink label={tc("skipToContent")} />
      <div className="flex min-w-0 flex-col">
        <header
          data-print="hide"
          className={
            operator
              ? "platform-chrome px-page flex min-h-16 flex-wrap items-center justify-between gap-3 bg-platform py-3"
              : "px-page flex min-h-16 flex-wrap items-center justify-between gap-3 py-3"
          }
        >
          {operator ? (
            <span className="flex flex-wrap items-center gap-3">
              <Wordmark tone="platform" size="lg" />
              <Badge tone="platform">{t("operatorBadge")}</Badge>
            </span>
          ) : (
            <Link
              href="/welcome"
              className="inline-flex min-h-11 items-center rounded-md"
              aria-label={t("home")}
            >
              <Wordmark size="lg" />
            </Link>
          )}
          <LanguageSwitcher {...(operator ? { tone: "dark" as const } : {})} />
        </header>
        <main
          id="main"
          tabIndex={-1}
          className="px-page flex flex-1 flex-col justify-center py-8 focus:outline-none"
        >
          <div className="mx-auto w-full max-w-sm">{children}</div>
        </main>
      </div>
      <aside
        aria-label={t("aside")}
        data-print="hide"
        className={
          operator
            ? "hidden flex-col justify-center gap-3 bg-platform px-14 py-12 text-platform-ink lg:flex"
            : "hidden flex-col items-center justify-center gap-8 border-l border-border bg-surface-muted px-14 py-12 lg:flex"
        }
      >
        {operator ? (
          <>
            <p className="max-w-md font-display text-4xl leading-tight">{t("operatorLine")}</p>
            <p className="max-w-md text-platform-muted">
              {t("operatorNote")}{" "}
              <Link href="/sign-in" className="font-semibold text-platform-ink underline">
                {t("operatorSchoolLink")}
              </Link>
            </p>
          </>
        ) : (
          <>
            <Illustration name="office-register" className="w-full max-w-lg" priority />
            <div className="max-w-md space-y-2 text-center">
              <p className="font-display text-3xl leading-tight text-ink">{t("staffLine")}</p>
              <p className="text-ink-muted">{t("staffNote")}</p>
            </div>
          </>
        )}
      </aside>
    </div>
  );
}

/** The heading of a sign-in step, with one line that says what to do. */
export function SignInHeading({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mb-6 space-y-2">
      <h1 className="text-2xl font-semibold text-ink">{title}</h1>
      {children ? <p className="text-ink-muted">{children}</p> : null}
    </div>
  );
}
