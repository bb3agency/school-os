"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Button, ButtonLink, buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Icon } from "@/components/ui/Icon";
import { JobProgress } from "@/components/ui/JobProgress";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import { LoadGate, SectionPicker, YearPicker } from "@/features/insights/parts";
import { newIdempotencyKey, useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import { openFileUrl } from "@/lib/open-file-url";
import { EntryGrid } from "./EntryGrid";
import {
  HPC_ANY,
  HPC_KEYS,
  HPC_PERM,
  approveBatch,
  batchPrintHref,
  cardPrintHref,
  domainsOf,
  downloadUrl,
  generateCards,
  retryPdf,
  useBatch,
  useFormats,
  useGrid,
  useProgress,
  type Batch,
  type Card as HpcCard,
  type HpcFormat,
  type Progress,
} from "./data";

/**
 * Holistic progress cards (ADR-0066; FR-HPC-007..FR-HPC-030): pick a section and a term, key in
 * the teacher's assessment and the self, peer and parent sheets from paper one domain at a
 * time, then generate, approve and print the section's cards. The formats are SchoolOS's
 * reading of the PARAKH cards and are not yet checked; the screen says so.
 */
export function HpcScreen() {
  const t = useTranslations("hpc");
  const can = useStaffCan();
  const [year, setYear] = useState("");
  const [section, setSection] = useState("");
  const [term, setTerm] = useState("T1");
  const allowed = can([...HPC_ANY]);
  const formats = useFormats(allowed);
  const progress = useProgress(allowed ? section : "", term);
  // ADR-0078: entries the school refused or that did not reach it are only on this screen, so
  // another section, term or domain asks first (the pickers are not links or Back).
  const tr = useTranslations("entryRecovery");
  const [stuck, setStuck] = useState(false);
  const leave = (change: () => void) => {
    if (!stuck || window.confirm(tr("switchWarning"))) change();
  };
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          can([HPC_PERM.setup, HPC_PERM.settings]) ? (
            <ButtonLink href="/hpc/setup" variant="secondary">
              {t("setupLink")}
            </ButtonLink>
          ) : null
        }
      />
      {!allowed ? (
        <Alert tone="info" title={t("noAccessTitle")}>
          {t("noAccessBody")}
        </Alert>
      ) : (
        <>
          <LoadGate data={formats}>
            {(catalog) => {
              const format =
                progress.status === "ready"
                  ? catalog.formats.find((f) => f.key === progress.data.format_key)
                  : undefined;
              return (
                <div className="space-y-6">
                  <div className="grid max-w-2xl grid-cols-2 items-end gap-3 sm:gap-4">
                    <YearPicker
                      value={year}
                      wholeSchool={can(HPC_PERM.setup)}
                      onChange={(id) =>
                        leave(() => {
                          setYear(id);
                          setSection("");
                        })
                      }
                    />
                    <SectionPicker
                      yearId={year}
                      permission="hpc.read"
                      value={section}
                      onChange={(id) => leave(() => setSection(id))}
                      label={t("section")}
                    />
                    {format ? (
                      <SelectField
                        label={t("term")}
                        value={term}
                        onChange={(event) => {
                          const next = event.target.value;
                          leave(() => setTerm(next));
                        }}
                        options={format.terms.map((x) => ({ value: x.key, label: x.name }))}
                      />
                    ) : null}
                  </div>
                  {section === "" ? (
                    <EmptyState icon="users" title={t("pickTitle")} body={t("pickBody")} />
                  ) : (
                    <LoadGate data={progress}>
                      {(data) =>
                        format === undefined ? (
                          <Alert tone="info" title={t("noFormatTitle")}>
                            {t("noFormatBody")}
                          </Alert>
                        ) : (
                          <Tabs
                            label={t("tabsLabel")}
                            items={[
                              {
                                id: "entry",
                                label: t("tabs.entry"),
                                panel: (
                                  <EntryPanel
                                    progress={data}
                                    format={format}
                                    leave={leave}
                                    onStuckChange={setStuck}
                                  />
                                ),
                              },
                              {
                                id: "cards",
                                label: t("tabs.cards"),
                                panel: (
                                  // Keyed: the batch just generated belongs to one section and term.
                                  <CardsPanel
                                    key={`${data.section.id}:${data.term}`}
                                    progress={data}
                                  />
                                ),
                              },
                            ]}
                          />
                        )
                      }
                    </LoadGate>
                  )}
                </div>
              );
            }}
          </LoadGate>
          <p className="text-sm text-ink-muted">
            <strong className="font-semibold text-ink">{t("unverifiedTitle")}</strong>.{" "}
            {t("unverifiedBody")}
          </p>
        </>
      )}
    </div>
  );
}

