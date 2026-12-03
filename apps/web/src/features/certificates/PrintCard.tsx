"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { Card } from "@/components/ui/Card";
import { SelectField } from "@/components/ui/Select";
import { Toggle } from "@/components/ui/Toggle";
import { PrintViewLink } from "./parts";
import type { Certificate, PrintChoice } from "./types";

/**
 * Print one certificate another way than the school usually does (FR-FIT-021): on half a sheet, on
 * the printed letterhead, with a copy for the office file, a box for a photograph or a space for
 * the education officer. The page's main print button keeps to the school's own setting.
 */
export function PrintCard({
  certificate,
  title,
  description,
  children,
}: {
  certificate: Certificate;
  title: string;
  description: string;
  /** Beside the print button (the PDF). */
  children?: ReactNode;
}) {
  const t = useTranslations("certificates.print");
  const [choice, setChoice] = useState<PrintChoice>({});
  const set = (part: PrintChoice) => setChoice((now) => ({ ...now, ...part }));
  const transfer = certificate.certificate_type === "transfer";
  return (
    <Card title={title} description={description}>
      <div className="space-y-4">
        {certificate.paper_choice === false ? (
          <p className="text-sm text-ink-muted">{t("oldLayout")}</p>
        ) : (
          <div className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <SelectField
                label={t("letterhead")}
                value={choice.letterhead ?? ""}
                placeholder={t("usual")}
                onChange={(event) => {
                  const value = event.target.value;
                  const known = value === "plain" || value === "preprinted";
                  set({ letterhead: known ? value : undefined });
                }}
                options={[
                  { value: "plain", label: t("plain") },
                  { value: "preprinted", label: t("preprinted") },
                ]}
              />
              {transfer ? null : (
                <SelectField
                  label={t("paper")}
                  value={choice.paper ?? ""}
                  placeholder={t("usual")}
                  onChange={(event) => {
                    const value = event.target.value;
                    const known = value === "a4" || value === "half" || value === "a5";
                    set({ paper: known ? value : undefined });
                  }}
                  options={(["a4", "half", "a5"] as const).map((value) => ({
                    value,
                    label: t(`papers.${value}`),
                  }))}
                />
              )}
            </div>
            <Toggle
              label={t("officeCopy")}
              description={t("officeCopyHint")}
              checked={choice.officeCopy ?? false}
              onCheckedChange={(officeCopy) => set({ officeCopy })}
            />
            {transfer ? null : (
              <Toggle
                label={t("photo")}
                checked={choice.photo ?? false}
                onCheckedChange={(photo) => set({ photo })}
              />
            )}
            <Toggle
              label={t("countersign")}
              description={t("countersignHint")}
              checked={choice.countersign ?? false}
              onCheckedChange={(countersign) => set({ countersign })}
            />
          </div>
        )}
        <div className="flex flex-wrap items-start gap-3">
          <PrintViewLink
            certificateId={certificate.id}
            choice={choice}
            {...(certificate.status === "pending" ? {} : { label: t("open") })}
          />
          {children}
        </div>
      </div>
    </Card>
  );
}
