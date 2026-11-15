"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useMemo, useState, type FormEvent } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { useSectionOptions } from "@/features/findings/data";
import { downloadSheet } from "@/features/sheets/download";
import { Link } from "@/i18n/navigation";
import { newIdempotencyKey, useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount, formatDate } from "@/lib/format";
import {
  BOARD_MARKS_KEYS,
  DQ_READ,
  EXAM_MANAGE,
  EXPORT_BOARD,
  MARKS_READ,
  fetchFindings,
  fetchOverview,
  fetchSectionMarks,
  markText,
  runChecks,
  saveSources,
  sheetPath,
  type MarkState,
  type MarksProfile,
  type Overview,
  type SectionMarks,
} from "./data";

const STATE_TONE: Record<MarkState, "success" | "warning" | "danger" | "neutral"> = {
  ok: "success",
  missing: "danger",
  absent: "warning",
  above_max: "danger",
  max_differs: "danger",
  no_exam: "warning",
  unmapped: "warning",
};

/** Download a check sheet as XLSX or CSV (recent MFA sign-in; DRAFT until final). */
export function SheetDownload({
  path,
  name,
}: {
  path: (format: "xlsx" | "csv") => string;
  name: string;
}) {
  const t = useTranslations("boardMarks");
  const locale = useLocale();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const [saved, setSaved] = useState<string | null>(null);
  async function download(format: "xlsx" | "csv") {
    setBusy(true);
    setError(undefined);
    setSaved(null);
    try {
      setSaved(
        await downloadSheet({
          path: path(format),
          method: "GET",
          locale,
          fallbackName: `${name}.${format}`,
        }),
      );
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" disabled={busy} onClick={() => void download("xlsx")}>
          {busy ? t("downloading") : t("downloadXlsx")}
        </Button>
        <Button variant="ghost" disabled={busy} onClick={() => void download("csv")}>
          {t("downloadCsv")}
        </Button>
      </div>
      <span role="status" aria-live="polite" className="text-xs text-ink-muted">
        {saved ? t("downloaded", { name: saved }) : ""}
      </span>
      <ApiErrorAlert error={error} />
    </div>
  );
}

/** Which exam feeds each component; final only when every chosen exam is locked. */
export function SourcesCard({
  profile,
  exams,
  canManage,
}: {
  profile: MarksProfile;
  exams: Overview["exams"];
  canManage: boolean;
}) {
  const t = useTranslations("boardMarks");
  const api = useBffClient("staff");
  const recorded = useMemo(
    () => Object.fromEntries(profile.sources.map((s) => [s.component_key, s.exam_id])),
    [profile],
  );
  const [chosen, setChosen] = useState<Record<string, string>>(recorded);
  const [base, setBase] = useState(recorded);
  const [saved, setSaved] = useState(false);
  if (base !== recorded) {
    setBase(recorded);
    setChosen(recorded);
  }
  const changes = profile.components
    .filter((c) => (chosen[c.key] ?? "") !== (recorded[c.key] ?? ""))
    .map((c) => ({ component_key: c.key, exam_id: chosen[c.key] || null }));
  const save = useApiMutation(() => saveSources(api, profile.key, changes), {
    invalidate: [BOARD_MARKS_KEYS.all],
    onSuccess: () => setSaved(true),
  });
  const examOptions = exams.map((e) => ({
    value: e.id,
    label: e.locked
      ? t("examLocked", { name: e.name, date: formatDate(e.held_on) ?? "" })
      : t("examOpen", { name: e.name, date: formatDate(e.held_on) ?? "" }),
  }));
  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (changes.length > 0) save.mutate(undefined);
  }
  const title = profile.kind === "marks" ? t("sourcesTitle") : t("attemptsTitle");
  return (
    <Card
      title={title}
      description={profile.kind === "marks" ? t("sourcesBody") : t("attemptsBody")}
      actions={
        profile.final ? (
          <Badge tone="success">{t("final")}</Badge>
        ) : (
          <Badge tone="warning">{t("draft")}</Badge>
        )
      }
    >
      <form className="space-y-4" onSubmit={onSubmit} aria-label={title}>
        {exams.length === 0 ? (
          <Alert tone="info" title={t("noExamsTitle")}>
            {t("noExamsBody")}
          </Alert>
        ) : null}
        <div className="flex flex-wrap items-end gap-3">
          {profile.components.map((component) => (
            <SelectField
              key={component.key}
              label={component.label_en}
              className="w-80"
              value={chosen[component.key] ?? ""}
              disabled={!canManage}
              placeholder={t("noExam")}
              options={examOptions}
              onChange={(event) => {
                setSaved(false);
                setChosen({ ...chosen, [component.key]: event.target.value });
              }}
            />
          ))}
          {canManage ? (
            <Button type="submit" disabled={changes.length === 0 || save.isPending}>
              {t("saveSources")}
            </Button>
          ) : null}
        </div>
        {!profile.final ? (
          <p className="text-sm text-ink-muted">
            {profile.missing_components.length > 0
              ? t("draftMissing", { count: profile.missing_components.length })
              : t("draftUnlocked", { count: profile.unlocked_exams.length })}
          </p>
        ) : null}
        {save.error ? <ApiErrorAlert error={save.error} /> : null}
        {saved ? (
          <Alert tone="success" live>
            {t("sourcesSaved")}
          </Alert>
        ) : null}
      </form>
    </Card>
  );
}

