"use client";

import type { components } from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { CopyButton } from "@/components/ui/CopyButton";
import { Icon } from "@/components/ui/Icon";
import { cn } from "@/lib/cn";
import { formatDate } from "@/lib/format";

/** How somebody signs in for the first time: the API answers it once and keeps it nowhere. */
export type Credential = components["schemas"]["CredentialOut"];

export interface SlipPerson {
  id: string;
  name: string;
  credential: Credential;
  /** Their role needs two-step sign-in (FR-IAM-002): the slip says to have a phone at hand. */
  twoStep?: boolean;
}

/** Read from paper and typed by hand: large, fixed width, nothing cut off. */
function Secret({ text, copy }: { text: string; copy: string }) {
  return (
    <dd className="flex items-center justify-between gap-2">
      <span className="min-w-0 font-mono text-lg font-semibold break-all text-ink">{text}</span>
      <CopyButton icon text={text} label={copy} className="shrink-0" />
    </dd>
  );
}

/**
 * One person's hand-over slip (FR-ACC-064, FR-ACC-065): the school, their sign-in name and one-time
 * password, and how to sign in. On paper each is a cut-out that never breaks over two pages.
 */
function Slip({ person, schoolName }: { person: SlipPerson; schoolName: string | null }) {
  const t = useTranslations("signInSlip");
  const { credential, name } = person;
  const address = credential.sign_in_url.replace(/^https?:\/\//, "");
  return (
    <article
      aria-label={t("slipFor", { name })}
      className="space-y-4 rounded-lg border border-dashed border-border-strong bg-surface p-5 break-inside-avoid print:space-y-1.5 print:rounded-none print:p-3"
    >
      <header className="space-y-0.5">
        {schoolName ? <p className="text-sm text-ink-muted">{schoolName}</p> : null}
        <h3 className="text-lg font-semibold break-words text-ink">{name}</h3>
      </header>
      <dl className="space-y-3 print:space-y-1">
        <div>
          <dt className="text-sm text-ink-muted">{t("signInName")}</dt>
          <Secret text={credential.sign_in_name} copy={t("copyName", { name })} />
        </div>
        {credential.one_time_password ? (
          <div>
            <dt className="text-sm text-ink-muted">{t("password")}</dt>
            <Secret text={credential.one_time_password} copy={t("copyPassword", { name })} />
          </div>
        ) : null}
      </dl>
      <ol className="list-decimal space-y-1 ps-5 text-sm text-ink print:space-y-0 print:text-xs print:leading-tight">
        <li>
          {t("step1")} <span className="font-semibold break-all">{address}</span>
        </li>
        <li>{t("step2")}</li>
        <li>{t("step3")}</li>
        {person.twoStep ? <li>{t("stepPhone")}</li> : null}
      </ol>
      <p className="text-sm text-ink print:text-xs print:leading-tight">
        {t("until", { date: formatDate(credential.expires_at) ?? credential.expires_at })}
      </p>
      <p className="border-t border-border pt-3 text-xs text-ink-muted print:pt-1.5 print:leading-tight">
        {t("neverAsk")}
      </p>
    </article>
  );
}

/**
 * The slips of the people just added, or of one who got a new password, with one Print button. The
 * passwords live in this page's memory only. Put it in a page, not in a dialog: a dialog does not
 * print. Only the slips go on paper (`data-print="only"`), six to an A4 page.
 */
export function SignInSlips({
  people,
  schoolName,
  onPrinted,
}: {
  people: readonly SlipPerson[];
  schoolName: string | null;
  onPrinted?: () => void;
}) {
  const t = useTranslations("signInSlip");
  const [printed, setPrinted] = useState(false);
  return (
    <section aria-label={t("title", { count: people.length })} className="space-y-4">
      <div className="flex flex-wrap items-center gap-3" data-print="hide">
        <Button
          onClick={() => {
            window.print();
            setPrinted(true);
            onPrinted?.();
          }}
        >
          <Icon name="printer" className="size-4" />
          {t("print", { count: people.length })}
        </Button>
        <p className="text-sm text-ink-muted">{t(printed ? "printedHint" : "onceHint")}</p>
      </div>
      <div
        data-print="only"
        className={cn(
          "grid gap-4 print:gap-3",
          people.length > 1 ? "lg:grid-cols-2 print:grid-cols-2" : "max-w-xl",
        )}
      >
        {people.map((person) => (
          <Slip key={person.id} person={person} schoolName={schoolName} />
        ))}
      </div>
    </section>
  );
}
