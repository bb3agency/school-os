"use client";

import { useTranslations } from "next-intl";
import { Icon } from "@/components/ui/Icon";
import { SwipeActions } from "@/components/ui/SwipeActions";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import {
  groupByDay,
  notificationHref,
  recentDays,
  sameKindTogether,
  topicOf,
  type Notification,
} from "./data";

/**
 * One notification: what it is about (topic and icon), its title and text, the time, an unread
 * marker, a link to the screen it speaks of and "Mark as read" while it is unread (a button; on
 * a phone also by swiping the row left). Opening the link marks it read.
 */
export function NotificationItem({
  item,
  onOpen,
  onRead,
}: {
  item: Notification;
  /** The link was followed. */
  onOpen: (item: Notification) => void;
  onRead: (item: Notification) => void;
}) {
  const t = useTranslations("notifications");
  const href = notificationHref(item);
  const unread = item.read_at === null;
  const topic = topicOf(item);
  const when = formatDateTime(item.created_at) ?? "";
  const text = (
    <>
      <span className={cn("block", unread && "font-semibold")}>
        {unread ? <span className="sr-only">{t("unread")}: </span> : null}
        {item.title}
      </span>
      {/* Which task or circular: more use than the words that go with every one of them. */}
      <span className={cn("block text-sm", item.about ? "text-ink" : "text-ink-muted")}>
        {item.about ?? item.body}
      </span>
      <span className="block text-xs text-ink-subtle">
        {t(`topic.${topic.id}`)} · <span className="num">{when}</span>
      </span>
    </>
  );
  return (
    <SwipeActions
      name={item.title}
      actions={
        unread
          ? [{ id: "read", label: t("markRead"), icon: "check", onSelect: () => onRead(item) }]
          : []
      }
    >
      <div className="flex min-w-0 items-start gap-2 break-anywhere" lang={item.language}>
        <span
          className={cn(
            "relative mt-1 flex size-8 shrink-0 items-center justify-center rounded-lg",
            unread ? "bg-accent-soft text-accent" : "bg-surface-muted text-ink-muted",
          )}
        >
          <Icon name={topic.icon} className="size-4" />
          {unread ? (
            <span
              aria-hidden="true"
              className="absolute -top-0.5 -right-0.5 size-2.5 rounded-full border-2 border-surface bg-accent"
            />
          ) : null}
        </span>
        {href ? (
          <Link
            href={href}
            onClick={() => onOpen(item)}
            className="block min-w-0 flex-1 rounded-md p-1 hover:bg-surface-muted"
          >
            {text}
          </Link>
        ) : (
          <div className="min-w-0 flex-1 p-1">{text}</div>
        )}
      </div>
    </SwipeActions>
  );
}

/** Many notices of one kind on a day: one line with how many and what about, that opens. */
function SameKind({
  items,
  onOpen,
  onRead,
}: {
  items: readonly Notification[];
  onOpen: (item: Notification) => void;
  onRead: (item: Notification) => void;
}) {
  const t = useTranslations("notifications");
  const first = items[0];
  if (!first) return null;
  const unread = items.filter((item) => item.read_at === null);
  const topic = topicOf(first);
  const about = items
    .map((item) => item.about)
    .filter(Boolean)
    .join(", ");
  return (
    <details className="group/kind">
      <summary className="flex min-h-11 cursor-pointer list-none items-start gap-2 rounded-md hover:bg-surface-muted [&::-webkit-details-marker]:hidden">
        <span
          className={cn(
            "mt-1 flex size-8 shrink-0 items-center justify-center rounded-lg",
            unread.length > 0 ? "bg-accent-soft text-accent" : "bg-surface-muted text-ink-muted",
          )}
        >
          <Icon name={topic.icon} className="size-4" />
        </span>
        <span className="min-w-0 flex-1 p-1 break-anywhere" lang={first.language}>
          <span className={cn("block", unread.length > 0 && "font-semibold")}>
            {t("sameKind", { title: first.title, count: items.length })}
          </span>
          {/* Opened, each notice below says its own: the digest would only repeat it, cut off. */}
          {about ? (
            <span className="line-clamp-2 text-sm text-ink-muted group-open/kind:hidden">
              {about}
            </span>
          ) : null}
          {unread.length > 0 ? (
            <span className="num block text-xs text-ink-subtle">
              {t("sameKindUnread", { count: unread.length })}
            </span>
          ) : null}
        </span>
        <Icon
          name="chevronDown"
          className="mt-3 size-4 shrink-0 text-ink-muted group-open/kind:rotate-180"
        />
      </summary>
      {unread.length > 1 ? (
        <button
          type="button"
          onClick={() => unread.forEach(onRead)}
          className="ms-10 min-h-8 rounded-md px-1 text-sm font-semibold text-primary hover:underline pointer-coarse:min-h-11"
        >
          {t("sameKindRead", { count: unread.length })}
        </button>
      ) : null}
      <ul className="ms-4 divide-y divide-border border-s border-border ps-3">
        {items.map((item) => (
          <li key={item.id} className="py-2">
            <NotificationItem item={item} onOpen={onOpen} onRead={onRead} />
          </li>
        ))}
      </ul>
    </details>
  );
}

/** Newest first, under a heading for each day (today and yesterday by name). */
export function NotificationDays({
  rows,
  idPrefix,
  headingLevel,
  onOpen,
  onRead,
}: {
  rows: readonly Notification[];
  idPrefix: string;
  headingLevel: 2 | 3;
  onOpen: (item: Notification) => void;
  onRead: (item: Notification) => void;
}) {
  const t = useTranslations("notifications");
  const { today, yesterday } = recentDays();
  const Heading = headingLevel === 2 ? "h2" : "h3";
  return groupByDay(rows).map((group, index) => {
    const headingId = `${idPrefix}-day-${index}`;
    return (
      <section key={group.day || index} aria-labelledby={headingId}>
        <Heading id={headingId} className="num mb-1 text-xs font-semibold text-ink-muted">
          {group.day === today
            ? t("today", { date: group.day })
            : group.day === yesterday
              ? t("yesterday", { date: group.day })
              : group.day}
        </Heading>
        <ul className="divide-y divide-border">
          {sameKindTogether(group.items).map((items) =>
            items.length > 1 ? (
              <li key={items[0]?.id} className="py-2">
                <SameKind items={items} onOpen={onOpen} onRead={onRead} />
              </li>
            ) : (
              items.map((item) => (
                <li key={item.id} className="py-2">
                  <NotificationItem item={item} onOpen={onOpen} onRead={onRead} />
                </li>
              ))
            ),
          )}
        </ul>
      </section>
    );
  });
}