/** The portal windows (expected dates until the school confirms them, D3). */
export function Windows({ profile }: { profile: MarksProfile }) {
  const t = useTranslations("boardMarks");
  if (profile.windows.length === 0) return null;
  return (
    <ul className="space-y-1 text-sm">
      {profile.windows.map((w) => (
        <li key={w.event_key}>
          <span className="font-semibold">{w.label_en}</span>:{" "}
          {t(w.confirmed ? "windowConfirmed" : "windowExpected", {
            from: formatDate(w.opens_on) ?? "",
            to: formatDate(w.closes_on) ?? "",
          })}{" "}
          <Link href="/findings/calendar" className="text-primary underline">
            {t("calendarLink")}
          </Link>
        </li>
      ))}
    </ul>
  );
}

function Lines({ data, profile }: { data: SectionMarks; profile: MarksProfile }) {
  const t = useTranslations("boardMarks");
  const locale = useLocale();
  const labels = Object.fromEntries(profile.components.map((c) => [c.key, c.label_en]));
  if (!data.applies) {
    return <EmptyState title={t("notApplicableTitle")} body={t("notApplicableBody")} />;
  }
  if (data.candidates.length === 0) {
    return <EmptyState title={t("noCandidatesTitle")} body={t("noCandidatesBody")} />;
  }
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-muted">
        {t("readyCount", {
          ready: formatCount(data.ready_count, locale) ?? "",
          total: formatCount(data.candidates.length, locale) ?? "",
        })}
      </p>
      <TableScroll label={t("linesLabel")}>
        <Table stickyFirstColumn density="compact">
          <caption className="sr-only">{t("linesLabel")}</caption>
          <THead>
            <Tr>
              <Th scope="col">{t("colStudent")}</Th>
              <Th scope="col">{t("colSubject")}</Th>
              <Th scope="col">{t("colComponent")}</Th>
              <Th scope="col" className="text-right">
                {t("colMark")}
              </Th>
              <Th scope="col">{t("colStatus")}</Th>
            </Tr>
          </THead>
          <TBody>
            {data.candidates.flatMap((c) => {
              const name = c.display_name ?? t("unnamed");
              const who = (
                <span className="block">
                  {name}
                  <span className="block font-mono text-xs text-ink-muted">
                    {[c.roll_no ? t("roll", { roll: c.roll_no }) : null, c.admission_no]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </span>
              );
              if (c.no_subjects) {
                return [
                  <Tr key={c.student_id}>
                    <Th scope="row">{who}</Th>
                    <Td colSpan={3}>{t("noSubjects")}</Td>
                    <Td>
                      <Badge tone="danger">{t("state.missing")}</Badge>
                    </Td>
                  </Tr>,
                ];
              }
              return c.lines.flatMap((line) =>
                (line.listed ? line.components : [null]).map((mark) => (
                  <Tr key={`${c.student_id}:${line.code}:${mark?.key ?? "unlisted"}`}>
                    <Th scope="row">{who}</Th>
                    <Td>
                      <span className="font-mono">{line.code}</span> {line.listed ? line.label : ""}
                    </Td>
                    <Td>{mark ? (labels[mark.key] ?? mark.key) : ""}</Td>
                    <Td className="num text-right tabular-nums">
                      {mark ? markText(mark.marks, mark.paper_max ?? mark.max_marks) : ""}
                    </Td>
                    <Td>
                      {mark ? (
                        <Badge tone={STATE_TONE[mark.state]}>
                          {t(`state.${mark.state}`, { max: mark.max_marks })}
                        </Badge>
                      ) : (
                        <Badge tone="warning">{t("state.unlisted")}</Badge>
                      )}
                    </Td>
                  </Tr>
                )),
              );
            })}
          </TBody>
        </Table>
      </TableScroll>
    </div>
  );
}

