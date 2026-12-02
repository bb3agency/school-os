"use client";

import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { LoadingState } from "@/components/ui/LoadingState";
import { RetryFailed } from "@/lib/bff/retry-failed";
import type { Loadable } from "@/lib/loadable";

/** Loading, not available, error or the content of one query (subjects screens). */
export function LoadGate<T>({
  data,
  children,
}: {
  data: Loadable<T>;
  children: (value: T) => ReactNode;
}) {
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  if (data.status === "loading") return <LoadingState label={tc("loading")} />;
  if (data.status === "unavailable") {
    return (
      <Alert tone="info" title={tc("notAvailableYetTitle")}>
        {tc("notAvailableYetBody")}
      </Alert>
    );
  }
  if (data.status === "error") {
    return (
      <Alert tone="danger" title={tc("loadErrorTitle")}>
        <p>{data.reason ? te(`load.${data.reason}`) : tc("loadErrorBody")}</p>
        {data.reason ? null : <RetryFailed />}
      </Alert>
    );
  }
  return <>{children(data.data)}</>;
}
