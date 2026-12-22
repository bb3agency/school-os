"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { Combobox } from "@/components/form/Combobox";
import { MultiSelect } from "@/components/form/MultiSelect";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextAreaField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { useApiMutation, useBffClient } from "@/lib/bff/query";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/cn";
import {
  EXAM_KEYS,
  UNLOCK_MIN,
  doorListsHref,
  examApi,
  lockPlan,
  moveSeat,
  roomGrid,
  setInvigilators,
  unlockPlan,
  type PlanRoom,
  type SeatTarget,
  type SeatingPlan,
} from "./data";
import { unlockFormSchema } from "./schemas";

function SeatMap({
  room,
  locked,
  picked,
  onPick,
}: {
  room: PlanRoom;
  locked: boolean;
  picked: string | null;
  onPick: (target: SeatTarget, studentId: string | null) => void;
}) {
  const t = useTranslations("examSchedule.planView");
  const rows = roomGrid(room);
  return (
    <div className="overflow-x-auto">
      <p className="mb-1 text-center text-xs font-semibold text-ink-muted">{t("front")}</p>
      <table className="mx-auto border-separate border-spacing-1 text-xs">
        <caption className="sr-only">{t("mapCaption", { room: room.name })}</caption>
        <tbody>
          {rows.map((row, r) => (
            <tr key={r}>
              {row.map((cell) => {
                const sid = cell.seat?.student_id ?? null;
                const pressed = sid !== null && sid === picked;
                const name = cell.seat
                  ? t("seatWith", {
                      seat: cell.label,
                      name: cell.seat.full_name ?? "-",
                      section: cell.seat.section_label,
                    })
                  : t("seatEmpty", { seat: cell.label });
                return (
                  <td key={cell.label} className={cn(cell.benchStart && "pl-3")}>
                    <button
                      type="button"
                      id={sid ? seatId(sid) : undefined}
                      disabled={locked || (picked === null && sid === null)}
                      aria-pressed={sid !== null ? pressed : undefined}
                      aria-label={name}
                      onClick={() => onPick(cell.target, sid)}
                      className={cn(
                        "flex h-12 w-16 flex-col items-center justify-center rounded border text-center",
                        cell.seat
                          ? "border-border bg-surface"
                          : "border-dashed border-border text-ink-muted",
                        pressed && "border-primary bg-primary-soft ring-2 ring-primary",
                        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:cursor-default",
                      )}
                    >
                      <span className="font-mono">{cell.seat ? cell.seat.section_label : "-"}</span>
                      <span className="num">{cell.seat?.roll_no ?? ""}</span>
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const seatId = (studentId: string) => `seat-${studentId}`;

/** From this many people on, a room's invigilators are found by typing. */
const SHOW_BOXES = 8;

function dutiesKey(plan: SeatingPlan): string {
  return plan.rooms
    .map((r) => `${r.room_id}=${r.invigilators.map((i) => i.membership_id).join("+")}`)
    .join(",");
}

function Duties({ plan }: { plan: SeatingPlan }) {
  const t = useTranslations("examSchedule.duties");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const people = useQuery({
    queryKey: EXAM_KEYS.invigilators,
    queryFn: () => examApi.invigilators(api),
  });
  const initial = () =>
    Object.fromEntries(
      plan.rooms.map((r) => [r.room_id, r.invigilators.map((i) => i.membership_id)]),
    );
  const [chosen, setChosen] = useState<Record<string, string[]>>(initial);
  const save = useApiMutation(
    () =>
      setInvigilators(
        api,
        plan,
        Object.entries(chosen).map(([room_id, membership_ids]) => ({ room_id, membership_ids })),
      ),
    {
      // "Your invigilation duties" (FR-EXM-036) of whoever saves may have changed too.
      invalidate: [EXAM_KEYS.mine],
      onSuccess: (out) => queryClient.setQueryData(EXAM_KEYS.plan(plan.id), out),
    },
  );
  // Someone who left the school (or the duty list) and still holds a duty stays in the list, so
  // the duty can be taken away: the API refuses every save that keeps it.
  const active = people.data?.items ?? [];
  const gone = people.isSuccess
    ? plan.rooms
        .flatMap((r) => r.invigilators)
        .filter(
          (i, index, all) =>
            !active.some((p) => p.membership_id === i.membership_id) &&
            all.findIndex((other) => other.membership_id === i.membership_id) === index,
        )
    : [];
  const goneIds = new Set(gone.map((i) => i.membership_id));
  const items = [...active, ...gone];
  /** The other rooms someone is already chosen for: one room per person in a session. */
  const elsewhere = (membershipId: string, roomId: string) =>
    plan.rooms
      .filter((r) => r.room_id !== roomId && (chosen[r.room_id] ?? []).includes(membershipId))
      .map((r) => r.name)
      .join(", ");
  return (
    <Card title={t("title")} description={t("description")}>
      <div className="grid gap-4 md:grid-cols-2">
        {items.length > SHOW_BOXES
          ? plan.rooms.map((room) => (
              <MultiSelect
                key={room.room_id}
                label={room.name}
                placeholder={t("nobody")}
                value={chosen[room.room_id] ?? []}
                onValueChange={(ids) => setChosen((now) => ({ ...now, [room.room_id]: ids }))}
                options={items.map((p) => ({
                  value: p.membership_id,
                  label: p.display_name ?? "-",
                  description: goneIds.has(p.membership_id)
                    ? t("notAvailable")
                    : elsewhere(p.membership_id, room.room_id) || undefined,
                }))}
              />
            ))
          : plan.rooms.map((room) => (
              <fieldset
                key={room.room_id}
                className="space-y-1 rounded-md border border-border p-3"
              >
                <legend className="px-1 text-sm font-semibold">{room.name}</legend>
                <div className="max-h-40 space-y-1 overflow-y-auto">
                  {items.map((p) => (
                    <label key={p.membership_id} className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        className="size-4 accent-primary"
                        checked={(chosen[room.room_id] ?? []).includes(p.membership_id)}
                        onChange={(e) =>
                          setChosen((now) => {
                            const list = now[room.room_id] ?? [];
                            return {
                              ...now,
                              [room.room_id]: e.target.checked
                                ? [...list, p.membership_id]
                                : list.filter((x) => x !== p.membership_id),
                            };
                          })
                        }
                      />
                      <span>
                        {p.display_name}
                        {goneIds.has(p.membership_id) ? ` (${t("notAvailable")})` : null}
                      </span>
                    </label>
                  ))}
                </div>
              </fieldset>
            ))}
      </div>
      <div className="mt-3 space-y-2">
        <ApiErrorAlert error={save.error} namespace="examSchedule" />
        <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate(undefined)}>
          {t("save")}
        </Button>
      </div>
    </Card>
  );
}

/**
 * One session's seating plan (FR-EXM-017..FR-EXM-020, FR-EXM-034, FR-EXM-037): the seat map of
 * each room, moving and swapping students (pick a student, then a seat; Escape cancels),
 * invigilators per room, locking before printing the door lists, and unlocking with a reason.
 */
export function PlanScreen({ planId }: { planId: string }) {
  const t = useTranslations("examSchedule");
  const tp = useTranslations("examSchedule.planView");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const [picked, setPicked] = useState<string | null>(null);
  const [found, setFound] = useState<string | null>(null);
  const [unlocking, setUnlocking] = useState(false);
  const plan = useQuery({
    queryKey: EXAM_KEYS.plan(planId),
    queryFn: () => examApi.plan(api, planId),
    retry: false,
  });
  const store = (out: SeatingPlan) => {
    queryClient.setQueryData(EXAM_KEYS.plan(planId), out);
    // The exam's schedule shows each session's plan status and seated count (and offers
    // Remake only while the plan is a draft), so it is read again after any plan change.
    void queryClient.invalidateQueries({ queryKey: EXAM_KEYS.schedule(out.exam_id) });
  };
  const move = useApiMutation(
    (input: { student: string; to: SeatTarget }) =>
      plan.data
        ? moveSeat(api, plan.data, input.student, input.to)
        : Promise.reject(new Error("no plan")),
    {
      onSuccess: (out) => {
        store(out);
        setPicked(null);
      },
    },
  );
  const lock = useApiMutation(
    () => (plan.data ? lockPlan(api, plan.data) : Promise.reject(new Error("no plan"))),
    {
      onSuccess: (out) => {
        store(out);
        window.open(doorListsHref(out.id), "_blank", "noopener,noreferrer");
      },
    },
  );
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPicked(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const data = plan.data;
  const header = (
    <PageHeader
      title={data ? tp("title", { exam: data.exam_name }) : tp("titleLoading")}
      description={data ? `${formatDate(data.sits_on)} ${t(`session.${data.session}`)}` : undefined}
      breadcrumb={[
        { label: t("crumbHome"), href: "/" },
        { label: t("title"), href: "/exam-schedule" },
        ...(data ? [{ label: data.exam_name, href: `/exam-schedule/${data.exam_id}` }] : []),
        { label: tp("crumb") },
      ]}
    />
  );
  if (plan.isError) {
    return (
      <div className="space-y-5">
        {header}
        <ApiErrorAlert error={plan.error} namespace="examSchedule" />
      </div>
    );
  }
  if (!data) {
    return (
      <div className="space-y-5">
        {header}
        <LoadingState label={tc("loading")} />
      </div>
    );
  }
  const locked = data.status === "locked";
  const onPick = (target: SeatTarget, studentId: string | null) => {
    if (picked === null) {
      if (studentId) setPicked(studentId);
      return;
    }
    if (studentId === picked) {
      setPicked(null);
      return;
    }
    move.mutate({ student: picked, to: target });
  };
  return (
    <div className="space-y-5">
      {header}
      <div className="flex flex-wrap items-center gap-3">
        <Pill variant={locked ? "progress" : "tag"}>{t(`planStatus.${data.status}`)}</Pill>
        <span className="text-sm text-ink-muted">
          {tp("counts", {
            students: data.students,
            neighbours: data.same_class_neighbours,
          })}
        </span>
        {locked ? (
          <>
            <a
              href={doorListsHref(data.id)}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-2 text-sm font-semibold text-ink hover:bg-surface-muted"
            >
              {tp("printDoorLists")}
            </a>
            <Button variant="secondary" onClick={() => setUnlocking(true)}>
              {tp("unlock")}
            </Button>
          </>
        ) : (
          <Button
            variant="primary"
            disabled={lock.isPending}
            onClick={() => lock.mutate(undefined)}
          >
            {tp("lockAndPrint")}
          </Button>
        )}
      </div>
      {data.not_seated > 0 ? (
        <Alert tone="warning" title={tp("notSeatedTitle", { count: data.not_seated })}>
          {tp("notSeatedBody")}
        </Alert>
      ) : null}
      {data.unlock_reason ? (
        <p className="text-sm text-ink-muted">{tp("lastUnlock", { reason: data.unlock_reason })}</p>
      ) : null}
      <ApiErrorAlert error={move.error ?? lock.error} namespace="examSchedule" />
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        <p className="text-sm text-ink-muted" role="status">
          {locked ? tp("lockedHint") : picked ? tp("pickedHint") : tp("pickHint")}
        </p>
        <div className="w-full sm:w-80">
          <Combobox
            label={tp("find")}
            placeholder={tp("findHint")}
            options={data.rooms.flatMap((room) =>
              room.seats.map((seat) => ({
                value: seat.student_id,
                label: seat.full_name ?? "-",
                description: tp("foundIn", {
                  section: seat.section_label,
                  roll: seat.roll_no ?? "-",
                  room: room.name,
                  seat: seat.label,
                }),
              })),
            )}
            onPick={(option) => {
              setFound(`${option.label}: ${option.description ?? ""}`);
              // An unlocked plan takes it as the seat to move, as a press on it does.
              if (!locked) setPicked(option.value);
              const seat = document.getElementById(seatId(option.value));
              seat?.scrollIntoView?.({ block: "center" });
              seat?.focus();
            }}
          />
        </div>
      </div>
      {found ? (
        <p role="status" className="text-sm font-semibold text-ink">
          {found}
        </p>
      ) : null}
      <div className="grid gap-4 xl:grid-cols-2">
        {data.rooms.map((room) => (
          <Card
            key={room.room_id}
            title={room.name}
            description={tp("roomCounts", { seated: room.seats.length, capacity: room.capacity })}
          >
            <SeatMap
              room={room}
              locked={locked || move.isPending}
              picked={picked}
              onPick={onPick}
            />
          </Card>
        ))}
      </div>
      {/* Keyed by the stored duties, not the plan's version: locking or moving a seat must not
          drop invigilators ticked but not saved yet. */}
      <Duties key={dutiesKey(data)} plan={data} />
      {unlocking ? (
        <ActionDialog
          open
          onOpenChange={(open) => {
            if (!open) setUnlocking(false);
          }}
          title={tp("unlockTitle")}
          description={tp("unlockDescription", { min: UNLOCK_MIN })}
          confirmLabel={tp("unlockConfirm")}
          schema={unlockFormSchema}
          errorNamespace="examSchedule"
          submit={(input) => unlockPlan(api, data, input.reason)}
          onSuccess={(out) => {
            store(out);
            setUnlocking(false);
          }}
        >
          {(errors) => (
            <TextAreaField
              label={tp("reason")}
              hint={tp("reasonHint")}
              name="reason"
              maxLength={500}
              error={errors.reason}
              required
            />
          )}
        </ActionDialog>
      ) : null}
    </div>
  );
}