function FindingsList({ profileKey, sectionId }: { profileKey: string; sectionId: string }) {
  const t = useTranslations("boardMarks");
  const api = useBffClient("staff");
  const findings = useQuery({
    queryKey: BOARD_MARKS_KEYS.findings(profileKey, sectionId),
    queryFn: () => fetchFindings(api, profileKey, sectionId),
    retry: false,
  });
  if (findings.error) return <ApiErrorAlert error={findings.error} />;
  if (!findings.data) return <LoadingState label={t("loading")} />;
  if (findings.data.length === 0) {
    return <EmptyState title={t("noFindingsTitle")} body={t("noFindingsBody")} />;
  }
  return (
    <TableScroll label={t("findingsLabel")}>
      <Table density="compact">
        <caption className="sr-only">{t("findingsLabel")}</caption>
        <THead>
          <Tr>
            <Th scope="col">{t("colStudent")}</Th>
            <Th scope="col">{t("colProblem")}</Th>
            <Th scope="col">{t("colFix")}</Th>
          </Tr>
        </THead>
        <TBody>
          {findings.data.map((f) => (
            <Tr key={f.id}>
              <Th scope="row">
                <Link href={`/findings/${f.id}`} className="text-primary underline">
                  {f.student.display_name ?? t("unnamed")}
                </Link>
                <span className="block font-mono text-xs text-ink-muted">
                  {f.student.admission_no}
                </span>
              </Th>
              <Td>{f.explanation.en}</Td>
              <Td>{f.routes.map((r) => r.en).join(" ")}</Td>
            </Tr>
          ))}
        </TBody>
      </Table>
    </TableScroll>
  );
}