function EntryPanel({
  progress,
  format,
  leave,
  onStuckChange,
}: {
  progress: Progress;
  format: HpcFormat;
  /** Runs a change of domain, after asking when entries could not be saved. */
  leave: (change: () => void) => void;
  onStuckChange: (stuck: boolean) => void;
}) {
  const t = useTranslations("hpc.entry");
  const can = useStaffCan();
  const choices = domainsOf(format);
  const [choice, setChoice] = useState(0);
  const picked = choices[choice] ?? choices[0];
  const grid = useGrid(
    can([HPC_PERM.record, HPC_PERM.read]) ? progress.section.id : "",
    progress.term,
    picked?.part.key ?? "",
    picked?.domain.key ?? "",
  );
  const filled = new Map(progress.domains.map((d) => [`${d.part}|${d.domain}`, d]));
  if (!picked) return null;
  return (
    <Card title={t("title", { section: progress.section.label })} description={t("description")}>
      <div className="space-y-4">
        <SelectField
          label={t("domain")}
          className="max-w-xl"
          value={String(choice)}
          onChange={(event) => {
            const next = Number(event.target.value);
            leave(() => setChoice(next));
          }}
          options={choices.map((c, i) => {
            const counts = filled.get(`${c.part.key}|${c.domain.key}`);
            return {
              value: String(i),
              label: t("domainOption", {
                part: c.part.title,
                domain: c.domain.title,
                filled: counts?.filled ?? 0,
                cells: counts?.cells ?? 0,
              }),
            };
          })}
        />
        {picked.part.key !== "teacher" ? (
          <p className="text-sm text-ink-muted">{t(`paper.${picked.part.key}`)}</p>
        ) : null}
        <LoadGate data={grid}>
          {(data) => (
            <EntryGrid
              key={`${data.section.id}-${data.term}-${data.part}-${data.domain}`}
              grid={data}
              canWrite={can(HPC_PERM.record)}
              onStuckChange={onStuckChange}
            />
          )}
        </LoadGate>
      </div>
    </Card>
  );
}

const PDF_PILL: Record<HpcCard["pdf_status"], PillVariant> = {
  none: "tag",
  queued: "progress",
  ready: "done",
  failed: "negative",
};

function CardsPanel({ progress }: { progress: Progress }) {
  const t = useTranslations("hpc.cards");
  const can = useStaffCan();
  const api = useBffClient("staff");
  const [generated, setGenerated] = useState<Batch | null>(null);
  const batchId = generated?.id ?? progress.batch_id ?? null;
  const batch = useBatch(
    can([HPC_PERM.read, HPC_PERM.generate, HPC_PERM.approve]) ? batchId : null,
  );
  const generate = useApiMutation(
    () => generateCards(api, progress.section.id, progress.term, newIdempotencyKey()),
    { invalidate: [HPC_KEYS.all], onSuccess: setGenerated },
  );
  const filled = progress.domains.reduce((n, d) => n + d.filled, 0);
  const cells = progress.domains.reduce((n, d) => n + d.cells, 0);
  return (
    <div className="space-y-6">
      <Card title={t("readyTitle")} description={t("readyBody")}>
        <div className="space-y-4">
          <p className="text-sm text-ink-muted">
            {t("filled", { filled, cells, students: progress.students })}
          </p>
          <ApiErrorAlert error={generate.error} namespace="hpc" />
          {can(HPC_PERM.generate) ? (
            <div className="flex flex-wrap items-center gap-3">
              <Button
                onClick={() => generate.mutate(undefined)}
                disabled={progress.students === 0 || generate.isPending}
                loading={generate.isPending}
              >
                {batchId ? t("regenerate") : t("generate")}
              </Button>
              <span className="text-sm text-ink-muted">
                {batchId ? t("regenerateHint") : t("generateHint")}
              </span>
            </div>
          ) : null}
        </div>
      </Card>
      {batchId ? <LoadGate data={batch}>{(data) => <BatchCard batch={data} />}</LoadGate> : null}
    </div>
  );
}

