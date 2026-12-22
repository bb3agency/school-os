"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { NumberField } from "@/components/form/NumberField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Link } from "@/i18n/navigation";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import {
  EXAM_KEYS,
  SCHEDULE_MANAGE,
  SCHEDULE_READ,
  capacityOf,
  createRoom,
  examApi,
  updateRoom,
  type Exam,
  type MyDuty,
  type Room,
} from "./data";
import { roomFormSchema } from "./schemas";

/**
 * The year's exams with a link to each one's schedule and seating (wave F10; FR-EXM-002,
 * FR-EXM-036), and the caller's own invigilation duties. Not a class timetable.
 */
export function ExamsScreen() {
  const t = useTranslations("examSchedule");
  const tc = useTranslations("common");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(SCHEDULE_READ);
  const manage = can(SCHEDULE_MANAGE);
  const api = useBffClient("staff");
  const exams = useQuery({
    queryKey: EXAM_KEYS.exams,
    queryFn: () => examApi.exams(api),
    enabled: allowed,
    retry: false,
  });
  const mine = useQuery({
    queryKey: EXAM_KEYS.mine,
    queryFn: () => examApi.mine(api),
    enabled: allowed,
    retry: false,
  });
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: t("crumbHome"), href: "/" }, { label: t("title") }]}
      actions={
        manage ? (
          <ButtonLink href="/exam-schedule/rooms" variant="secondary">
            {t("roomsLink")}
          </ButtonLink>
        ) : undefined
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
  const columns: ColumnV2<Exam>[] = [
    {
      key: "exam",
      stack: "title",
      header: t("colExam"),
      cell: (e) => (
        <Link
          href={`/exam-schedule/${e.id}`}
          className="font-semibold break-words text-primary underline-offset-4 hover:underline"
        >
          {e.name}
        </Link>
      ),
    },
    {
      key: "held",
      header: t("colHeldOn"),
      cell: (e) => <span className="num whitespace-nowrap">{formatDate(e.held_on)}</span>,
    },
  ];
  const duties: MyDuty[] = mine.data?.items ?? [];
  const myDuties = (
    <Card key="duties" title={t("myDutiesTitle")} description={t("myDutiesDescription")}>
      {mine.isError ? (
        <ApiErrorAlert error={mine.error} namespace="examSchedule" />
      ) : mine.isPending ? (
        <LoadingState label={tc("loading")} />
      ) : duties.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("myDutiesEmpty")}</p>
      ) : (
        <ul className="divide-y divide-border border-y border-border">
          {duties.map((d) => (
            <li
              key={`${d.plan_id}:${d.room_id}`}
              className="flex flex-wrap items-baseline gap-x-4 gap-y-0.5 py-2.5"
            >
              {/* When and where first: that is what is looked up on the morning. */}
              <span className="font-semibold text-ink">
                <span className="num">{formatDate(d.sits_on)}</span>, {t(`session.${d.session}`)}
              </span>
              <span className="font-semibold text-ink">{d.room_name}</span>
              <span className="text-sm text-ink-muted">{d.exam_name}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
  return (
    <div className="space-y-5">
      {header}
      {/* A teacher comes for their duty, the coordinator for the exams. */}
      {manage ? null : myDuties}
      {exams.isError ? (
        <ApiErrorAlert error={exams.error} namespace="examSchedule" />
      ) : (
        <DataTableV2
          id="exam-list"
          stacked
          caption={t("examsTitle")}
          columns={columns}
          state={
            exams.isPending ? { status: "loading" } : { status: "ready", data: exams.data ?? [] }
          }
          rowKey={(e) => e.id}
          emptyTitle={t("examsEmpty")}
          emptyAction={
            manage ? (
              <ButtonLink href="/marks" variant="secondary">
                {t("addExam")}
              </ButtonLink>
            ) : undefined
          }
          onRetry={() => void exams.refetch()}
        />
      )}
      {manage ? myDuties : null}
      <p className="text-sm text-ink-muted">{t("scopeBody")}</p>
    </div>
  );
}

function RoomDialog({ room, onClose }: { room: Room | null; onClose: () => void }) {
  const t = useTranslations("examSchedule.rooms");
  const api = useBffClient("staff");
  const [active, setActive] = useState(room?.active ?? true);
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={room ? t("editTitle", { name: room.name }) : t("addTitle")}
      description={t("dialogDescription")}
      confirmLabel={t("save")}
      schema={roomFormSchema}
      invalidate={[EXAM_KEYS.rooms]}
      errorNamespace="examSchedule"
      errorSummary
      submit={(data, key) =>
        room ? updateRoom(api, room, { ...data, active }) : createRoom(api, data, key)
      }
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <TextField
            label={t("name")}
            hint={t("nameHint")}
            name="name"
            maxLength={60}
            defaultValue={room?.name ?? ""}
            error={errors.name}
            required
          />
          <div className="grid gap-4 sm:grid-cols-3">
            <NumberField
              label={t("rows")}
              name="bench_rows"
              min={1}
              max={40}
              defaultValue={String(room?.bench_rows ?? 5)}
              error={errors.bench_rows}
              required
            />
            <NumberField
              label={t("columns")}
              name="bench_columns"
              min={1}
              max={12}
              defaultValue={String(room?.bench_columns ?? 4)}
              error={errors.bench_columns}
              required
            />
            <NumberField
              label={t("seats")}
              name="seats_per_bench"
              min={1}
              max={3}
              defaultValue={String(room?.seats_per_bench ?? 2)}
              error={errors.seats_per_bench}
              required
            />
          </div>
          {room ? (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={active}
                onChange={(e) => setActive(e.target.checked)}
                className="size-4 accent-primary"
              />
              <span>{t("activeLabel")}</span>
            </label>
          ) : null}
        </div>
      )}
    </ActionDialog>
  );
}

/** The school's exam rooms with their benches and seats (FR-EXM-009, FR-EXM-010). */
export function RoomsScreen() {
  const t = useTranslations("examSchedule");
  const tr = useTranslations("examSchedule.rooms");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const manage = can(SCHEDULE_MANAGE);
  const [editing, setEditing] = useState<Room | null | "new">(null);
  const rooms = useQuery({
    queryKey: EXAM_KEYS.rooms,
    queryFn: () => examApi.rooms(api),
    retry: false,
  });
  const columns: ColumnV2<Room>[] = [
    {
      key: "name",
      stack: "title",
      header: tr("colName"),
      cell: (r) => <span className="font-semibold">{r.name}</span>,
    },
    {
      key: "grid",
      header: tr("colGrid"),
      cell: (r) =>
        tr("gridValue", { rows: r.bench_rows, columns: r.bench_columns, seats: r.seats_per_bench }),
    },
    { key: "capacity", header: tr("colCapacity"), numeric: true, cell: (r) => capacityOf(r) },
    {
      key: "state",
      header: tr("colState"),
      cell: (r) =>
        r.active ? (
          <Pill variant="progress">{tr("active")}</Pill>
        ) : (
          <Pill variant="tag">{tr("archived")}</Pill>
        ),
    },
    {
      key: "actions",
      stack: "actions",
      header: tc("actions"),
      cell: (r) =>
        manage ? (
          <Button size="sm" variant="secondary" onClick={() => setEditing(r)}>
            {tr("edit")}
            <span className="sr-only">: {r.name}</span>
          </Button>
        ) : null,
    },
  ];
  return (
    <div className="space-y-5">
      <PageHeader
        title={tr("title")}
        description={tr("description")}
        breadcrumb={[
          { label: t("crumbHome"), href: "/" },
          { label: t("title"), href: "/exam-schedule" },
          { label: tr("title") },
        ]}
        actions={
          manage ? (
            <Button variant="primary" onClick={() => setEditing("new")}>
              {tr("add")}
            </Button>
          ) : undefined
        }
      />
      {rooms.isError ? (
        <ApiErrorAlert error={rooms.error} namespace="examSchedule" />
      ) : (
        <DataTableV2
          id="exam-rooms"
          stacked
          caption={tr("title")}
          captionHidden
          columns={columns}
          state={
            rooms.isPending
              ? { status: "loading" }
              : { status: "ready", data: rooms.data?.items ?? [] }
          }
          rowKey={(r) => r.id}
          emptyTitle={tr("empty")}
          onRetry={() => void rooms.refetch()}
        />
      )}
      {editing !== null ? (
        <RoomDialog room={editing === "new" ? null : editing} onClose={() => setEditing(null)} />
      ) : null}
    </div>
  );
}
