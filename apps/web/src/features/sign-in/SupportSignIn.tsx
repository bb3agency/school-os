"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { ApiError } from "@/lib/bff/query";
import { goTo, postSignIn } from "./client";
import { SignInHeading } from "./SignInShell";

/**
 * The hand-over from the operator console: `/support-sign-in#assertion=…` (FR-ACC-086). Read once
 * and taken out of the address at once, so it is in no server log and no history entry.
 */
function takeAssertion(): string {
  const value = new URLSearchParams(window.location.hash.slice(1)).get("assertion") ?? "";
  window.history.replaceState(window.history.state, "", window.location.pathname);
  return value;
}

/** Where a refused hand-over goes: the BFF's own page, which says why (codes only). */
function refusedNext(error: unknown): string | null {
  const next = error instanceof ApiError ? (error.problem as { next?: unknown }).next : undefined;
  return typeof next === "string" ? next : null;
}

/** /support-sign-in: SchoolOS support enters a school with its approval, read-only. */
export function SupportSignIn() {
  const t = useTranslations("signIn.support");
  const tc = useTranslations("common");
  const assertion = useRef<string | null>(null);
  const [offline, setOffline] = useState(false);

  const redeem = useCallback(() => {
    setOffline(false);
    postSignIn<{ next: string }>("support/redeem", { assertion: assertion.current ?? "" }).then(
      ({ next }) => goTo(next),
      (error: unknown) => {
        const next = refusedNext(error);
        if (next) goTo(next);
        else setOffline(true);
      },
    );
  }, []);
  useEffect(() => {
    if (assertion.current !== null) return;
    assertion.current = takeAssertion();
    redeem();
  }, [redeem]);

  if (offline) {
    return (
      <div className="space-y-4">
        <SignInHeading title={t("title")} />
        <Alert tone="danger" live>
          {t("offline")}
        </Alert>
        <Button variant="secondary" onClick={redeem}>
          {tc("retry")}
        </Button>
      </div>
    );
  }
  return (
    <>
      <SignInHeading title={t("title")} />
      <p role="status" className="text-ink-muted">
        {t("opening")}
      </p>
    </>
  );
}
