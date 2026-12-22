"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { fields, positive, text } from "@/lib/shape";
import { useRouter } from "@/i18n/navigation";
import { ApiError, unwrap, useBffClient } from "@/lib/bff/query";
import { isSafeAppPath } from "./answer";

/**
 * `GET /documents/{id}/pages/{n}` (D73), checked at runtime as well: the link is opened in a
 * new tab, so its shape is validated before use.
 */
export interface PageLink {
  url: string;
  page: number;
  expires_at: string;
  content_type: string;
  version_no: number;
}
const pageLink = fields<PageLink>({
  url: text(undefined, Infinity, 1),
  page: positive,
  expires_at: text(),
  content_type: text(),
  version_no: positive,
});

/**
 * Where the browser opens a cited page: the presigned link (http/https only) with
 * `#page=n` for a PDF (the browser's viewer jumps to it); null for anything else.
 */
export function citedPageUrl(link: PageLink, page: number): string | null {
  let url: URL;
  try {
    url = new URL(link.url);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") return null;
  url.hash = link.content_type === "application/pdf" ? `page=${page}` : "";
  return url.toString();
}

/** Tests replace the opener (jsdom has no new tabs). */
type Opener = (url: string) => void;
let openerOverride: Opener | undefined;
export function setPageOpenerForTesting(opener: Opener | undefined): void {
  openerOverride = opener;
}
/**
 * WF-02: browsers allow a new tab only while the click's user activation lasts (a few
 * seconds), so the tab is opened during the click and pointed at the link once the API
 * answers; on a slow office link a tab opened after the request would be blocked silently.
 * The waiting tab is cut off from this page (`opener = null`) before it loads anything.
 */
function openWaitingTab(): { go: (url: string) => void; cancel: () => void } {
  if (openerOverride) {
    const opener = openerOverride;
    return { go: (url) => opener(url), cancel: () => undefined };
  }
  const tab = window.open("", "_blank");
  if (tab) tab.opener = null;
  return {
    go: (url) => {
      if (tab && !tab.closed) tab.location.href = url;
      else window.open(url, "_blank", "noopener,noreferrer");
    },
    cancel: () => tab?.close(),
  };
}

/**
 * The cited page of a document source (D73): the "page n" chip is a button that asks the API
 * for a short-lived link to the cited version (same checks as a download) and opens it in a
 * new tab at that page. Any error (no longer visible, not scanned yet, a file the browser
 * cannot show) falls back to what the source title does: open the document's own screen.
 */
export function CitedPageButton({
  documentId,
  version,
  page,
  name,
}: {
  documentId: string;
  version: number;
  page: number;
  name: string;
}) {
  const t = useTranslations("ask.answer");
  const api = useBffClient("staff");
  const router = useRouter();
  const [opening, setOpening] = useState(false);

  const open = async () => {
    setOpening(true);
    const tab = openWaitingTab();
    try {
      const link = pageLink(
        await unwrap(
          api.GET("/api/v1/documents/{document_id}/pages/{n}", {
            params: { path: { document_id: documentId, n: page }, query: { version } },
          }),
        ),
      );
      const target = citedPageUrl(link, page);
      if (!target) throw new Error("unsafe page link");
      tab.go(target);
    } catch {
      tab.cancel();
      router.push(`/documents/${documentId}`);
    } finally {
      setOpening(false);
    }
  };

  return (
    <button
      type="button"
      onClick={() => void open()}
      disabled={opening}
      className="inline-flex min-h-6 items-center gap-1 rounded-full border border-border bg-surface-muted px-2.5 py-0.5 text-xs font-semibold text-ink-muted underline-offset-4 hover:border-accent hover:bg-accent-soft hover:text-accent-strong hover:underline disabled:opacity-60 motion-safe:transition-colors"
    >
      {t("page", { page })}
      {/* WCAG 2.5.3: the accessible name starts with the visible text in every language. */}{" "}
      <span className="sr-only">{t("openPageHint", { title: name })}</span>
    </button>
  );
}

type Outcome = "idle" | "opening" | "gone" | "noScreen" | "failed";

/**
 * A `sos://` source this page does not know how to open (a kind added after this build):
 * asks `GET /knowledge/resolve` (FR-KB-042, US-2503), then opens the screen it names. A source
 * the member can no longer open answers 404 and the chip says so ("Source you can no longer
 * open"); the API names only an app-relative path, never a URL.
 */
export function ResolveSourceLink({ source, name }: { source: string; name: string }) {
  const t = useTranslations("ask.answer");
  const api = useBffClient("staff");
  const router = useRouter();
  const [outcome, setOutcome] = useState<Outcome>("idle");

  const open = async () => {
    setOutcome("opening");
    try {
      const target = await unwrap(
        api.GET("/api/v1/knowledge/resolve", { params: { query: { source } } }),
      );
      if (target.href && isSafeAppPath(target.href)) {
        setOutcome("idle");
        router.push(target.href);
      } else {
        setOutcome("noScreen");
      }
    } catch (error) {
      setOutcome(error instanceof ApiError && error.status === 404 ? "gone" : "failed");
    }
  };

  if (outcome === "gone") {
    return <span className="text-xs text-ink-muted">{t("resolveGone")}</span>;
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2">
      <button
        type="button"
        onClick={() => void open()}
        disabled={outcome === "opening"}
        aria-label={`${name} (${t("resolveOpen")})`}
        className="min-h-6 font-semibold text-primary underline underline-offset-4 break-anywhere hover:no-underline disabled:opacity-60"
      >
        {name}
      </button>
      {outcome === "noScreen" ? (
        <span className="text-xs text-ink-muted">{t("resolveNoScreen")}</span>
      ) : null}
      {outcome === "failed" ? (
        <span role="alert" className="text-xs text-danger">
          {t("resolveFailed")}
        </span>
      ) : null}
    </span>
  );
}
