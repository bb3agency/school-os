"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState, useSyncExternalStore } from "react";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { Icon } from "@/components/ui/Icon";
import { LoadingState } from "@/components/ui/LoadingState";
import { LoadMore } from "@/components/ui/LoadMore";
import { NewItemsPill } from "@/components/ui/NewItemsPill";
import { PageHeader } from "@/components/ui/PageHeader";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { NOTIFICATION_KEYS } from "./data";
import { useMarkAllRead, useMarkRead } from "./NotificationBell";
import { NotificationDays } from "./NotificationItem";

export { groupByDay } from "./data";

const PAGE_SIZE = 50;

/** The bell's unread count as it stands in the cache; the bell in the top bar asks for it. */
function useKnownUnread(): number | undefined {
  const client = useQueryClient();
  return useSyncExternalStore(
    (onChange) => client.getQueryCache().subscribe(onChange),
    () => client.getQueryData<number>(NOTIFICATION_KEYS.unread),
    () => undefined,
  );
}

/**
 * How many notifications came in since the list was last read from the school: the list never
 * moves under someone reading it; `NewItemsPill` offers them.
 */
function useArrived(listReadAt: number): number {
  const unread = useKnownUnread();
  const [base, setBase] = useState<{ at: number; unread: number } | null>(null);
  if (unread !== undefined && (base === null || base.at !== listReadAt || unread < base.unread)) {
    setBase({ at: listReadAt, unread });
  }
  return unread === undefined || base === null ? 0 : Math.max(0, unread - base.unread);
}

/** All of your notifications, newest first, in your language (FR-NOT-001). */
export function NotificationsScreen() {
  const t = useTranslations("notifications");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const [unreadOnly, setUnreadOnly] = useState(false);
  const list = useInfiniteQuery({
    queryKey: NOTIFICATION_KEYS.list(unreadOnly),
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/notifications", {
          params: {
            query: {
              limit: PAGE_SIZE,
              unread: unreadOnly,
              ...(pageParam ? { cursor: pageParam } : {}),
            },
          },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    retry: false,
  });
  const markRead = useMarkRead();
  const markAll = useMarkAllRead();
  const rows = list.data?.pages.flatMap((one) => one.data) ?? [];
  const arrived = useArrived(list.dataUpdatedAt);

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <Button
            variant="secondary"
            onClick={() => markAll.mutate(undefined)}
            disabled={markAll.isPending}
          >
            {t("markAllRead")}
          </Button>
        }
      />
      <ApiErrorAlert error={markRead.error ?? markAll.error} />
      <NewItemsPill
        count={arrived}
        onShow={() => {
          void list.refetch();
          window.scrollTo({ top: 0 });
        }}
      />
      <div className="min-w-0 rounded-xl border border-border bg-surface">
        {/* Read/unread filter: the API filters (`unread=true`), so paging stays right. */}
        <div
          className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2.5 sm:px-4"
          data-print="hide"
        >
          <SegmentedControl
            legend={t("filterLegend")}
            options={[
              { value: "all", label: t("filterAll") },
              { value: "unread", label: t("filterUnread") },
            ]}
            value={unreadOnly ? "unread" : "all"}
            onValueChange={(value) => setUnreadOnly(value === "unread")}
            size="sm"
          />
        </div>
        <div className="p-4 sm:p-5">
          {list.isPending ? (
            <LoadingState label={tc("loading")} />
          ) : list.isError && !list.data ? (
            <div className="space-y-3">
              <ApiErrorAlert error={list.error} namespace="notifications" />
              <Button variant="secondary" size="sm" onClick={() => void list.refetch()}>
                <Icon name="refresh" className="size-4" />
                {tc("retry")}
              </Button>
            </div>
          ) : rows.length === 0 ? (
            <EmptyState
              title={unreadOnly ? t("emptyUnread") : t("empty")}
              body={unreadOnly ? t("emptyUnreadBody") : t("emptyBody")}
              illustration={unreadOnly ? "all-done" : "quiet-bell"}
              plain
            />
          ) : (
            <div className="space-y-6">
              <NotificationDays
                rows={rows}
                idPrefix="notifications"
                headingLevel={2}
                onOpen={(one) => {
                  if (one.read_at === null) markRead.mutate(one.id);
                }}
                onRead={(one) => markRead.mutate(one.id)}
              />
            </div>
          )}
        </div>
        {list.hasNextPage ? (
          <div className="border-t border-border px-3 py-2.5 sm:px-4">
            {/* A failed next page keeps what is shown; Show more tries it again (XO-05). */}
            <LoadMore
              shown={rows.length}
              hasMore
              loading={list.isFetchingNextPage}
              error={list.isFetchNextPageError ? list.error : null}
              errorNamespace="notifications"
              onMore={() => void list.fetchNextPage()}
            />
          </div>
        ) : null}
      </div>
    </div>
  );
}
