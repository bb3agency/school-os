"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, LazyMotion, m } from "motion/react";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { Icon } from "@/components/ui/Icon";
import { LoadingState } from "@/components/ui/LoadingState";
import { Link } from "@/i18n/navigation";
import { PASSIVE_HEADER } from "@/lib/bff/fetch";
import { pollFailed, unwrap, useApiMutation, useBffClient } from "@/lib/bff/query";
import { EASE_OUT, loadMotionFeatures, seconds } from "@/lib/motion";
import { Presence } from "@/lib/presence";
import { bellPollDelay, NOTIFICATION_KEYS, notificationHref, type Notification } from "./data";
import { NotificationDays } from "./NotificationItem";

const LATEST = 8;
const POPOVER_EASE = [...EASE_OUT] as [number, number, number, number];

/** Mark one notification read (opening it) and refresh the badge and lists. */
export function useMarkRead() {
  const api = useBffClient("staff");
  return useApiMutation(
    (id: string) =>
      unwrap(
        api.POST("/api/v1/notifications/{notification_id}/read", {
          params: { path: { notification_id: id } },
        }),
      ),
    { invalidate: [NOTIFICATION_KEYS.all] },
  );
}

export function useMarkAllRead() {
  const api = useBffClient("staff");
  return useApiMutation(() => unwrap(api.POST("/api/v1/notifications/read-all")), {
    invalidate: [NOTIFICATION_KEYS.all],
  });
}

/**
 * The bell in the header (FR-NOT-001): unread count, polled in the background without
 * counting as activity (the idle lock still works on an unattended PC), every minute with
 * exponential backoff on failures, paused while the tab is hidden. Opens a panel with the
 * latest notifications by day, each with its topic, its link and "Mark as read" (disclosure pattern: button + region; Escape or a click outside
 * closes it and focus returns to the bell).
 */
