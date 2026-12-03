"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button, buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { PageHeader } from "@/components/ui/PageHeader";
import { Link } from "@/i18n/navigation";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { defaultNavigate, type Navigate } from "@/lib/bff/session-client";
import { StepUpCancelledError } from "@/lib/bff/step-up";

const UUID = /^[0-9a-f-]{36}$/;
const CHALLENGE = /^[A-Za-z0-9_-]{43}$/;

type State = { at: "asking" } | { at: "cancelled" } | { at: "failed"; error: unknown };

/**
 * The operator console's half of opening a school (ADR-0080 decision 11; docs/16 §5.15). The
 * school's host sent the browser here with the SHA-256 of a secret it keeps. "Confirm it's you"
 * asks for the password and code when needed, the control plane signs, and the browser goes back
 * with the hand-over in the fragment, which no server sees. It works once, for 60 seconds, in this
 * browser only, so doing it without another press gives nothing to whoever made the link.
 */
export function OpenSchoolScreen({
  requestId,
  challenge,
  navigate = defaultNavigate,
}: {
  requestId: string;
  challenge: string;
  /** Tests inject navigation. */
  navigate?: Navigate;
}) {
  const t = useTranslations("platform.breakGlass.open");
  const tb = useTranslations("platform.breakGlass");
  const tn = useTranslations("platform.nav");
  const api = useBffClient("operator");
  const usable = UUID.test(requestId) && CHALLENGE.test(challenge);
  const [state, setState] = useState<State>({ at: "asking" });
  const started = useRef(false);

  const open = useCallback(async () => {
    setState({ at: "asking" });
    try {
      const handover = await unwrap(
        api.POST("/api/v1/platform/break-glass-requests/{request_id}/handover", {
          params: { path: { request_id: requestId } },
          body: { challenge },
        }),
      );
      navigate(`${handover.redeem_url}#assertion=${encodeURIComponent(handover.assertion)}`);
    } catch (error) {
      setState(
        error instanceof StepUpCancelledError ? { at: "cancelled" } : { at: "failed", error },
      );
    }
  }, [api, challenge, navigate, requestId]);

  useEffect(() => {
    if (!usable || started.current) return;
    started.current = true;
    void open();
  }, [open, usable]);

  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        breadcrumb={[
          { label: tn("dashboard"), href: "/platform" },
          { label: tb("title"), href: "/platform/break-glass" },
          { label: t("title") },
        ]}
      />
      <Card>
        <div className="max-w-xl space-y-4">
          {!usable ? (
            <Alert tone="danger" live>
              {t("badLink")}
            </Alert>
          ) : null}
          {usable && state.at === "asking" ? (
            <p role="status" className="text-ink-muted">
              {t("asking")}
            </p>
          ) : null}
          {state.at === "cancelled" ? (
            <Alert tone="info" live>
              {t("cancelled")}
            </Alert>
          ) : null}
          {state.at === "failed" ? (
            <ApiErrorAlert error={state.error} namespace="platform.breakGlass" />
          ) : null}
          <div className="flex flex-wrap gap-3">
            {usable && state.at !== "asking" ? (
              <Button onClick={() => void open()}>{t("again")}</Button>
            ) : null}
            <Link href="/platform/break-glass" className={buttonClasses("secondary")}>
              {t("back")}
            </Link>
          </div>
        </div>
      </Card>
    </div>
  );
}
