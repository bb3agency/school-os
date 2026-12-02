"use client";

import { useTranslations } from "next-intl";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { cn } from "@/lib/cn";
import { NARROW_QUERY, useMediaQuery } from "@/lib/use-media-query";
import { Button } from "./Button";
import { Icon, type IconName } from "./Icon";

export type ToastTone = "success" | "info" | "warning";

export interface ToastAction {
  /** A verb: "Undo", "Open". */
  label: string;
  /**
   * Runs once. While a returned promise is pending the button says so and cannot be pressed
   * again; then the toast leaves. Handle a failure inside: `show` the same `id` again with what
   * went wrong and what to do.
   */
  onSelect: () => void | Promise<void>;
}

export interface ToastInput {
  title: string;
  body?: string;
  tone?: ToastTone;
  /** One thing to do about it. Never the only way: the screen offers the same action. */
  action?: ToastAction;
  /** Say it again in the same place ("Sending" becomes "Sent") instead of adding a toast. */
  id?: string;
}

interface Toast {
  id: string;
  title: string;
  tone: ToastTone;
  body?: string;
  action?: ToastAction;
  /** Goes up when the same toast says something new: its time starts again. */
  version: number;
}

interface ToastApi {
  /** Show a short confirmation of a background result ("Receipt sent on WhatsApp"). */
  show: (toast: ToastInput) => string;
  dismiss: (id: string) => void;
}

const ToastContext = createContext<ToastApi | null>(null);

/** Outside a provider (tests, pages outside the console) toasts are silently dropped. */
const NOOP: ToastApi = { show: () => "", dismiss: () => undefined };

export function useToast(): ToastApi {
  return useContext(ToastContext) ?? NOOP;
}

/** How long a toast stays when nothing holds it (hover, focus or a hidden tab pause it). */
export const TOAST_MS = 6000;
/** A toast with something to press stays longer. */
export const TOAST_ACTION_MS = 12_000;
/** At once on screen; the rest wait their turn, so no result is ever lost. */
const VISIBLE = 3;
const VISIBLE_PHONE = 1;
/** Moves the keyboard to the newest toast (no browser uses F8 on a page). */
export const TOAST_KEY = "F8";

const tones: Record<ToastTone, { box: string; icon: IconName }> = {
  success: { box: "border-positive-border bg-success-soft text-success-ink", icon: "checkCircle" },
  info: { box: "border-info-border bg-info-soft text-info-ink", icon: "info" },
  warning: { box: "border-warning-border bg-warning-soft text-warning-ink", icon: "alert" },
};

function ToastCard({
  toast,
  held,
  onDismiss,
}: {
  toast: Toast;
  held: boolean;
  onDismiss: (id: string, version?: number) => void;
}) {
  const t = useTranslations("ui.toast");
  const [working, setWorking] = useState(false);
  const { id, version } = toast;
  const full = toast.action ? TOAST_ACTION_MS : TOAST_MS;
  const left = useRef(full);

  useEffect(() => {
    left.current = full;
  }, [full, version]);

  // Counts down only while nothing holds the stack; a resumed toast keeps what was left.
  useEffect(() => {
    if (held || working) return;
    const from = Date.now();
    const timer = window.setTimeout(() => onDismiss(id), Math.max(0, left.current));
    return () => {
      window.clearTimeout(timer);
      left.current -= Date.now() - from;
    };
  }, [held, working, onDismiss, id, version]);

  async function act(action: ToastAction) {
    setWorking(true);
    try {
      await action.onSelect();
    } finally {
      setWorking(false);
      // Not when the action already said something new in this toast.
      onDismiss(id, version);
    }
  }

  const tone = tones[toast.tone];
  return (
    <div
      data-toast={id}
      className={cn(
        "bar-in flex items-start gap-3 rounded-lg border p-3 text-sm shadow-popover",
        tone.box,
      )}
    >
      <Icon name={tone.icon} className="mt-0.5 size-4.5 shrink-0" />
      <div className="min-w-0 flex-1 break-anywhere">
        <p className="font-semibold">{toast.title}</p>
        {toast.body ? <p className="mt-0.5">{toast.body}</p> : null}
        {toast.action ? (
          <>
            <Button
              variant="secondary"
              size="sm"
              className="mt-2"
              loading={working}
              disabled={working}
              data-toast-action=""
              onClick={() => toast.action && void act(toast.action)}
            >
              {toast.action.label}
            </Button>
            <span className="sr-only">{t("reach", { key: TOAST_KEY })}</span>
          </>
        ) : null}
      </div>
      <button
        type="button"
        onClick={() => onDismiss(id)}
        aria-label={t("dismiss")}
        className="-m-1 inline-flex size-7 shrink-0 items-center justify-center rounded-md hover:bg-surface/60 pointer-coarse:size-11"
      >
        <Icon name="close" className="size-4" />
      </button>
    </div>
  );
}

