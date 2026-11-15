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
import { SearchInput, TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import type { Locale } from "@/i18n/routing";
import { newIdempotencyKey, useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount } from "@/lib/format";
import {
  READ,
  SENIOR_KEYS,
  STREAM_MANAGE,
  createStream,
  fetchCatalogue,
  fetchStreams,
  updateStream,
  type SeniorCatalogue,
  type Stream,
  type StreamSubjectInput,
} from "./data";

type Picked = Record<string, { required: boolean }>;

function pickedOf(subjects: readonly StreamSubjectInput[]): Picked {
  return Object.fromEntries(subjects.map((s) => [s.code, { required: s.required }]));
}

/** Add or change one stream: its name and the CBSE subjects it offers (keyboard: Tab, Space). */
function StreamEditor({
  catalogue,
  stream,
  onDone,
}: {
  catalogue: SeniorCatalogue;
  stream: Stream | null;
  onDone: () => void;
}) {
  const t = useTranslations("seniorSecondary");
  const api = useBffClient("staff");
  const [name, setName] = useState(stream?.name ?? "");
  const [template, setTemplate] = useState("");
  const [picked, setPicked] = useState<Picked>(pickedOf(stream?.subjects ?? []));
  const [filter, setFilter] = useState("");
  // One Idempotency-Key per open form (docs/09 §2): a repeated press adds one stream.
  const [key] = useState(newIdempotencyKey);
  const order = useMemo(() => catalogue.subjects.map((s) => s.code), [catalogue]);
  const subjects: StreamSubjectInput[] = order
    .filter((code) => picked[code])
    .map((code) => ({ code, required: picked[code]?.required ?? false }));
  const save = useApiMutation(
    () =>
      stream
        ? updateStream(api, stream.id, {
            version: stream.version,
            name: name.trim(),
            sort_order: stream.sort_order,
            subjects,
            retired: false,
          })
        : createStream(api, { name: name.trim(), template_key: template || null, subjects }, key),
    { onSuccess: onDone, invalidate: [SENIOR_KEYS.all] },
  );

  function applyTemplate(key: string) {
    setTemplate(key);
    const found = catalogue.templates.find((tpl) => tpl.key === key);
    if (!found) return;
    if (!name.trim()) setName(found.name);
    setPicked({
      ...Object.fromEntries(found.choices.map((c) => [c, { required: false }])),
      ...Object.fromEntries(found.required.map((c) => [c, { required: true }])),
    });
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (name.trim().length >= 2) save.mutate(undefined);
  }

  const needle = filter.trim().toLowerCase();
  const visible = catalogue.subjects.filter(
    (s) => !needle || s.code.includes(needle) || s.name.toLowerCase().includes(needle),
  );

  return (
    <form onSubmit={onSubmit} aria-label={stream ? t("streams.editTitle") : t("streams.addTitle")}>
      <Card title={stream ? t("streams.editTitle") : t("streams.addTitle")} headingLevel={2}>
        <div className="space-y-4">
          <div className="flex flex-wrap items-end gap-3">
            <TextField
              label={t("streams.name")}
              className="w-72"
              value={name}
              maxLength={80}
              required
              onChange={(event) => setName(event.target.value)}
            />
            {!stream && catalogue.templates.length > 0 ? (
              <SelectField
                label={t("streams.template")}
                hint={t("streams.templateHint")}
                className="w-80"
                value={template}
                placeholder={t("streams.noTemplate")}
                options={catalogue.templates.map((tpl) => ({ value: tpl.key, label: tpl.name }))}
                onChange={(event) => applyTemplate(event.target.value)}
              />
            ) : null}
          </div>
          <p className="text-sm text-ink-muted">
            {t("streams.chosen", { count: subjects.length })} {t("streams.requiredHint")}
          </p>
          <SearchInput
            label={t("streams.filter")}
            labelVisible
            className="w-72"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
          />
          {catalogue.groups.map((group) => {
            const rows = visible.filter((s) => s.group === group.key);
            if (rows.length === 0) return null;
            return (
              <fieldset key={group.key} className="rounded-lg border border-border p-3">
                <legend className="px-1 text-sm font-semibold text-ink">{group.label_en}</legend>
                <ul className="grid max-h-72 gap-x-6 gap-y-1 overflow-y-auto sm:grid-cols-2 lg:grid-cols-3">
                  {rows.map((s) => {
                    const on = picked[s.code];
                    return (
                      <li key={s.code} className="flex flex-wrap items-center gap-x-3">
                        <label className="inline-flex min-h-10 items-center gap-2 text-sm">
                          <input
                            type="checkbox"
                            className="size-4 accent-primary"
                            checked={Boolean(on)}
                            onChange={(event) =>
                              setPicked((current) => {
                                const next = { ...current };
                                if (event.target.checked) next[s.code] = { required: false };
                                else delete next[s.code];
                                return next;
                              })
                            }
                          />
                          <span>
                            {s.name}{" "}
                            <span className="font-mono text-xs text-ink-muted">{s.code}</span>
                          </span>
                        </label>
                        {on ? (
                          <label className="inline-flex min-h-10 items-center gap-2 text-xs text-ink-muted">
                            <input
                              type="checkbox"
                              className="size-4 accent-primary"
                              checked={on.required}
                              onChange={(event) =>
                                setPicked((current) => ({
                                  ...current,
                                  [s.code]: { required: event.target.checked },
                                }))
                              }
                            />
                            {t("streams.everyone")}
                            <span className="sr-only">: {s.name}</span>
                          </label>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              </fieldset>
            );
          })}
          {save.error ? <ApiErrorAlert error={save.error} /> : null}
          <div className="flex flex-wrap gap-3">
            <Button type="submit" disabled={name.trim().length < 2 || save.isPending}>
              {stream ? t("streams.saveChanges") : t("streams.create")}
            </Button>
            <Button type="button" variant="secondary" onClick={onDone}>
              {t("cancel")}
            </Button>
          </div>
        </div>
      </Card>
    </form>
  );
}

function StreamCard({
  stream,
  canEdit,
  onEdit,
}: {
  stream: Stream;
  canEdit: boolean;
  onEdit: () => void;
}) {
  const t = useTranslations("seniorSecondary");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const retire = useApiMutation(
    () =>
      updateStream(api, stream.id, {
        version: stream.version,
        name: stream.name,
        sort_order: stream.sort_order,
        subjects: stream.subjects.map((s) => ({ code: s.code, required: s.required })),
        retired: !stream.retired,
      }),
    { invalidate: [SENIOR_KEYS.all] },
  );
  return (
    <Card
      title={stream.name}
      headingLevel={3}
      description={t("streams.students", {
        count: stream.students,
        shown: formatCount(stream.students, locale) ?? "",
      })}
      actions={
        canEdit ? (
          <div className="flex flex-wrap gap-2">
            {!stream.retired ? (
              <Button size="sm" variant="secondary" onClick={onEdit}>
                {t("streams.edit")}
                <span className="sr-only">: {stream.name}</span>
              </Button>
            ) : null}
            <Button
              size="sm"
              variant="ghost"
              disabled={retire.isPending}
              onClick={() => retire.mutate(undefined)}
            >
              {stream.retired ? t("streams.revive") : t("streams.retire")}
              <span className="sr-only">: {stream.name}</span>
            </Button>
          </div>
        ) : null
      }
    >
      <div className="space-y-2">
        {stream.retired ? <Badge tone="neutral">{t("streams.retired")}</Badge> : null}
        {stream.subjects.length === 0 ? (
          <p className="text-sm text-ink-muted">{t("streams.anySubject")}</p>
        ) : (
          <ul className="flex flex-wrap gap-1.5">
            {stream.subjects.map((s) => (
              <li key={s.code}>
                <Badge tone={s.required ? "info" : "neutral"}>
                  {s.name} {s.code}
                  {s.required ? ` · ${t("streams.everyoneShort")}` : ""}
                </Badge>
              </li>
            ))}
          </ul>
        )}
        {stream.retired ? (
          <p className="text-sm text-ink-muted">{t("streams.retiredHint")}</p>
        ) : null}
        {retire.error ? <ApiErrorAlert error={retire.error} /> : null}
      </div>
    </Card>
  );
}

/**
 * Class XI and XII streams (ADR-0071, FR-SNR-012..017): the streams the school offers and the
 * CBSE subjects of each. CBSE itself has no streams; the subject list is the board's.
 */
export function SeniorStreamsScreen() {
  const t = useTranslations("seniorSecondary");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(READ);
  const canEdit = can(STREAM_MANAGE);
  const [editing, setEditing] = useState<Stream | "new" | null>(null);
  const catalogue = useQuery({
    queryKey: SENIOR_KEYS.catalogue,
    queryFn: () => fetchCatalogue(api),
    enabled: allowed,
    retry: false,
  });
  const streams = useQuery({
    queryKey: SENIOR_KEYS.streams,
    queryFn: () => fetchStreams(api),
    enabled: allowed,
    retry: false,
  });
  const header = (
    <PageHeader
      title={t("streams.title")}
      description={t("streams.description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("streams.title") }]}
      actions={
        canEdit && streams.data?.applies && editing === null ? (
          <Button onClick={() => setEditing("new")}>{t("streams.add")}</Button>
        ) : null
      }
    />
  );
  if (!meLoaded) {
    return (
      <div className="space-y-5">
        {header}
        <LoadingState label={tc("loading")} />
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
  const error = catalogue.error ?? streams.error;
  const cat = catalogue.data;
  const list = streams.data;
  return (
    <div className="space-y-5">
      {header}
      {error ? (
        <ApiErrorAlert error={error} />
      ) : !cat || !list ? (
        <LoadingState label={tc("loading")} />
      ) : !list.applies ? (
        <EmptyState title={t("notCbseTitle")} body={t("notCbseBody")} />
      ) : (
        <>
          {!cat.verified ? (
            <Alert tone="info" title={t("unverifiedTitle")}>
              {t("unverifiedBody")}
              {cat.rules.max_subjects_to_confirm ? ` ${cat.rules.max_subjects_to_confirm}` : ""}
            </Alert>
          ) : null}
          {editing !== null ? (
            <StreamEditor
              key={editing === "new" ? "new" : editing.id}
              catalogue={cat}
              stream={editing === "new" ? null : editing}
              onDone={() => setEditing(null)}
            />
          ) : null}
          {list.streams.length === 0 ? (
            <EmptyState title={t("streams.emptyTitle")} body={t("streams.emptyBody")} />
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              {list.streams.map((stream) => (
                <StreamCard
                  key={stream.id}
                  stream={stream}
                  canEdit={canEdit}
                  onEdit={() => setEditing(stream)}
                />
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
