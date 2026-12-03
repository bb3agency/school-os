"use client";

import { useTranslations } from "next-intl";
import { Pill } from "@/components/ui/Badge";
import { ExpandableText } from "@/components/ui/ExpandableText";
import { Icon, type IconName } from "@/components/ui/Icon";
import { TabNav } from "@/components/ui/TabNav";
import { DownloadButton } from "@/features/documents/parts";
import { Link } from "@/i18n/navigation";
import { useStaffCan } from "@/lib/bff/staff-me";
import { displayText, needsResolve, parseSource, sourceHref, type SourceRef } from "./answer";
import { CitedPageButton, ResolveSourceLink } from "./ResolveSource";
import { ASK_PERM } from "./data";

export type AskTab = "ask" | "search" | "verified" | "gaps";

export interface AskSection {
  id: AskTab;
  href: string;
  label: string;
  icon: IconName;
}

/** The pages of Ask this person may open. */
export function useAskSections(): AskSection[] {
  const t = useTranslations("ask.tabs");
  const can = useStaffCan();
  const all: (AskSection & { permission: string })[] = [
    { id: "ask", href: "/ask", label: t("ask"), icon: "sparkles", permission: ASK_PERM.ask },
    {
      id: "search",
      href: "/ask/search",
      label: t("search"),
      icon: "search",
      permission: ASK_PERM.search,
    },
    {
      id: "verified",
      href: "/ask/verified",
      label: t("verified"),
      icon: "checkCircle",
      permission: ASK_PERM.ask,
    },
    // FA-06: questions Ask could not answer, for the people who keep the library.
    {
      id: "gaps",
      href: "/ask/gaps",
      label: t("gaps"),
      icon: "info",
      permission: ASK_PERM.manageVerified,
    },
  ];
  return all.filter((section) => can(section.permission));
}

/** Ask / Search documents / Verified answers, each a URL (works without JS). */
export function AskTabs({ active }: { active: AskTab }) {
  const t = useTranslations("ask.tabs");
  const items = useAskSections().map(({ id, href, label }) => ({ id, href, label }));
  if (items.length < 2) return null;
  return <TabNav label={t("label")} items={items} activeId={active} />;
}

/** Anchor id of source `n` in the source list below an answer. */
export function sourceAnchor(prefix: string, index: number): string {
  return `${prefix}-source-${index}`;
}

type LinkedRef = Exclude<SourceRef, { kind: "count" | "fee" }>;

/** What following a source's link opens ("open the document", "open the chat", …). */
export function openLabel(
  ref: LinkedRef,
  t: ReturnType<typeof useTranslations<"ask.answer">>,
): string {
  switch (ref.kind) {
    case "conversation":
      return t("openChat");
    case "doc":
      return t("openDocument");
    case "student":
      return t("openRecord");
    case "finding":
      return t("openFinding");
    case "change":
      return t("openChange");
    case "verified":
      return t("openVerified");
  }
}

/**
 * One source: its title (plain text from the API), where it is (page), a link to the existing
 * screen that opens it (document, student record, finding, correction request) and, for a
 * document page, a download of exactly that version (presigned, US-801 AC4). A source that
 * is not a well-formed `sos://` URI is shown without any link; so is a student count
 * (`sos://count/…`, numbers only), which has no screen to open.
 */
export function SourceChip({
  index,
  source,
  title,
  quote,
  anchorId,
  meta,
}: {
  index?: number;
  source: string;
  title?: string;
  quote?: string;
  anchorId?: string;
  /** Extra facts under the title (e.g. document type and date in search results). */
  meta?: string;
}) {
  const t = useTranslations("ask.answer");
  // Fee dues from Tally (M6) carry their labels in the tally namespace.
  const tt = useTranslations("tally");
  const ref = parseSource(source);
  const href = ref ? sourceHref(ref) : null;
  const name = title?.trim() || t("untitled");
  const resolvable = needsResolve(source);
  return (
    <li
      id={anchorId}
      tabIndex={anchorId ? -1 : undefined}
      className="min-w-0 space-y-2.5 rounded-lg border border-border bg-surface p-3 focus:outline-2 focus:outline-primary"
    >
      <div className="flex items-start gap-3">
        {index !== undefined ? (
          <Pill variant="command" className="num mt-0.5 shrink-0">
            {index}
          </Pill>
        ) : (
          <span
            aria-hidden="true"
            className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary-soft text-primary"
          >
            <Icon name="file" className="size-4" />
          </span>
        )}
        <div className="min-w-0 flex-1 space-y-1">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
            {ref && ref.kind !== "count" && href ? (
              <Link
                href={href}
                className="inline-block min-h-6 font-semibold text-primary underline underline-offset-4 hover:no-underline"
                // The visible title starts the name (WCAG 2.5.3); the rest says what opens.
                aria-label={`${name} (${ref.kind === "fee" ? tt("sourceOpen") : openLabel(ref, t)})`}
              >
                {name}
              </Link>
            ) : resolvable ? (
              <ResolveSourceLink source={source} name={name} />
            ) : (
              <span className="font-semibold text-ink">{name}</span>
            )}
            {ref?.kind === "doc" && ref.page !== null ? (
              <CitedPageButton
                documentId={ref.id}
                version={ref.version}
                page={ref.page}
                name={name}
              />
            ) : null}
            {ref?.kind === "count" ? <Pill variant="tag">{t("countNote")}</Pill> : null}
            {ref?.kind === "fee" ? <Pill variant="tag">{tt("sourceNote")}</Pill> : null}
          </p>
          {ref === null && !resolvable ? (
            <p className="text-xs text-ink-muted">{t("noLink")}</p>
          ) : null}
          {meta ? <p className="text-xs text-ink-muted">{meta}</p> : null}
        </div>
      </div>
      {quote ? (
        <blockquote className="border-s-2 border-border-soft ps-3 text-sm text-ink break-anywhere">
          <ExpandableText lines={4} label={name}>
            {displayText(quote)}
          </ExpandableText>
        </blockquote>
      ) : null}
      {ref?.kind === "doc" ? (
        <DownloadButton
          documentId={ref.id}
          versionNo={ref.version}
          label={t("download", { version: ref.version })}
          description={t("downloadOf", { title: name })}
          variant="ghost"
        />
      ) : null}
    </li>
  );
}