export function NotificationBell() {
  const t = useTranslations("notifications");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const panelId = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const wrapperRef = useRef<HTMLDivElement>(null);
  const failures = useRef(0);
  const [open, setOpen] = useState(false);

  const unread = useQuery({
    queryKey: NOTIFICATION_KEYS.unread,
    queryFn: async () => {
      try {
        const result = await unwrap(
          api.GET("/api/v1/notifications/unread-count", {
            headers: { [PASSIVE_HEADER]: "1" },
          }),
        );
        failures.current = 0;
        // A body without a count (an old API or a proxy page) shows no badge rather than
        // failing the query: TanStack Query rejects undefined data.
        return typeof result.count === "number" ? result.count : 0;
      } catch (error) {
        failures.current += 1;
        throw error;
      }
    },
    retry: false,
    refetchOnWindowFocus: true,
    refetchIntervalInBackground: false,
    refetchInterval: (query) => {
      // Signed out, no access (e.g. the school is paused), gone or not offered here: stop
      // polling. A transient failure keeps it going, with the back-off (XO-08).
      if (pollFailed(query.state)) return false;
      return bellPollDelay(failures.current);
    },
  });
  const latest = useQuery({
    queryKey: NOTIFICATION_KEYS.latest,
    queryFn: async () =>
      (await unwrap(api.GET("/api/v1/notifications", { params: { query: { limit: LATEST } } })))
        .data,
    enabled: open,
    retry: false,
  });
  const markRead = useMarkRead();
  const markAll = useMarkAllRead();

  // Escape (keyboard) closes at once, never animated (docs/17 §5.5): a new presence key
  // unmounts the panel without its exit. A click elsewhere or on the bell lets it fade out.
  const [presence, setPresence] = useState(0);
  const close = useCallback((returnFocus: boolean) => {
    setOpen(false);
    if (returnFocus) {
      setPresence((value) => value + 1);
      buttonRef.current?.focus();
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close(true);
    };
    const onPointer = (event: PointerEvent) => {
      if (!wrapperRef.current?.contains(event.target as Node)) close(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open, close]);

  const count = unread.data ?? 0;
  const label =
    unread.data === undefined ? t("bellLabel") : t("bellLabelCount", { count: unread.data });

  function openItem(item: Notification) {
    if (item.read_at === null) markRead.mutate(item.id);
    if (notificationHref(item)) setOpen(false);
  }

  return (
    <div ref={wrapperRef} className="relative" data-print="hide">
      <button
        ref={buttonRef}
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={label}
        onClick={() => {
          if (!open) void queryClient.invalidateQueries({ queryKey: NOTIFICATION_KEYS.latest });
          setOpen((value) => !value);
        }}
        className="pressable relative inline-flex size-10 items-center justify-center rounded-full border border-border-soft bg-surface text-ink hover:bg-surface-muted pointer-coarse:size-11"
      >
        <svg
          aria-hidden="true"
          viewBox="0 0 24 24"
          className="size-5"
          fill="none"
          stroke="currentColor"
          strokeWidth={2}
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.94 1.94 0 0 0 3.4 0" />
        </svg>
        {count > 0 ? (
          <span
            aria-hidden="true"
            className="absolute -top-1.5 -right-1.5 min-w-5 rounded-full bg-danger px-1 text-center text-xs leading-5 font-semibold text-white tabular-nums"
          >
            {count > 99 ? "99+" : count}
          </span>
        ) : null}
      </button>
      {/* Screen readers hear new notifications without opening the panel. */}
      <span className="sr-only" role="status" aria-live="polite">
        {unread.data ? t("unreadCount", { count: unread.data }) : ""}
      </span>
      {/* The panel grows out of the bell (origin top right): 150ms fade and scale from 0.97.
          It exists only after a click, so Motion never server-renders a style attribute
          (CSP, SEC-010). */}
      {/* Self-contained (the console's MotionProvider already loaded these features). */}
      <LazyMotion features={loadMotionFeatures} strict>
        <AnimatePresence key={presence}>
          {open ? (
            <Presence key="panel">
              {(exiting) => (
                <m.section
                  // While it fades out it takes no focus and no clicks (docs/17 §5.5).
                  inert={exiting}
                  id={panelId}
                  aria-label={t("panelLabel")}
                  initial={{ opacity: 0, transform: "scale(0.97)" }}
                  animate={{ opacity: 1, transform: "scale(1)" }}
                  exit={{ opacity: 0, transform: "scale(0.97)" }}
                  transition={{ duration: seconds("quick"), ease: POPOVER_EASE }}
                  className="absolute right-0 z-20 mt-2 w-[min(24rem,calc(100vw-2rem))] origin-top-right rounded-xl border border-border bg-surface p-4 text-ink shadow-popover max-sm:fixed max-sm:inset-x-4 max-sm:w-auto max-sm:origin-top"
                >
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <h2 className="text-base font-semibold">{t("title")}</h2>
                    {count > 0 ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => markAll.mutate(undefined)}
                        disabled={markAll.isPending}
                      >
                        {t("markAllRead")}
                      </Button>
                    ) : null}
                  </div>
                  {latest.isPending ? (
                    <LoadingState label={t("loading")} />
                  ) : latest.isError ? (
                    <div className="space-y-3">
                      <ApiErrorAlert error={latest.error} namespace="notifications" />
                      <Button variant="secondary" size="sm" onClick={() => void latest.refetch()}>
                        <Icon name="refresh" className="size-4" />
                        {tc("retry")}
                      </Button>
                    </div>
                  ) : latest.data.length === 0 ? (
                    <EmptyState plain icon="bell" title={t("empty")} body={t("emptyBody")} />
                  ) : (
                    <div className="max-h-[60vh] space-y-4 overflow-y-auto overscroll-contain">
                      <NotificationDays
                        rows={latest.data}
                        idPrefix={panelId}
                        headingLevel={3}
                        onOpen={openItem}
                        onRead={(item) => markRead.mutate(item.id)}
                      />
                    </div>
                  )}
                  <ApiErrorAlert error={markRead.error ?? markAll.error} />
                  <p className="mt-2 border-t border-border pt-2 text-sm">
                    <Link
                      href="/notifications"
                      onClick={() => setOpen(false)}
                      className="font-semibold text-primary underline"
                    >
                      {t("seeAll")}
                    </Link>
                  </p>
                </m.section>
              )}
            </Presence>
          ) : null}
        </AnimatePresence>
      </LazyMotion>
    </div>
  );
}
