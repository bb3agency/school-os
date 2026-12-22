"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { SearchInput } from "@/components/ui/Input";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { GuidanceNote } from "@/components/ui/GuidanceNote";
import { MetricRow } from "@/components/ui/MetricRow";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Link } from "@/i18n/navigation";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import { STAFF_KEYS, STAFF_PERM, fetchRegister, type Person } from "./data";
import { PersonDialog } from "./PersonDialog";
import { Loading, NoPermission, QueryGate, SafetyPill, StaffHeader, StaffTabs } from "./parts";

/**
 * Staff register (ADR-0067; FR-STF-003, FR-STF-039): everyone who works at the school, with or
 * without a SchoolOS login, working people first. Phones show their last four digits; the
 * safety state only for holders of `staff.safety.read`.
 */
export function RegisterScreen() {
  const t = useTranslations("staffRegister");
  const tc = useTranslations("staffRegister.category");
  const tcommon = useTranslations("common");
  const [find, setFind] = useState("");
  const [category, setCategory] = useState("");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(STAFF_PERM.read);
  const [adding, setAdding] = useState(false);
  const register = useQuery({
    queryKey: STAFF_KEYS.register,
    queryFn: () => fetchRegister(api),
    enabled: allowed,
    retry: false,
  });
  const header = (
    <StaffHeader
      title={t("title")}
      description={t("description")}
      actions={
        register.data?.can_manage ? (
          <Button variant="primary" onClick={() => setAdding(true)}>
            {t("addButton")}
          </Button>
        ) : undefined
      }
    />
  );
  if (!meLoaded) {
    return (
      <div className="space-y-5">
        {header}
        <Loading />
      </div>
    );
  }
  if (!allowed) {
    return (
      <div className="space-y-5">
        {header}
        <NoPermission />
      </div>
    );
  }
  const gate = QueryGate({ query: register });
  if (gate || !register.data) {
    return (
      <div className="space-y-5">
        {header}
        {gate}
      </div>
    );
  }
  const data = register.data;
  // The whole register is already here: found as typed, nothing is asked again.
  const words = find.toLowerCase().split(/\s+/).filter(Boolean);
  const people = data.items.filter(
    (person) =>
      (category === "" || person.category === category) &&
      words.every((word) =>
        `${person.full_name} ${person.designation}`.toLowerCase().includes(word),
      ),
  );
  const categories = [...new Set(data.items.map((person) => person.category))];
  const chips = [
    ...(words.length > 0 ? [{ id: "find", label: t("find"), value: find.trim() }] : []),
    ...(category
      ? [{ id: "category", label: t("filterCategory"), value: tc(category as Person["category"]) }]
      : []),
  ];
  const clear = () => {
    setFind("");
    setCategory("");
  };
  const columns: ColumnV2<Person>[] = [
    {
      key: "name",
      stack: "title",
      header: t("colName"),
      cell: (p) => (
        <Link
          href={`/staff-register/${p.id}`}
          className="inline-block min-h-6 font-semibold break-words text-primary underline-offset-4 after:absolute after:inset-0 hover:underline"
        >
          {p.full_name}
        </Link>
      ),
    },
    {
      key: "designation",
      header: t("colDesignation"),
      cell: (p) => (
        <span className="break-words">
          {p.designation}
          <span className="block text-xs text-ink-muted">{tc(p.category)}</span>
        </span>
      ),
    },
    {
      key: "login",
      header: t("colLogin"),
      cell: (p) =>
        p.login ? (
          <span className="text-sm">
            {p.login.active || p.login.invited ? t("hasLogin") : t("loginStopped")}
          </span>
        ) : (
          <Pill variant="tag">{t("noLogin")}</Pill>
        ),
    },
    {
      key: "joined",
      header: t("colJoined"),
      cell: (p) => (
        <span className="num text-sm whitespace-nowrap">
          {p.left_on
            ? t("leftValue", { date: formatDate(p.left_on) ?? "" })
            : p.joined_on
              ? formatDate(p.joined_on)
              : "–"}
        </span>
      ),
    },
    {
      key: "udise",
      header: t("colUdise"),
      cell: (p) =>
        p.category !== "teaching" ? (
          <span className="text-sm text-ink-muted">{t("udiseNotAsked")}</span>
        ) : p.udise_missing.length === 0 ? (
          <Pill variant="positive">{t("udiseReady")}</Pill>
        ) : (
          <Pill variant="review">{t("udiseMissing", { count: p.udise_missing.length })}</Pill>
        ),
    },
    ...(data.can_read_safety
      ? [
          {
            key: "safety",
            header: t("colSafety"),
            cell: (p: Person) => (p.safety ? <SafetyPill state={p.safety.state} /> : null),
          },
        ]
      : []),
  ];
  return (
    <div className="space-y-5">
      {header}
      <StaffTabs active="people" />
      <MetricRow
        label={tcommon("keyNumbers")}
        unavailableLabel={tcommon("notAvailable")}
        items={(
          [
            ["working", data.counts.working],
            ["teaching", data.counts.teaching],
            ["withoutLogin", data.counts.without_login],
            ["udiseIncomplete", data.counts.udise_incomplete],
          ] as const
        ).map(([key, value]) => ({
          id: key,
          label: t(`counts.${key}`),
          value: String(value),
        }))}
      />
      <DataTableV2
        id="staff-register"
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        toolbar={
          <div role="search" className="flex w-full flex-wrap items-end gap-3">
            <SearchInput
              label={t("find")}
              labelVisible
              value={find}
              onChange={(event) => setFind(event.currentTarget.value)}
              onClear={() => setFind("")}
              clearLabel={t("findClear")}
              autoComplete="off"
              maxLength={100}
              wrapperClassName="w-full sm:w-72"
            />
            {categories.length > 1 ? (
              <SegmentedControl
                legend={t("filterCategory")}
                size="sm"
                value={category}
                onValueChange={setCategory}
                options={[
                  { value: "", label: tcommon("all") },
                  ...categories.map((value) => ({ value, label: tc(value) })),
                ]}
              />
            ) : null}
          </div>
        }
        chips={chips}
        onRemoveChip={(id) => (id === "find" ? setFind("") : setCategory(""))}
        onClearFilters={clear}
        noResultsTitle={t("findNone")}
        state={{ status: "ready", data: people }}
        rowKey={(p) => p.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={data.can_manage ? t("emptyBodyManage") : t("emptyBody")}
      />
      {data.total > data.items.length ? (
        <GuidanceNote title={t("cutTitle")}>
          {t("cutBody", { shown: data.items.length, total: data.total })}
        </GuidanceNote>
      ) : null}
      {data.catalogue.verified ? null : (
        <GuidanceNote title={t("unverifiedTitle")}>{t("unverifiedBody")}</GuidanceNote>
      )}
      {adding ? (
        <PersonDialog
          catalogue={data.catalogue}
          logins={data.logins}
          onClose={() => setAdding(false)}
        />
      ) : null}
    </div>
  );
}