function BatchCard({ batch }: { batch: Batch }) {
  const t = useTranslations("hpc.cards");
  const can = useStaffCan();
  const api = useBffClient("staff");
  const approve = useApiMutation(() => approveBatch(api, batch), { invalidate: [HPC_KEYS.all] });
  const retry = useApiMutation((cardId: string) => retryPdf(api, cardId), {
    invalidate: [HPC_KEYS.all],
  });
  const [downloadError, setDownloadError] = useState<unknown>(undefined);
  const approved = batch.status === "approved";
  async function download(cardId: string) {
    setDownloadError(undefined);
    try {
      openFileUrl((await downloadUrl(api, cardId)).url);
    } catch (failure) {
      setDownloadError(failure);
    }
  }
  return (
    <Card
      title={t("batchTitle", { section: batch.section.label, term: batch.term_name })}
      description={
        approved
          ? t("approvedOn", { date: formatDate(batch.approved_at) ?? "" })
          : t("waiting", { generation: batch.generation })
      }
      actions={
        <a
          href={batchPrintHref(batch.id)}
          target="_blank"
          rel="noopener noreferrer"
          className={buttonClasses(approved ? "primary" : "secondary", "md")}
        >
          <Icon name="file" className="size-4" />
          {t("printAll")}
          <span className="sr-only"> ({t("newTab")})</span>
        </a>
      }
    >
      <div className="space-y-4">
        {batch.outdated ? (
          <Alert tone="warning" title={t("outdatedTitle")}>
            {t("outdatedBody")}
          </Alert>
        ) : null}
        {!approved ? (
          <Alert tone="info" title={t("draftTitle")}>
            {t("draftBody")}
          </Alert>
        ) : batch.pdfs_ready < batch.cards ? (
          <JobProgress
            state={batch.items.some((card) => card.pdf_status === "queued") ? "running" : "stopped"}
            title={t("pdfsMaking")}
            done={batch.pdfs_ready}
            total={batch.cards}
          />
        ) : (
          <p className="text-sm text-ink-muted">
            {t("pdfs", { ready: batch.pdfs_ready, cards: batch.cards })}
          </p>
        )}
        {!approved && can(HPC_PERM.approve) ? (
          <div className="flex flex-wrap items-center gap-3">
            <Button
              onClick={() => approve.mutate(undefined)}
              disabled={approve.isPending || batch.outdated}
              loading={approve.isPending}
            >
              {t("approve", { count: batch.cards })}
            </Button>
            <span className="text-sm text-ink-muted">{t("approveHint")}</span>
          </div>
        ) : null}
        <ApiErrorAlert error={approve.error} namespace="hpc" />
        <ApiErrorAlert error={retry.error} namespace="hpc" />
        <ApiErrorAlert error={downloadError} namespace="hpc" />
        <TableScroll label={t("tableLabel", { section: batch.section.label })}>
          <Table>
            <THead>
              <Tr>
                <Th>{t("roll")}</Th>
                <Th>{t("student")}</Th>
                <Th>{t("pdf")}</Th>
                <Th>{t("actions")}</Th>
              </Tr>
            </THead>
            <TBody>
              {batch.items.map((card) => (
                <Tr key={card.id}>
                  <Td>
                    <span className="num font-mono">{card.student.roll_no ?? "—"}</span>
                  </Td>
                  <Td>{card.student.full_name ?? t("unnamed")}</Td>
                  <Td>
                    <Pill variant={PDF_PILL[card.pdf_status]}>
                      {t(`pdfStatus.${card.pdf_status}`)}
                    </Pill>
                  </Td>
                  <Td>
                    <div className="flex flex-wrap gap-2">
                      <a
                        href={cardPrintHref(card.id)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className={buttonClasses("ghost", "sm")}
                      >
                        {t("preview")}
                        <span className="sr-only">
                          {" "}
                          {card.student.full_name ?? ""} ({t("newTab")})
                        </span>
                      </a>
                      {card.pdf_status === "ready" && can(HPC_PERM.read) ? (
                        <Button variant="ghost" size="sm" onClick={() => void download(card.id)}>
                          {t("download")}
                        </Button>
                      ) : null}
                      {card.pdf_status === "failed" && can(HPC_PERM.generate) ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => retry.mutate(card.id)}
                          disabled={retry.isPending}
                        >
                          {t("retry")}
                        </Button>
                      ) : null}
                    </div>
                  </Td>
                </Tr>
              ))}
            </TBody>
          </Table>
        </TableScroll>
      </div>
    </Card>
  );
}
