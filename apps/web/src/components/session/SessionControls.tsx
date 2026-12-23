"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Avatar } from "@/components/ui/Avatar";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/cn";
import { deviceDraftKeys } from "@/lib/device-drafts";
import { hasUnsavedChanges } from "@/features/sheets/unsaved";
import {
  ACTIVITY_EVENT,
  defaultNavigate,
  homeOf,
  keepAlive,
  leaveSession,
  loadSessionInfo,
  onSessionDoubt,
  pageSession,
  SESSION_INFO_EVENT,
  sessionEnded,
  signOut,
  type Navigate,
  type SessionInfo,
  type SessionKind,
} from "@/lib/bff/session-client";

/** Warn this long before the idle timeout signs the user out. */
export const IDLE_WARNING_MS = 120_000;
/** A server deadline this close is treated as reached (clock and network slack). */
const RECHECK_SLACK_MS = 5_000;
/** While the server cannot be reached, ask again this often (and as soon as back online). */
export const IDLE_RETRY_MS = 30_000;
const RETRY_MS = IDLE_RETRY_MS;

/** Add reason=idle to our own signed-out page (a support IdP's end-session URL is left alone). */
function idleTarget(target: string): string {
  if (!target.startsWith("/signed-out")) return target;
  return `${target}${target.includes("?") ? "&" : "?"}reason=idle`;
}

function signedOut(kind: SessionKind): string {
  return kind === "staff" ? "/signed-out" : `/signed-out?kind=${kind}`;
}

function signedOutIdle(kind: SessionKind): string {
  return idleTarget(signedOut(kind));
}

export interface SessionControlsProps {
  kind: SessionKind;
  displayName?: string | null;
  tone?: "light" | "dark";
  /** Tests inject navigation; the app leaves the page. */
  navigate?: Navigate;
  /**
   * "header" (default): one row for the top bars outside the consoles, with the idle
   * warning. "sidebar": the account area at the foot of the console sidebar (docs/17 §5.2);
   * the console mounts the idle warning once itself (AppShell `session`).
   */
  variant?: "header" | "sidebar";
  /** Sidebar variant: the person's role(s), already translated (optional second line). */
  role?: string | null;
}

/**
 * Controls for a signed-in session (docs/07 §5.2): who is signed in, a visible "Lock now"
 * button for shared office PCs, and (header variant) the idle-timeout warning.
 */
