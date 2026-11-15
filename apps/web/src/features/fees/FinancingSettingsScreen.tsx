"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import * as z from "@/lib/zod";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import {
  addPartner,
  FINANCING_KEYS,
  FINANCING_READERS,
  putSettings,
  updatePartner,
  useFinancingSettings,
  usePartners,
  type FinancingSettings,
  type Partner,
} from "./financing";
import { FeesGate, NoAccess } from "./parts";

const accountRef = z.string().trim().max(120, { error: "tooLong" });

function SwitchDialog({ settings }: { settings: FinancingSettings }) {
  const t = useTranslations("fees.financing.settings");
  const api = useBffClient("staff");
  const next = !settings.enabled;
  return (
    <ActionDialog
      triggerLabel={next ? t("turnOn") : t("turnOff")}
      triggerVariant={next ? "primary" : "secondary"}
      title={next ? t("turnOnTitle") : t("turnOffTitle")}
      description={next ? t("turnOnBody") : t("turnOffBody")}
      confirmLabel={next ? t("turnOn") : t("turnOff")}
      schema={z.object({})}
      invalidate={[FINANCING_KEYS.all]}
      errorNamespace="fees"
      submit={() => putSettings(api, next, settings.version)}
    />
  );
}

function AddPartnerDialog({ settings }: { settings: FinancingSettings }) {
  const t = useTranslations("fees.financing.settings");
  const api = useBffClient("staff");
  const [key, setKey] = useState(settings.catalogue[0]?.key ?? "other");
  return (
    <ActionDialog
      triggerLabel={t("add")}
      triggerVariant="secondary"
      title={t("addTitle")}
      description={t("addBody")}
      confirmLabel={t("add")}
      schema={z.object({
        partner_key: z.string().min(1, { error: "required" }),
        display_name: z.string().trim().max(80, { error: "tooLong" }),
        settlement_account_ref: accountRef,
      })}
      invalidate={[FINANCING_KEYS.all]}
      errorNamespace="fees"
      submit={(input) =>
        addPartner(api, {
          partner_key: input.partner_key,
          display_name: input.partner_key === "other" ? input.display_name || null : null,
          settlement_account_ref: input.settlement_account_ref || null,
        })
      }
    >
      {(errors) => (
        <>
          <SelectField
            name="partner_key"
            label={t("partner")}
            value={key}
            onChange={(e) => setKey(e.target.value)}
            error={errors.partner_key}
            options={settings.catalogue.map((c) => ({
              value: c.key,
              label: c.key === "other" ? t("otherPartner") : c.name,
            }))}
          />
          {key === "other" ? (
            <TextField
              name="display_name"
              label={t("name")}
              maxLength={80}
              error={errors.display_name}
            />
          ) : (
            <input type="hidden" name="display_name" value="" />
          )}
          <TextField
            name="settlement_account_ref"
            label={t("accountRef")}
            hint={t("accountRefHint")}
            maxLength={120}
            error={errors.settlement_account_ref}
          />
        </>
      )}
    </ActionDialog>
  );
}

function EditPartnerDialog({ partner }: { partner: Partner }) {
  const t = useTranslations("fees.financing.settings");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("edit")}
      triggerSize="sm"
      triggerVariant="secondary"
      triggerDescription={partner.display_name}
      title={t("editTitle", { name: partner.display_name })}
      confirmLabel={t("save")}
      schema={z.object({ settlement_account_ref: accountRef, active: z.enum(["yes", "no"]) })}
      invalidate={[FINANCING_KEYS.all]}
      errorNamespace="fees"
      submit={(input) =>
        updatePartner(api, partner, {
          active: input.active === "yes",
          settlement_account_ref: input.settlement_account_ref || null,
          clear_settlement_account_ref: !input.settlement_account_ref,
        })
      }
    >
      {(errors) => (
        <>
          <TextField
            name="settlement_account_ref"
            label={t("accountRef")}
            hint={t("accountRefHint")}
            defaultValue={partner.settlement_account_ref ?? ""}
            maxLength={120}
            error={errors.settlement_account_ref}
          />
          <SelectField
            name="active"
            label={t("activeLabel")}
            defaultValue={partner.active ? "yes" : "no"}
            error={errors.active}
            options={[
              { value: "yes", label: t("active") },
              { value: "no", label: t("inactive") },
            ]}
          />
        </>
      )}
    </ActionDialog>
  );
}

/**
 * `/settings/fees/financing` (ADR-0063; FR-FEE-160..162): the school's switch for fee financing
 * partners (default off) and its partners (names from the catalogue, marked not yet confirmed
 * with a partner). Changing needs `fee.manage`; fee readers see the values.
 */
export function FinancingSettingsScreen() {
  const t = useTranslations("fees.financing.settings");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = FINANCING_READERS.some((p) => can(p));
  const manage = can("fee.manage");
  const settings = useFinancingSettings(me !== undefined && allowed);
  const partners = usePartners(me !== undefined && allowed);
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
    />
  );
  if (me !== undefined && !allowed) {
    return (
      <div className="space-y-5">
        {header}
        <NoAccess />
      </div>
    );
  }
  return (
    <div className="space-y-5">
      {header}
      <FeesGate data={settings}>
        {(s) => (
          <div className="space-y-5">
            <Card
              title={s.enabled ? t("onTitle") : t("offTitle")}
              description={t("switchBody")}
              actions={manage ? <SwitchDialog settings={s} /> : null}
            >
              <Alert tone="info">{t("privacy")}</Alert>
            </Card>
            <Card
              title={t("partnersTitle")}
              description={t("partnersBody")}
              actions={manage ? <AddPartnerDialog settings={s} /> : null}
            >
              <FeesGate data={partners}>
                {(rows) =>
                  rows.length === 0 ? (
                    <p>{t("partnersEmpty")}</p>
                  ) : (
                    <TableScroll label={t("partnersTitle")}>
                      <Table>
                        <THead>
                          <Tr>
                            <Th>{t("partner")}</Th>
                            <Th>{t("accountRef")}</Th>
                            <Th>{t("activeLabel")}</Th>
                            <Th>
                              <span className="sr-only">{t("edit")}</span>
                            </Th>
                          </Tr>
                        </THead>
                        <TBody>
                          {rows.map((p) => (
                            <Tr key={p.id}>
                              <Td>
                                {p.display_name}
                                {!p.verified ? (
                                  <span className="block text-sm text-ink-muted">
                                    {t("unverified")}
                                  </span>
                                ) : null}
                              </Td>
                              <Td>{p.settlement_account_ref ?? "—"}</Td>
                              <Td>
                                <Pill variant={p.active ? "done" : "sample"}>
                                  {p.active ? t("active") : t("inactive")}
                                </Pill>
                              </Td>
                              <Td>{manage ? <EditPartnerDialog partner={p} /> : null}</Td>
                            </Tr>
                          ))}
                        </TBody>
                      </Table>
                    </TableScroll>
                  )
                }
              </FeesGate>
            </Card>
          </div>
        )}
      </FeesGate>
    </div>
  );
}
