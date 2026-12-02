"use client";

/*
 * Named filter sets of a list, after the owner's Calevate `savedViewBar`, rewritten for SchoolOS:
 * kept on this computer, never with anything about a person in them.
 */

import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { Input } from "@/components/ui/Input";
import { Label } from "@/components/ui/Label";
import { Popover } from "@/components/ui/Popover";
import { containsAadhaarNumber } from "@/lib/aadhaar";
import { cn } from "@/lib/cn";
import { readPref, writePref } from "@/lib/ui-prefs";
import { InlineEdit } from "./InlineEdit";

export interface SavedView {
  name: string;
  /** Filter name → value; ids, dates and fixed words only. */
  values: Readonly<Record<string, string>>;
}

export const MAX_VIEWS = 12;
const NAME_MAX = 40;

const prefKey = (listId: string) => `views.${listId}`;

/** The views kept for a list; anything not understood is left out, never an error. */
export function readViews(listId: string): SavedView[] {
  try {
    const parsed: unknown = JSON.parse(readPref(prefKey(listId)) ?? "[]");
    if (!Array.isArray(parsed)) return [];
    return parsed.slice(0, MAX_VIEWS).flatMap((item: unknown) => {
      if (typeof item !== "object" || item === null) return [];
      const { name, values } = item as Record<string, unknown>;
      if (typeof name !== "string" || typeof values !== "object" || values === null) return [];
      const clean = Object.entries(values).filter(
        (entry): entry is [string, string] => typeof entry[1] === "string" && entry[1] !== "",
      );
      return [{ name: name.slice(0, NAME_MAX), values: Object.fromEntries(clean) }];
    });
  } catch {
    return [];
  }
}

function same(a: Readonly<Record<string, string>>, b: Readonly<Record<string, string>>): boolean {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  return [...keys].every((key) => (a[key] ?? "") === (b[key] ?? ""));
}

/**
 * "Saved views" beside a list's filters: choose one, save the filters set now under a name,
 * rename, remove. Kept in this browser (`lib/ui-prefs`), so on a shared office PC everyone sees
 * them, and the panel says so. `values` must hold only what may be in an address
 * (`useUrlFilters`): never the search text.
 */
export function SavedViews({
  listId,
  values,
  onApply,
}: {
  listId: string;
  /** The filters set now; empty ones left out. */
  values: Readonly<Record<string, string>>;
  onApply: (values: Readonly<Record<string, string>>) => void;
}) {
  const t = useTranslations("formKit.views");
  return (
    <Popover
      title={t("title")}
      trigger={
        <>
          <Icon name="pin" className="size-4" />
          {t("title")}
        </>
      }
      align="end"
      panelClassName="w-80"
    >
      {(close) => (
        <Panel
          listId={listId}
          values={values}
          onApply={(next) => {
            close();
            onApply(next);
          }}
        />
      )}
    </Popover>
  );
}

function Panel({
  listId,
  values,
  onApply,
}: {
  listId: string;
  values: Readonly<Record<string, string>>;
  onApply: (values: Readonly<Record<string, string>>) => void;
}) {
  const t = useTranslations("formKit.views");
  const tv = useTranslations("validation");
  const id = useId();
  const [views, setViews] = useState(() => readViews(listId));
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);

  function keep(next: SavedView[]) {
    setViews(next);
    writePref(prefKey(listId), next.length ? JSON.stringify(next) : null);
  }
  function refuse(text: string, except?: number): string | null {
    if (containsAadhaarNumber(text)) return tv("noAadhaar");
    const taken = views.some(
      (view, index) => index !== except && view.name.toLowerCase() === text.toLowerCase(),
    );
    return taken ? t("taken") : null;
  }
  function add() {
    const text = name.trim();
    const refusal = text === "" ? t("nameEmpty") : refuse(text);
    setProblem(refusal);
    if (refusal) return;
    keep([...views, { name: text, values }]);
    setName("");
  }

  const active = Object.keys(values).length > 0;
  const current = active ? views.findIndex((view) => same(view.values, values)) : -1;
  return (
    <div className="space-y-3">
      {views.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("none")}</p>
      ) : (
        <ul aria-label={t("title")} className="-mx-1 max-h-64 space-y-0.5 overflow-y-auto px-1">
          {views.map((view, index) => (
            <li key={`${index}-${view.name}`} className="flex items-start">
              <InlineEdit
                label={t("name")}
                value={view.name}
                maxLength={NAME_MAX}
                validate={(next) => refuse(next, index)}
                onSave={(next) =>
                  keep(views.map((item, at) => (at === index ? { ...item, name: next } : item)))
                }
                className="flex-1"
              >
                <button
                  type="button"
                  aria-current={index === current ? "true" : undefined}
                  onClick={() => onApply(view.values)}
                  className={cn(
                    "flex min-h-8 w-full items-center gap-2 rounded-md px-2 py-1 text-start text-sm break-anywhere text-ink hover:bg-surface-muted pointer-coarse:min-h-11",
                    index === current && "font-semibold",
                  )}
                >
                  <span className="flex size-4 shrink-0 items-center justify-center">
                    {index === current ? (
                      <Icon name="check" className="size-4 text-accent" />
                    ) : null}
                  </span>
                  {view.name}
                </button>
              </InlineEdit>
              <button
                type="button"
                aria-label={t("remove", { name: view.name })}
                onClick={() => keep(views.filter((_, at) => at !== index))}
                className="inline-flex size-8 shrink-0 items-center justify-center rounded-md text-ink-muted hover:bg-surface-muted hover:text-danger pointer-coarse:size-11"
              >
                <Icon name="trash" className="size-4" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {!active ? (
        <p className="border-t border-border pt-3 text-sm text-ink-muted">{t("setFirst")}</p>
      ) : current >= 0 ? null : views.length >= MAX_VIEWS ? (
        <p className="border-t border-border pt-3 text-sm text-ink-muted">
          {t("full", { max: MAX_VIEWS })}
        </p>
      ) : (
        <div className="space-y-1 border-t border-border pt-3">
          <Label htmlFor={`${id}-name`}>{t("saveAs")}</Label>
          <div className="flex gap-2">
            <Input
              id={`${id}-name`}
              value={name}
              maxLength={NAME_MAX}
              autoComplete="off"
              className="min-w-0 flex-1"
              aria-describedby={`${id}-note`}
              aria-invalid={problem ? true : undefined}
              onChange={(event) => {
                setName(event.target.value);
                setProblem(null);
              }}
              onKeyDown={(event) => {
                if (event.key !== "Enter") return;
                event.preventDefault();
                add();
              }}
            />
            <Button variant="secondary" onClick={add}>
              {t("save")}
            </Button>
          </div>
          <div id={`${id}-note`}>
            {problem ? (
              <p role="alert" className="text-sm font-semibold text-danger">
                {problem}
              </p>
            ) : null}
            <p className="text-xs text-ink-muted">{t("note")}</p>
          </div>
        </div>
      )}
    </div>
  );
}