export function SessionControls({
  kind,
  displayName,
  tone = "light",
  navigate = defaultNavigate,
  variant = "header",
  role = null,
}: SessionControlsProps) {
  const t = useTranslations("auth");
  const ts = useTranslations("shell");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const hintId = useId();

  const lock = useCallback(async () => {
    // FR-QA5-196: locking drops what is not saved yet (also attendance waiting on this device to
    // be sent); a teacher who locks the office PC mid-entry is asked first, never the idle timeout.
    if (
      (hasUnsavedChanges() || deviceDraftKeys().length > 0) &&
      !window.confirm(t("lockUnsaved"))
    ) {
      return;
    }
    setBusy(true);
    setFailed(false);
    try {
      await signOut(kind, navigate);
    } catch {
      setFailed(true);
      setBusy(false);
    }
  }, [kind, navigate, t]);

  const lockLabel = busy ? t("signingOut") : kind === "staff" ? t("lockNow") : t("signOut");
  const dark = tone === "dark";

  if (variant === "sidebar") {
    const shortLock = busy ? lockLabel : kind === "staff" ? t("lock") : t("signOut");
    const who = (
      <>
        <Avatar name={displayName ?? ""} decorative />
        <span className="min-w-0 flex-1 collapsed:sr-only">
          <span className="sr-only">{t("signedInAs", { name: displayName ?? "" })}</span>
          <span
            aria-hidden="true"
            className={cn(
              "block text-sm leading-4.5 font-semibold break-anywhere",
              dark ? "text-platform-ink" : "text-ink",
            )}
          >
            {displayName}
          </span>
          {role ? (
            <span
              className={cn(
                "block text-xs leading-4",
                dark ? "text-platform-muted" : "text-ink-subtle",
              )}
            >
              {role}
            </span>
          ) : null}
          {kind === "support" ? null : <span className="sr-only">{ts("account")}</span>}
        </span>
      </>
    );
    return (
      <section aria-label={ts("account")} data-print="hide">
        {/* A basis for the name: when the lock button's word is long (Telugu), it goes under the
            name instead of squeezing it a few letters a line (FR-QA5-242). */}
        <div className="flex flex-wrap items-center gap-1 collapsed:flex-col">
          {displayName && kind !== "support" ? (
            <Link
              href={kind === "operator" ? "/platform/account" : "/account"}
              data-tooltip={ts("account")}
              className={cn(
                "flex min-h-10 min-w-0 flex-[1_1_8rem] items-center gap-2 rounded-md px-1 py-0.5 transition-colors",
                "collapsed:flex-none collapsed:justify-center pointer-coarse:min-h-11",
                dark ? "hover:bg-platform-hover" : "hover:bg-surface-muted",
              )}
            >
              {who}
            </Link>
          ) : displayName ? (
            <div className="flex min-w-0 flex-[1_1_8rem] items-center gap-2 px-1 collapsed:flex-none collapsed:justify-center collapsed:px-0">
              {who}
            </div>
          ) : null}
          <button
            type="button"
            onClick={() => void lock()}
            disabled={busy}
            // The whole name; the button shows its first word.
            aria-label={lockLabel}
            aria-describedby={hintId}
            data-tooltip={lockLabel}
            className={cn(
              "flex min-h-10 shrink-0 items-center justify-center gap-1.5 rounded-md border px-2.5 text-sm font-semibold transition-colors disabled:opacity-60",
              "collapsed:w-10 collapsed:px-0 pointer-coarse:min-h-11",
              displayName ? undefined : "flex-1",
              dark
                ? "border-platform-hover text-platform-ink hover:bg-platform-hover"
                : "border-border-soft bg-surface text-ink hover:bg-surface-muted",
            )}
          >
            <Icon name="lock" className="size-4" />
            <span className="collapsed:sr-only">{shortLock}</span>
          </button>
        </div>
        <span id={hintId} className="sr-only">
          {t("lockNowHint")}
        </span>
        {failed ? (
          <p
            role="alert"
            className={cn(
              "mt-2 text-sm break-anywhere",
              dark ? "text-platform-ink" : "text-danger",
            )}
          >
            {t("signOutFailed")}
          </p>
        ) : null}
      </section>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-3" data-print="hide">
      {displayName ? (
        <p className={cn("text-sm", tone === "dark" ? "text-platform-ink" : "text-ink-muted")}>
          {t("signedInAs", { name: displayName })}
        </p>
      ) : null}
      <Button
        variant="secondary"
        size="sm"
        onClick={() => void lock()}
        disabled={busy}
        aria-describedby={hintId}
      >
        {lockLabel}
      </Button>
      <span id={hintId} className="sr-only">
        {t("lockNowHint")}
      </span>
      {failed ? (
        <p
          role="alert"
          className={cn("text-sm", tone === "dark" ? "text-platform-ink" : "text-danger")}
        >
          {t("signOutFailed")}
        </p>
      ) : null}
      <IdleWarning kind={kind} navigate={navigate} />
    </div>
  );
}

/**
 * Open the question with the cursor on "Stay signed in". It comes up while people type, and typing
 * alone is no activity: the browser would put the cursor on the first button, so the next space or
 * Enter signed them out and what they had typed was gone (FR-QA5-012).
 */
function ask(dialog: HTMLDialogElement | null, stay: HTMLButtonElement | null): void {
  if (!dialog || dialog.open) return;
  dialog.showModal();
  stay?.focus();
}

/**
 * Native <dialog> shown 2 minutes before the idle timeout. "Stay signed in" slides the
 * server-side timeout; doing nothing signs the user out.
 * Every successful BFF call counts as activity (the server slides the timeout too).
 * Mount exactly one per page: the header SessionControls includes it; the consoles mount it
 * through AppShell's `session` slot.
 */
export function IdleWarning({
  kind,
  navigate = defaultNavigate,
}: {
  kind: SessionKind;
  navigate?: Navigate;
}) {
  const t = useTranslations("auth.idle");
  const ta = useTranslations("auth");
  const dialogRef = useRef<HTMLDialogElement>(null);
  const stayRef = useRef<HTMLButtonElement>(null);
  // The session's own idle timeout (the school's setting) arrives with the session info; the
  // server enforces it on every request, this only times the warning.
  const idleTimeoutRef = useRef(15 * 60_000);
  const absoluteRef = useRef(Number.POSITIVE_INFINITY);
  const [deadline, setDeadline] = useState<number | null>(null);
  // The server could not be reached (offline, 5xx) when the timer or "Stay signed in" asked.
  const [unreachable, setUnreachable] = useState(false);
  // "Sign out now" did not get through: the session is still alive.
  const [failed, setFailed] = useState(false);
  // "Stay signed in" was pressed while unreachable: the retry slides the session, not just reads.
  const wantsStayRef = useRef(false);
  const titleId = useId();
  const bodyId = useId();

  useEffect(() => {
    let cancelled = false;
    const apply = (info: SessionInfo) => {
      if (cancelled || !info.authenticated) return;
      idleTimeoutRef.current = info.idle_timeout_ms;
      const absolute = Date.parse(info.absolute_expires_at);
      if (Number.isFinite(absolute)) absoluteRef.current = absolute;
      setDeadline(Date.now() + info.expires_in_ms);
    };
    loadSessionInfo(kind)
      .then(apply)
      .catch(() => undefined);
    const onActivity = (event: Event) => {
      if ((event as CustomEvent<{ kind?: string }>).detail?.kind !== kind) return;
      setDeadline(Math.min(Date.now() + idleTimeoutRef.current, absoluteRef.current));
    };
    // Fresh facts (e.g. the school changed its idle timeout): time the new value (FR-TEN-012).
    const onInfo = (event: Event) => {
      const detail = (event as CustomEvent<{ kind?: string; info?: SessionInfo }>).detail;
      if (detail?.kind === kind && detail.info) apply(detail.info);
    };
    window.addEventListener(ACTIVITY_EVENT, onActivity);
    window.addEventListener(SESSION_INFO_EVENT, onInfo);
    return () => {
      cancelled = true;
      window.removeEventListener(ACTIVITY_EVENT, onActivity);
      window.removeEventListener(SESSION_INFO_EVENT, onInfo);
    };
  }, [kind]);

  const expire = useCallback(async () => {
    dialogRef.current?.close();
    try {
      await signOut(kind, (target) => navigate(idleTarget(target)));
    } catch {
      leaveSession(signedOutIdle(kind), navigate);
    }
  }, [kind, navigate]);

  /**
   * "Sign out now" is the person's own request, made while the session still has up to two
   * minutes to run and can be slid again. When it does not get through, the page must not go to
   * "You are signed out": it stays and says so, as "Lock now" does (FR-DDA-426).
   */
  const signOutNow = useCallback(async () => {
    setFailed(false);
    try {
      await signOut(kind, (target) => navigate(idleTarget(target)));
    } catch {
      setFailed(true);
    }
  }, [kind, navigate]);

  // "Lock now" in one tab, or somebody else signing in, also concerns the tabs that stayed open:
  // their names, marks and slips must not wait on the screen for the idle timeout (FR-ACC-048).
  useEffect(
    () =>
      onSessionDoubt(() => {
        loadSessionInfo(kind, { fresh: true })
          .then((info) => {
            const now = pageSession(kind, info);
            if (now === "ended") leaveSession(signedOut(kind), navigate);
            else if (now === "someone_else") leaveSession(homeOf(kind), navigate);
          })
          // Offline or a server error proves nothing; the timers ask again.
          .catch(() => undefined);
      }),
    [kind, navigate],
  );

  /**
   * "Stay signed in". Only a session the server says is gone (signed out, 401) leaves the page;
   * offline or a server error (5xx) keeps the session and the dialog with the connection notice,
   * and the retry below asks again (FR-UX-NAV-005).
   */
  const stay = useCallback(async () => {
    wantsStayRef.current = true;
    setFailed(false);
    try {
      const info = await keepAlive(kind);
      if (!info.authenticated) {
        leaveSession(signedOutIdle(kind), navigate);
        return;
      }
      wantsStayRef.current = false;
      setUnreachable(false);
      dialogRef.current?.close();
      setDeadline(Date.now() + info.expires_in_ms);
    } catch (error) {
      if (sessionEnded(error)) leaveSession(signedOutIdle(kind), navigate);
      else setUnreachable(true);
    }
  }, [kind, navigate]);

  /**
   * The session is shared by every tab (WS-02): another tab's calls slide it on the server, and
   * signing out there ends it. Before warning or signing out, read the server's deadline (a
   * read that does not slide it). Returns the later deadline when there is one, "ended" when
   * the session is gone (signed out or 401), "near" when it ends within `margin`, or
   * "unreachable" when the server cannot be read (offline, 5xx): never a reason to sign out.
   */
  const serverDeadline = useCallback(
    async (margin: number): Promise<number | "ended" | "near" | "unreachable"> => {
      try {
        const info = await loadSessionInfo(kind, { fresh: true });
        if (!info.authenticated) return "ended";
        if (info.expires_in_ms <= margin) return "near";
        idleTimeoutRef.current = info.idle_timeout_ms;
        return Date.now() + info.expires_in_ms;
      } catch (error) {
        return sessionEnded(error) ? "ended" : "unreachable";
      }
    },
    [kind],
  );

  /** While the server cannot be reached: ask again (every RETRY_MS and when back online). */
  const retry = useCallback(async () => {
    if (wantsStayRef.current) {
      await stay();
      return;
    }
    const later = await serverDeadline(RECHECK_SLACK_MS);
    if (later === "unreachable") return;
    setUnreachable(false);
    if (typeof later === "number") setDeadline(later);
    else void expire();
  }, [expire, serverDeadline, stay]);

  useEffect(() => {
    if (!unreachable) return;
    ask(dialogRef.current, stayRef.current);
    const timer = setInterval(() => void retry(), RETRY_MS);
    const onOnline = () => void retry();
    window.addEventListener("online", onOnline);
    return () => {
      clearInterval(timer);
      window.removeEventListener("online", onOnline);
    };
  }, [unreachable, retry]);

  useEffect(() => {
    if (deadline === null) return;
    const dialog = dialogRef.current;
    const untilWarning = deadline - IDLE_WARNING_MS - Date.now();
    if (untilWarning > 0 && dialog?.open) dialog.close();
    let stale = false;
    const warn = setTimeout(
      () =>
        void serverDeadline(IDLE_WARNING_MS + RECHECK_SLACK_MS).then((later) => {
          if (stale) return;
          if (later === "ended") void expire();
          else if (typeof later === "number") setDeadline(later);
          else {
            setFailed(false);
            ask(dialog, stayRef.current);
          }
        }),
      Math.max(0, untilWarning),
    );
    const end = setTimeout(
      () =>
        void serverDeadline(RECHECK_SLACK_MS).then((later) => {
          if (stale) return;
          if (typeof later === "number") setDeadline(later);
          // Offline or 5xx: keep the session, say so and try again (FR-UX-NAV-005).
          else if (later === "unreachable") setUnreachable(true);
          else void expire();
        }),
      Math.max(0, deadline - Date.now()),
    );
    return () => {
      stale = true;
      clearTimeout(warn);
      clearTimeout(end);
    };
  }, [deadline, expire, serverDeadline]);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      aria-describedby={bodyId}
      onCancel={(event) => {
        // Escape means "I'm here".
        event.preventDefault();
        void stay();
      }}
      className="m-auto w-[min(28rem,calc(100vw-2rem))] rounded-xl border border-border bg-surface p-0 text-ink shadow-popover"
    >
      <div className="space-y-2 p-5">
        <h2 id={titleId} className="text-lg font-semibold">
          {t("title")}
        </h2>
        <p id={bodyId} className="text-sm text-ink-muted">
          {unreachable ? t("unreachable") : t("body")}
        </p>
        {unreachable ? (
          <p role="status" className="text-sm font-semibold text-warning-ink">
            {t("retrying")}
          </p>
        ) : null}
        {failed ? (
          <p role="alert" className="text-sm break-anywhere text-danger">
            {ta("signOutFailed")}
          </p>
        ) : null}
      </div>
      <div className="dialog-footer flex flex-wrap justify-end gap-2 rounded-b-xl border-t border-border bg-surface-muted px-5 py-4">
        <Button variant="secondary" onClick={() => void signOutNow()}>
          {t("signOut")}
        </Button>
        <Button ref={stayRef} onClick={() => void stay()}>
          {t("stay")}
        </Button>
      </div>
    </dialog>
  );
}