function SectionPanel({ profile }: { profile: MarksProfile }) {
  const t = useTranslations("boardMarks");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const { sections, loading } = useSectionOptions();
  const [sectionId, setSectionId] = useState("");
  const [ran, setRan] = useState<string | null>(null);
  const canMarks = can(MARKS_READ);
  const lines = useQuery({
    queryKey: BOARD_MARKS_KEYS.section(profile.key, sectionId),
    queryFn: () => fetchSectionMarks(api, profile.key, sectionId),
    enabled: canMarks && sectionId !== "",
    retry: false,
  });
  const run = useApiMutation(() => runChecks(api, profile.key, sectionId, newIdempotencyKey()), {
    invalidate: [BOARD_MARKS_KEYS.all],
    onSuccess: (out) => setRan(out.status),
  });
  return (
    <Card title={t("sectionTitle")} description={t("sectionBody")}>
      <div className="space-y-4">
        <div className="flex flex-wrap items-end gap-3">
          <SelectField
            label={t("section")}
            className="w-64"
            value={sectionId}
            disabled={loading}
            placeholder={t("chooseSection")}
            options={sections.map((s) => ({ value: s.id, label: s.label }))}
            onChange={(event) => {
              setSectionId(event.target.value);
              setRan(null);
            }}
          />
          <Button
            disabled={sectionId === "" || run.isPending}
            onClick={() => run.mutate(undefined)}
          >
            {run.isPending ? t("running") : t("runChecks")}
          </Button>
        </div>
        {run.error ? <ApiErrorAlert error={run.error} /> : null}
        {ran ? (
          <Alert tone="success" live>
            {ran === "completed" ? t("ranDone") : t("ranQueued")}
          </Alert>
        ) : null}
        {sectionId === "" ? (
          <EmptyState title={t("pickTitle")} body={t("pickBody")} />
        ) : (
          <>
            {can(EXPORT_BOARD) && (!lines.data || lines.data.applies) ? (
              <div className="space-y-1">
                <h3 className="text-sm font-semibold text-ink">
                  {profile.final ? t("sheetFinal") : t("sheetDraft")}
                </h3>
                <SheetDownload
                  name={`${profile.key}-sheet`}
                  path={(format) => sheetPath("board-marks", profile.key, sectionId, format)}
                />
              </div>
            ) : null}
            {canMarks ? (
              lines.error ? (
                <ApiErrorAlert error={lines.error} />
              ) : lines.data ? (
                <Lines data={lines.data} profile={profile} />
              ) : (
                <LoadingState label={t("loading")} />
              )
            ) : (
              <Alert tone="info">{t("marksHidden")}</Alert>
            )}
            <h3 className="text-base font-semibold text-ink">{t("findingsTitle")}</h3>
            <FindingsList profileKey={profile.key} sectionId={sectionId} />
          </>
        )}
      </div>
    </Card>
  );
}

/**
 * Board internal-assessment pre-check (FT-10, FR-EXP-031..040): per board marks upload, choose
 * the exam that feeds each component, run the checks for a section, read what is missing or out
 * of range, and download the check sheet in the portal's column order. Nothing is uploaded to a
 * board and no mark is ever changed here.
 */
export function BoardMarksScreen() {
  const t = useTranslations("boardMarks");
  const tn = useTranslations("school.nav");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(DQ_READ);
  const overview = useQuery({
    queryKey: BOARD_MARKS_KEYS.overview,
    queryFn: () => fetchOverview(api),
    enabled: allowed,
    retry: false,
  });
  const [profileKey, setProfileKey] = useState("");
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
    />
  );
  if (!meLoaded) {
    return (
      <div className="space-y-5">
        {header}
        <LoadingState label={t("loading")} />
      </div>
    );
  }
  if (!allowed) {
    return (
      <div className="space-y-5">
        {header}
        <Alert tone="info" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
      </div>
    );
  }
  const data = overview.data;
  const profiles = data ? data.profiles.filter((p) => p.kind === "marks") : [];
  const profile = profiles.find((p) => p.key === profileKey) ?? profiles[0];
  return (
    <div className="space-y-5">
      {header}
      {overview.error ? (
        <ApiErrorAlert error={overview.error} />
      ) : !data ? (
        <LoadingState label={t("loading")} />
      ) : !profile ? (
        <EmptyState title={t("noProfilesTitle")} body={t("noProfilesBody")} />
      ) : (
        <>
          <div className="flex flex-wrap items-end gap-3">
            <SelectField
              label={t("profile")}
              className="w-96"
              value={profile.key}
              options={profiles.map((p) => ({ value: p.key, label: p.label_en }))}
              onChange={(event) => setProfileKey(event.target.value)}
            />
            <Link href="/marks/second-exam" className="pb-2 text-sm text-primary underline">
              {t("secondExamLink")}
            </Link>
          </div>
          {!profile.verified ? (
            <Alert tone="info" title={t("unverifiedTitle")}>
              {t("unverifiedBody")}
            </Alert>
          ) : null}
          <Windows profile={profile} />
          <SourcesCard
            key={profile.key}
            profile={profile}
            exams={data.exams}
            canManage={can(EXAM_MANAGE)}
          />
          <SectionPanel key={`section:${profile.key}`} profile={profile} />
        </>
      )}
    </div>
  );
}
