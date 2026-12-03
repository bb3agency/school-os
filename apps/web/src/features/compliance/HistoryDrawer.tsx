"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { Drawer } from "@/components/ui/Drawer";
import { LoadingState } from "@/components/ui/LoadingState";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Link } from "@/i18n/navigation";
import { useBffClient } from "@/lib/bff/query";
import { formatDate } from "@/lib/format";
import { COMPLIANCE_KEYS, fetchCertificate, type Certificate } from "./data";

/**
 * The earlier certificates of one (FR-COMP-005, FR-FIT-101): renewals and entries removed as
 * mistakes, newest first. An inspector asks whether the school was covered last year too.
 */
export function HistoryDrawer({
  certificate,
  onClose,
}: {
  certificate: Certificate | null;
  onClose: () => void;
}) {
  const t = useTranslations("compliance.history");
  const tc = useTranslations("common");
  const tf = useTranslations("compliance");
  const api = useBffClient("staff");
  const id = certificate?.id ?? "";
  const detail = useQuery({
    queryKey: COMPLIANCE_KEYS.one(id),
    queryFn: () => fetchCertificate(api, id),
    enabled: certificate !== null,
    retry: false,
  });
  const rows = detail.data?.history ?? [];
  return (
    <Drawer
      open={certificate !== null}
      onClose={onClose}
      title={t("title")}
      description={certificate?.kind_label}
      closeLabel={tc("close")}
    >
      {detail.isError ? (
        <ApiErrorAlert error={detail.error} namespace="compliance" />
      ) : !detail.data ? (
        <LoadingState label={tc("loading")} />
      ) : rows.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("empty")}</p>
      ) : (
        <ul className="divide-y divide-border">
          {rows.map((row) => (
            <li key={row.id} className="space-y-0.5 py-3 text-sm">
              <p className="num font-semibold text-ink">
                {row.valid_from && row.valid_until
                  ? t("period", {
                      from: formatDate(row.valid_from) ?? row.valid_from,
                      to: formatDate(row.valid_until) ?? row.valid_until,
                    })
                  : row.valid_until
                    ? t("until", { date: formatDate(row.valid_until) ?? row.valid_until })
                    : t("noDates")}
              </p>
              {row.covers ? <p>{tf("coversLine", { covers: row.covers })}</p> : null}
              {row.reference_no ? (
                <p className="break-anywhere text-ink-muted">
                  {tf("reference", { number: row.reference_no })}
                </p>
              ) : null}
              {row.status === "removed" ? <p className="text-ink-muted">{t("removed")}</p> : null}
              {row.document ? (
                <Link
                  href={`/documents/${row.document.id}`}
                  className="break-anywhere text-primary underline-offset-4 hover:underline"
                >
                  {row.document.title ?? tf("copyHidden")}
                </Link>
              ) : (
                <p className="text-ink-muted">{tf("noCopy")}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </Drawer>
  );
}
