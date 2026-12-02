"use client";

import { useTranslations } from "next-intl";
import type { ComponentProps } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import type { OperatorAccess } from "./data";

/**
 * GET /platform/me failed, so the console does not know what the operator may open (FR-PLT-146):
 * say so and offer to try again. With `title` it is the whole page; without, a notice inside one.
 */
export function OperatorAccessError({
  access,
  title,
  breadcrumb,
}: {
  access: OperatorAccess;
  title?: string;
  breadcrumb?: ComponentProps<typeof PageHeader>["breadcrumb"];
}) {
  const t = useTranslations("platform.access");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  if (!access.failed) return null;
  const notice = (
    <>
      <Alert tone="danger" title={t("failedTitle")} live>
        {access.failed.reason ? te(`load.${access.failed.reason}`) : tc("loadErrorBody")}
      </Alert>
      <Button variant="secondary" onClick={access.retry} disabled={access.retrying}>
        {tc("retry")}
      </Button>
    </>
  );
  if (!title) return <div className="space-y-3">{notice}</div>;
  return (
    <div className="space-y-6">
      <PageHeader title={title} {...(breadcrumb ? { breadcrumb } : {})} />
      {notice}
    </div>
  );
}