/** Hover, focus inside, or a hidden tab holds every toast (WCAG 2.2.1: enough time). */
function useHeld(region: HTMLElement | null, count: number): boolean {
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [hidden, setHidden] = useState(false);
  useEffect(() => {
    if (!region) return;
    const over = () => setHovered(true);
    const out = () => setHovered(false);
    const focusIn = () => setFocused(true);
    const focusOut = (event: FocusEvent) =>
      setFocused(region.contains(event.relatedTarget as Node | null));
    region.addEventListener("pointerover", over);
    region.addEventListener("pointerleave", out);
    region.addEventListener("focusin", focusIn);
    region.addEventListener("focusout", focusOut);
    return () => {
      region.removeEventListener("pointerover", over);
      region.removeEventListener("pointerleave", out);
      region.removeEventListener("focusin", focusIn);
      region.removeEventListener("focusout", focusOut);
    };
  }, [region]);
  useEffect(() => {
    const onChange = () => setHidden(document.visibilityState === "hidden");
    document.addEventListener("visibilitychange", onChange);
    return () => document.removeEventListener("visibilitychange", onChange);
  }, []);
  // A card that leaves from under the pointer or the focus sends no leave event: read again.
  useEffect(() => {
    if (!region) return;
    const frame = window.requestAnimationFrame(() => {
      if (!region.contains(document.activeElement)) setFocused(false);
      if (!region.matches(":hover")) setHovered(false);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [region, count]);
  return hovered || focused || hidden;
}

/**
 * Toasts (owner decision 2026-10-18; docs/17 §5.5): a CSS-only, CSP-safe status region for
 * results of background work and for "Undo". One polite `role="status"` region (always in the
 * DOM, so screen readers hear new toasts). Three at once (one on a phone), the rest wait their
 * turn. Six seconds each, twelve with an action; hover, focus and a hidden tab hold them all.
 * F8 moves the keyboard to the newest one and closing it gives the focus back. Form errors
 * never go here: they stay inline with an error summary. Mounted once by the console shell.
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const t = useTranslations("ui.toast");
  const [toasts, setToasts] = useState<readonly Toast[]>([]);
  const [region, setRegion] = useState<HTMLElement | null>(null);
  const nextId = useRef(1);
  const before = useRef<HTMLElement | null>(null);
  const phone = useMediaQuery(NARROW_QUERY);
  const held = useHeld(region, toasts.length);

  const dismiss = useCallback(
    (id: string, version?: number) => {
      const card = region?.querySelector(`[data-toast="${CSS.escape(id)}"]`);
      const hadFocus = card?.contains(document.activeElement) ?? false;
      setToasts((current) => {
        const next = current.filter(
          (toast) => toast.id !== id || (version !== undefined && toast.version !== version),
        );
        return next.length === current.length ? current : next;
      });
      const back = before.current;
      if (hadFocus && back?.isConnected) back.focus();
    },
    [region],
  );

  const show = useCallback((input: ToastInput) => {
    const id = input.id ?? `toast-${nextId.current}`;
    nextId.current += 1;
    setToasts((current) => {
      const found = current.find((toast) => toast.id === id);
      const toast: Toast = {
        id,
        title: input.title,
        tone: input.tone ?? "success",
        version: (found?.version ?? 0) + 1,
        ...(input.body ? { body: input.body } : {}),
        ...(input.action ? { action: input.action } : {}),
      };
      return found ? current.map((one) => (one.id === id ? toast : one)) : [...current, toast];
    });
    return id;
  }, []);

  useEffect(() => {
    if (!region || toasts.length === 0) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === TOAST_KEY) {
        const cards = region.querySelectorAll<HTMLElement>("[data-toast]");
        const card = cards[cards.length - 1];
        const target =
          card?.querySelector<HTMLElement>("[data-toast-action]") ??
          card?.querySelector<HTMLElement>("button");
        if (!target) return;
        event.preventDefault();
        if (!region.contains(document.activeElement)) {
          before.current =
            document.activeElement instanceof HTMLElement ? document.activeElement : null;
        }
        target.focus();
      } else if (event.key === "Escape" && region.contains(document.activeElement)) {
        const card = document.activeElement?.closest<HTMLElement>("[data-toast]");
        if (card?.dataset.toast) dismiss(card.dataset.toast);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [region, toasts.length, dismiss]);

  const api = useMemo<ToastApi>(() => ({ show, dismiss: (id) => dismiss(id) }), [show, dismiss]);
  const visible = toasts.slice(0, phone ? VISIBLE_PHONE : VISIBLE);
  const waiting = toasts.length - visible.length;

  return (
    <ToastContext.Provider value={api}>
      {children}
      <section
        ref={setRegion}
        role="status"
        aria-live="polite"
        aria-label={t("region")}
        className="toast-region"
        data-print="hide"
      >
        {visible.map((toast) => (
          <ToastCard key={toast.id} toast={toast} held={held} onDismiss={dismiss} />
        ))}
        {waiting > 0 ? (
          <p
            aria-hidden="true"
            className="self-end rounded-full border border-border bg-surface px-2.5 py-0.5 text-xs text-ink-muted shadow-popover"
          >
            {t("waiting", { count: waiting })}
          </p>
        ) : null}
      </section>
    </ToastContext.Provider>
  );
}
