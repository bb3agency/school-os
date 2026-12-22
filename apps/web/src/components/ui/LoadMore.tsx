"use client";

// The idea of one control that also says "loading" and "try again" is interior.dev's (MIT; see
// ../console/LICENSE-interior). Loading by itself while scrolling is left out on purpose: it
// keeps the keyboard and the footer out of reach and spends a teacher's data.

import { useTranslations } from "next-intl";
import { ApiErrorAlert, type ErrorNamespace } from "./ApiErrorAlert";
import { Button } from "./Button";
import { Icon } from "./Icon";

/**
 * "Show more" under a list that grows (cursor APIs without a total): how many are shown, the
 * next page on request, and a failed page that keeps what is there and can be tried again.
 *
 *   <LoadMore shown={rows.length} hasMore={list.hasNextPage} loading={list.isFetchingNextPage}
 *     error={list.isFetchNextPageError ? list.error : null} onMore={() => list.fetchNextPage()} />
 *
 * Use `Pagination` for tables people go back and forth in. Renders nothing when there is no
 * more and the list is short enough to see whole.
 */
export function LoadMore({
  shown,
  hasMore,
  loading,
  error,
  errorNamespace,
  onMore,
}: {
  shown: number;
  hasMore: boolean;
  loading: boolean;
  /** Why the next page failed; the rows already shown stay. */
  error?: unknown;
  errorNamespace?: ErrorNamespace;
  onMore: () => void;
}) {
  const t = useTranslations("ui.loadMore");
  if (!hasMore && shown < 2) return null;
  return (
    <>
      {/* FR-DDA-190: on paper, a list with more to show says it is not the whole list. */}
      {hasMore ? (
        <p className="hidden text-sm font-semibold print:block">
          {t("printPartial", { count: shown })}
        </p>
      ) : null}
      <div className="flex flex-col items-center gap-2" data-print="hide">
        {error ? (
          <ApiErrorAlert error={error} {...(errorNamespace ? { namespace: errorNamespace } : {})} />
        ) : null}
        {hasMore ? (
          <Button
            variant="secondary"
            onClick={() => {
              if (!loading) onMore();
            }}
            loading={loading}
            // Stays focusable while it loads, so the keyboard does not lose its place.
            aria-disabled={loading || undefined}
          >
            {loading ? null : <Icon name={error ? "refresh" : "chevronDown"} className="size-4" />}
            {loading ? t("loading") : t("more")}
          </Button>
        ) : null}
        <p role="status" className="num text-xs text-ink-muted">
          {hasMore ? t("shown", { count: shown }) : t("all", { count: shown })}
        </p>
      </div>
    </>
  );
}
