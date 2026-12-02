import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Avatar } from "@/components/ui/Avatar";
import { Badge, Pill } from "@/components/ui/Badge";
import { buttonClasses } from "@/components/ui/Button";
import { Icon, type IconName } from "@/components/ui/Icon";
import { cn } from "@/lib/cn";
import { rupees } from "./catalogue";
import { SampleTag } from "./ui";

/**
 * Product mock-ups of the public pages (docs/17 §5.6; FR-UI-056): the app's own parts (Badge,
 * Pill, Avatar, Icon, button classes) on the app's own tokens (`.mk-app`), so they show the
 * real interface; HTML, CSS and inline SVG only (crisp at any DPI, no image requests, no style
 * attributes, CSP). Every one is sample data, labelled "Sample data", hidden from screen
 * readers behind a one-sentence caption, and holds nothing focusable.
 *
 * Each is drawn FINISHED. Its `.mk-step` / `.mk-at-n` classes only matter inside a `Scene`
 * (or the hero), where the story plays once, transform and opacity only (marketing.css).
 * People, schools and numbers are made up and kept here; labels come from `marketing.mock`.
 */

const SAMPLE = {
  student: "K. Lakshmi Prasanna",
  wrong: "K. Laxmi Prasanna",
  className: "10-A",
  dob: "14/06/2010",
  dobAadhaar: "16/06/2010",
  school: "Sample School",
  receipt: "RCT/2026-27/000042",
  receiptDate: "3 Dec 2026",
  fee: 12500,
  collected: 482500,
} as const;

/** The same five pupils on both pages of the hero's open register. */
const BOOK = [
  { no: "411", name: "Kavya Reddy", typed: "KAVYA REDDY" },
  { no: "412", name: "Mohammed Irfan", typed: "MOHAMMED IRFAN" },
  { no: "413", name: SAMPLE.student, typed: "K LAXMI PRASANNA", wrong: true },
  { no: "414", name: "P. Sai Charan", typed: "P SAI CHARAN" },
  { no: "415", name: "Esther Rani", typed: "ESTHER RANI" },
] as const;

/** A figure whose picture is decorative and whose caption is read instead. */
export function Mock({
  caption,
  children,
  className,
}: {
  caption: string;
  children: ReactNode;
  className?: string | undefined;
}) {
  return (
    <figure className={cn("relative m-0", className)}>
      <figcaption className="sr-only">{caption}</figcaption>
      <div aria-hidden="true" className="select-none">
        {children}
      </div>
    </figure>
  );
}

function Card({ children, className }: { children: ReactNode; className?: string | undefined }) {
  return (
    <div
      className={cn(
        "mk-app mk-float rounded-xl border border-border bg-surface p-4 sm:p-5",
        className,
      )}
    >
      {children}
    </div>
  );
}

function CardHead({ icon, children }: { icon?: IconName; children: ReactNode }) {
  const t = useTranslations("marketing");
  return (
    <div className="flex items-center justify-between gap-3">
      <p className="flex min-w-0 items-center gap-2 leading-tight font-semibold text-ink">
        {icon ? <Icon name={icon} className="size-4 shrink-0 text-ink-muted" /> : null}
        <span>{children}</span>
      </p>
      <SampleTag label={t("sample")} />
    </div>
  );
}

/** A finished step: the app's green tick and what was done. */
function Done({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p className={cn("flex items-center gap-2 text-sm text-ink", className)}>
      <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-success text-white">
        <Icon name="check" className="size-3" />
      </span>
      {children}
    </p>
  );
}

function Waiting({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p className={cn("flex items-center gap-2 text-sm text-ink", className)}>
      <span className="size-5 shrink-0 rounded-full border-2 border-dashed border-border-control" />
      {children}
    </p>
  );
}

/**
 * Home hero: the admission register lies open beside the list typed for the board. SchoolOS
 * ticks the names that agree, rings the one that does not, the school corrects it with evidence
 * and approval, and the list is stamped. The stamp is the office's own rubber stamp.
 */
export function OpenRegister() {
  const t = useTranslations("marketing.mock");
  const ts = useTranslations("marketing");
  return (
    <Mock caption={t("hero")} className="mx-auto w-full max-w-2xl lg:max-w-none">
      <div data-play="load" className="mk-book relative pb-44 sm:pb-28">
        <div className="grid sm:grid-cols-2">
          <div className="mk-leaf mk-leaf-margin mk-float rounded-t-lg pb-6 max-sm:border-b-0 sm:rounded-l-lg sm:rounded-tr-none sm:pb-24">
            <div className="flex h-20 flex-col justify-center border-b border-border ps-[5.25rem] pe-4">
              <p className="font-display text-xl leading-tight text-ink">{t("book.register")}</p>
              <p className="text-xs text-ink-muted">{t("book.registerNote")}</p>
            </div>
            {BOOK.map((row, index) => (
              <div
                key={row.no}
                className={cn(
                  "mk-row flex items-center gap-4 pe-3",
                  (index === 0 || index === 4) && "max-sm:hidden",
                )}
              >
                <span className="num w-[3.25rem] shrink-0 text-end text-sm text-ink-muted">
                  {row.no}
                </span>
                <span className="ps-2 mk-pen font-display text-[1.4rem] whitespace-nowrap italic lg:max-xl:text-[1.15rem]">
                  {row.name}
                </span>
              </div>
            ))}
          </div>
          <div className="mk-leaf mk-float pb-6 max-sm:rounded-b-lg sm:rounded-r-lg sm:border-s-0 sm:pb-24">
            <div className="flex h-20 items-center justify-between gap-2 border-b border-border px-4">
              <div className="min-w-0">
                <p className="leading-tight font-semibold text-ink">{t("book.board")}</p>
                <p className="truncate text-xs text-ink-muted">{t("book.boardNote")}</p>
              </div>
              <SampleTag label={ts("sample")} />
            </div>
            {BOOK.map((row, index) => (
              <div
                key={row.no}
                className={cn(
                  "mk-row flex items-center justify-between gap-2 ps-5 pe-4",
                  "wrong" in row && "bg-danger-soft",
                  (index === 0 || index === 4) && "max-sm:hidden",
                )}
              >
                {"wrong" in row ? (
                  <span className="relative text-sm whitespace-nowrap text-ink">
                    K{" "}
                    <span className="relative mx-1.5 inline-block">
                      LAXMI
                      <span className="mk-step mk-step-mark mk-at-3 absolute -inset-x-2 -inset-y-1.5 rotate-[-4deg] rounded-[50%] border-2 border-danger" />
                      <span className="mk-step mk-step-draw mk-at-7 absolute inset-x-[-2px] top-1/2 h-0.5 bg-danger" />
                    </span>{" "}
                    PRASANNA
                  </span>
                ) : (
                  <span className="text-sm whitespace-nowrap text-ink">{row.typed}</span>
                )}
                {"wrong" in row ? (
                  <span className="mk-pen mk-step mk-at-7 ms-auto font-display text-[1.4rem] leading-none italic lg:max-xl:hidden">
                    Lakshmi
                  </span>
                ) : null}
                {"wrong" in row ? (
                  <span className="mk-swap size-5 shrink-0">
                    <span className="mk-before mk-at-8 flex items-center justify-center text-danger">
                      <Icon name="alert" className="size-5" />
                    </span>
                    <span className="mk-step mk-at-8 flex items-center justify-center rounded-full bg-success text-white">
                      <Icon name="check" className="size-3" />
                    </span>
                  </span>
                ) : (
                  <Icon
                    name="check"
                    className={cn(
                      "mk-step size-5 shrink-0 text-success",
                      index === 1 ? "mk-at-1" : index > 2 && "mk-at-2",
                    )}
                  />
                )}
              </div>
            ))}
          </div>
        </div>

        {/* What SchoolOS says about the ringed name, in the app's own card. */}
        <div className="mk-app mk-window mk-step mk-at-4 absolute right-0 bottom-0 w-[min(21rem,92%)] rounded-xl p-4 sm:-right-2">
          <div className="flex items-center justify-between gap-2">
            <Badge tone="danger">
              <Icon name="alert" className="size-3" />
              {t("book.differs")}
            </Badge>
            <span className="text-xs text-ink-muted">{SAMPLE.className}</span>
          </div>
          <p className="mt-3 flex flex-wrap items-baseline gap-x-2 text-ink">
            <span className="relative text-ink-muted">
              {SAMPLE.wrong}
              <span className="mk-step mk-step-draw mk-at-7 absolute inset-x-0 top-1/2 h-0.5 bg-danger" />
            </span>
            <span className="mk-step mk-at-7 font-semibold">{SAMPLE.student}</span>
          </p>
          <div className="mt-3 space-y-2 border-t border-border pt-3">
            <Done className="mk-step mk-at-5">{t("book.fixedWith")}</Done>
            <div className="mk-swap">
              <Waiting className="mk-before mk-at-6">{t("book.waiting")}</Waiting>
              <Done className="mk-step mk-at-6">{t("book.approved")}</Done>
            </div>
          </div>
        </div>
        <span className="mk-stamp mk-step mk-step-stamp mk-at-9 absolute top-4 right-5 bg-surface px-3 py-1 text-center font-semibold sm:top-auto sm:right-auto sm:bottom-24 sm:left-24 sm:px-4 lg:max-xl:left-3 sm:py-1.5">
          <span className="block text-lg leading-tight">{t("book.stamp")}</span>
          <span className="num block text-xs">{SAMPLE.receiptDate}</span>
        </span>
      </div>
    </Mock>
  );
}

export function FindingCard({ className }: { className?: string | undefined }) {
  const t = useTranslations("marketing.mock.finding");
  const ts = useTranslations("marketing");
  const rows = [
    { label: t("register"), value: SAMPLE.dob, ok: true },
    { label: t("aadhaar"), value: SAMPLE.dobAadhaar, ok: false },
    { label: t("udise"), value: SAMPLE.dob, ok: true },
    { label: t("board"), value: SAMPLE.dob, ok: true },
  ];
  return (
    <Card className={className}>
      <div className="flex items-center justify-between gap-2">
        <Badge tone="danger">
          <Icon name="alert" className="size-3" />
          {t("badge")}
        </Badge>
        <SampleTag label={ts("sample")} />
      </div>
      <p className="mt-3 font-semibold text-ink">{t("title")}</p>
      <p className="text-sm text-ink-muted">
        {SAMPLE.student}, {SAMPLE.className}
      </p>
      <dl className="mt-3 divide-y divide-border overflow-hidden rounded-lg border border-border text-sm">
        {rows.map((row, index) => (
          <div
            key={row.label}
            className={cn(
              "flex items-center justify-between gap-3 px-3 py-2",
              row.ok ? "bg-surface" : "bg-danger-soft",
            )}
          >
            <dt className="min-w-0 text-ink-muted">{row.label}</dt>
            <dd className="num flex shrink-0 items-center gap-2 whitespace-nowrap text-ink">
              {row.value}
              <span
                className={cn("mk-step", ["mk-at-1", "mk-at-2", "mk-at-3", "mk-at-4"][index])}
                title={row.ok ? t("matches") : t("differs")}
              >
                <Icon
                  name={row.ok ? "check" : "alert"}
                  className={cn("size-4", row.ok ? "text-success" : "text-danger")}
                />
              </span>
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 flex gap-2 text-xs text-ink-muted">
        <Icon name="info" className="mt-px size-3.5 shrink-0" />
        {t("route")}
      </p>
    </Card>
  );
}

export function ImportCard({ className }: { className?: string | undefined }) {
  const t = useTranslations("marketing.mock.import");
  const steps = ["upload", "preview", "confirm"] as const;
  return (
    <Card className={className}>
      <CardHead icon="file">{t("title")}</CardHead>
      <ol className="mt-4 flex items-center justify-between gap-1.5">
        {steps.map((step, index) => (
          <li key={step} className="flex min-w-0 items-center gap-1.5">
            <span
              className={cn(
                "flex size-5 shrink-0 items-center justify-center rounded-full text-[0.6875rem] font-semibold",
                index < 2 ? "bg-action text-on-action" : "border border-border-control text-ink",
              )}
            >
              {index < 1 ? <Icon name="check" className="size-3" /> : index + 1}
            </span>
            <span
              className={cn(
                "truncate text-xs",
                index === 1 ? "font-semibold text-ink" : "text-ink-muted",
              )}
            >
              {t(`steps.${step}`)}
            </span>
          </li>
        ))}
      </ol>
      <ul className="mt-4 divide-y divide-border border-y border-border text-sm">
        {BOOK.slice(0, 3).map((row, index) => (
          <li
            key={row.no}
            className={cn(
              "mk-step flex items-center gap-3 py-2 text-ink",
              ["mk-at-1", "mk-at-2", "mk-at-3"][index],
            )}
          >
            <span className="num text-ink-muted">{row.no}</span>
            <span className="min-w-0 flex-1 truncate">{row.name}</span>
            <Icon name="check" className="size-4 text-success" />
          </li>
        ))}
      </ul>
      <p className="mt-3 text-sm text-ink">{t("rows")}</p>
      <p className="mt-2 flex items-center gap-1.5 text-xs text-ink-muted">
        <Icon name="refresh" className="size-3.5" />
        {t("undo")}
      </p>
    </Card>
  );
}

/** The sheet in the portal's field order that staff type from (or upload) themselves. */
export function PreCheckCard({ className }: { className?: string | undefined }) {
  const t = useTranslations("marketing.mock.sheet");
  const rows = [
    { label: t("name"), value: SAMPLE.student },
    { label: t("birth"), value: SAMPLE.dob },
    { label: t("mother"), value: "K. Padmavathi" },
  ];
  return (
    <Card className={className}>
      <CardHead icon="clipboard">{t("title")}</CardHead>
      <dl className="mt-4 divide-y divide-border border-y border-border text-sm">
        {rows.map((row, index) => (
          <div key={row.label} className="flex items-center gap-3 py-2">
            <dt className="num w-4 shrink-0 text-ink-muted">{index + 1}</dt>
            <dd className="min-w-0 flex-1">
              <span className="block text-xs text-ink-muted">{row.label}</span>
              <span className="num block truncate text-ink">{row.value}</span>
            </dd>
            <Icon
              name="check"
              className={cn(
                "mk-step size-4 shrink-0 text-success",
                ["mk-at-1", "mk-at-2", "mk-at-3"][index],
              )}
            />
          </div>
        ))}
      </dl>
      <p className="mk-step mk-at-4 mt-4">
        <Badge tone="success">
          <Icon name="check" className="size-3" />
          {t("ready")}
        </Badge>
      </p>
    </Card>
  );
}

/** A teacher's phone: everyone starts present; two taps and a save. */
export function AttendancePhone({ className }: { className?: string | undefined }) {
  const t = useTranslations("marketing.mock.attendance");
  const ts = useTranslations("marketing");
  const rows = [
    { no: 11, name: "Ananya Rao" },
    { no: 12, name: "Faizan Ahmed", to: "absent" },
    { no: 13, name: "Harini Devi" },
    { no: 14, name: "Joseph Raju", to: "late" },
    { no: 15, name: "Kavya Reddy" },
  ] as const;
  const chip =
    "inline-flex min-h-7 w-[4.5rem] shrink-0 items-center justify-center rounded-md border text-xs font-semibold";
  return (
    <div
      className={cn(
        "mk-app mk-float mx-auto w-full max-w-[19rem] overflow-hidden rounded-[2.25rem] border-[7px] border-ink bg-surface",
        className,
      )}
    >
      <div className="flex items-center justify-between gap-2 px-4 pt-4 pb-3">
        <div>
          <p className="font-semibold text-ink">{t("title")}</p>
          <p className="num text-xs text-ink-muted">7-B, {SAMPLE.receiptDate}</p>
        </div>
        <SampleTag label={ts("sample")} />
      </div>
      <ul className="divide-y divide-border border-y border-border">
        {rows.map((row) => (
          <li key={row.no} className="flex items-center gap-3 px-4 py-2.5 text-sm text-ink">
            <span className="num w-5 text-end text-ink-muted">{row.no}</span>
            <span className="min-w-0 flex-1 truncate font-semibold">{row.name}</span>
            {"to" in row ? (
              <span className="mk-swap">
                <span
                  className={cn(
                    chip,
                    "mk-before border-border text-ink",
                    row.to === "absent" ? "mk-at-2" : "mk-at-4",
                  )}
                >
                  {t("present")}
                </span>
                <span
                  className={cn(
                    chip,
                    "mk-step",
                    row.to === "absent"
                      ? "mk-at-2 border-danger/30 bg-danger-soft text-danger"
                      : "mk-at-4 border-warning-border/40 bg-warning-soft text-warning-ink",
                  )}
                >
                  {t(row.to)}
                </span>
              </span>
            ) : (
              <span className={cn(chip, "border-border text-ink")}>{t("present")}</span>
            )}
          </li>
        ))}
      </ul>
      <div className="mk-swap p-4">
        <span className={cn(buttonClasses("primary", "md"), "mk-before mk-at-7 w-full")}>
          {t("save")}
        </span>
        <span className="mk-step mk-at-7 flex min-h-10 items-center justify-center gap-2 rounded-md bg-success-soft text-sm font-semibold text-success-ink">
          <Icon name="check" className="size-4" />
          {t("saved")}
        </span>
      </div>
    </div>
  );
}

/** The fee counter: the amount is entered, and the receipt comes out of the printer's slot. */
export function FeeCounter({ className }: { className?: string | undefined }) {
  const t = useTranslations("marketing.mock.fees");
  const line = "flex items-baseline justify-between gap-4";
  return (
    <div className={cn("mx-auto w-full max-w-sm", className)}>
      <Card className="relative z-10">
        <CardHead icon="receipt">{t("counter")}</CardHead>
        <div className="mt-3 flex items-end justify-between gap-3">
          <div>
            <p className="text-xs text-ink-muted">{t("amount")}</p>
            <p className="num text-3xl font-semibold text-ink">{rupees(SAMPLE.fee)}</p>
          </div>
          <Pill variant="tag" icon="check">
            {t("mode")}
          </Pill>
        </div>
      </Card>
      <div className="mk-app relative z-10 mx-4 h-2.5 rounded-b-md bg-ink" />
      <div className="mx-8 overflow-hidden">
        <div className="mk-app mk-receipt mk-step mk-step-print mk-at-2 px-5 pt-5 pb-8 text-sm text-ink">
          <p className="text-center font-display text-xl">{SAMPLE.school}</p>
          <p className="text-center text-xs text-ink-muted">{t("receipt")}</p>
          <div className="num mt-3 space-y-1 border-y border-dashed border-border-control py-3">
            <p className={line}>
              <span className="text-ink-muted">{t("number")}</span>
              <span className="text-xs">{SAMPLE.receipt}</span>
            </p>
            <p className={line}>
              <span className="text-ink-muted">{t("date")}</span>
              <span>{SAMPLE.receiptDate}</span>
            </p>
            <p className={line}>
              <span className="text-ink-muted">{t("student")}</span>
              <span>P. Sai Charan, 6-A</span>
            </p>
            <p className={line}>
              <span className="text-ink-muted">{t("head")}</span>
              <span>{rupees(SAMPLE.fee)}</span>
            </p>
          </div>
          <p className={cn(line, "num mt-3 text-base font-semibold")}>
            <span>{t("total")}</span>
            <span>{rupees(SAMPLE.fee)}</span>
          </p>
          <p className="text-xs text-ink-muted">{t("words")}</p>
          <p className={cn(line, "num mt-2")}>
            <span className="text-ink-muted">{t("balance")}</span>
            <span>{rupees(0)}</span>
          </p>
        </div>
      </div>
    </div>
  );
}

export function ChangeRequestCard({ className }: { className?: string | undefined }) {
  const t = useTranslations("marketing.mock.change");
  return (
    <Card className={cn("mx-auto w-full max-w-md", className)}>
      <CardHead icon="clipboard">{t("title")}</CardHead>
      <p className="mt-1 text-sm text-ink-muted">
        {t("field")}, {SAMPLE.className}
      </p>
      <div className="mt-4 grid gap-2">
        <div className="rounded-lg border border-border bg-surface-muted p-3">
          <p className="text-xs text-ink-muted">{t("old")}</p>
          <p className="mt-0.5 text-lg text-ink line-through decoration-danger">{SAMPLE.wrong}</p>
        </div>
        <div className="mk-step mk-at-1 rounded-lg border border-positive-border bg-positive-soft p-3">
          <p className="text-xs text-positive-ink">{t("new")}</p>
          <p className="mt-0.5 text-lg font-semibold text-ink">{SAMPLE.student}</p>
        </div>
      </div>
      <p className="mk-step mk-at-2 mt-3 flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm text-ink">
        <Icon name="file" className="size-4 text-ink-muted" />
        {t("evidence")}
      </p>
      <div className="mt-4 space-y-2 border-t border-border pt-4">
        <Done className="mk-step mk-at-3">{t("requested")}</Done>
        <div className="mk-swap">
          <Waiting className="mk-before mk-at-6">{t("waiting")}</Waiting>
          <Done className="mk-step mk-at-6">{t("approved")}</Done>
        </div>
      </div>
    </Card>
  );
}

export function AskCard({
  className,
  notFound = false,
}: {
  className?: string | undefined;
  notFound?: boolean;
}) {
  const t = useTranslations("marketing.mock.ask");
  const ts = useTranslations("marketing");
  return (
    <div
      className={cn(
        // The product's Ask panel: the accent tint (docs/17 §5.3), not a blue gradient.
        "mk-app mk-float mx-auto w-full max-w-md rounded-xl border border-info-border bg-accent-soft p-4 text-ink sm:p-5",
        className,
      )}
    >
      <div className="flex items-center justify-between gap-3">
        <p className="flex items-center gap-2 font-semibold text-ink">
          <Icon name="sparkles" className="size-4 text-accent" />
          {t("label")}
        </p>
        <SampleTag label={ts("sample")} />
      </div>
      <p className="mk-step mk-at-1 ms-auto mt-4 w-fit max-w-[90%] rounded-lg rounded-br-sm border border-border bg-surface px-3 py-2 text-ink">
        {t("question")}
      </p>
      <p className="mk-step mk-at-4 mt-4 leading-relaxed text-ink">
        {t("answer")} <span className="num text-sm text-primary">[1] [2]</span>
      </p>
      <div className="mk-step mk-at-6 mt-4 border-t border-info-border pt-3">
        <p className="text-xs text-ink-muted">{t("sources")}</p>
        <ul className="mt-1.5 flex flex-wrap gap-1.5">
          {[t("sourceRegister"), t("sourceRecord")].map((source, index) => (
            <li key={source}>
              <Pill variant="sample" icon={null}>
                <span className="num text-primary">[{index + 1}]</span>
                {source}
              </Pill>
            </li>
          ))}
        </ul>
      </div>
      {notFound ? (
        <>
          <p className="mk-step mk-at-8 ms-auto mt-4 w-fit max-w-[90%] rounded-lg rounded-br-sm border border-border bg-surface px-3 py-2 text-ink">
            {t("question2")}
          </p>
          <p className="mk-step mk-at-9 mt-3 flex items-center gap-2 text-ink">
            <Icon name="search" className="size-4 text-ink-muted" />
            {t("notFound")}
          </p>
        </>
      ) : null}
    </div>
  );
}

/** A notice on its way: what the office sees (the counts) and what the parent's phone shows. */
export function NoticeToParents({ className }: { className?: string | undefined }) {
  const t = useTranslations("marketing.mock.message");
  const counts = [
    { label: t("sent"), value: 412, at: "mk-at-1" },
    { label: t("delivered"), value: 398, at: "mk-at-3" },
    { label: t("read"), value: 265, at: "mk-at-7" },
  ];
  return (
    <div className={cn("mx-auto w-full max-w-md", className)}>
      <Card>
        <CardHead icon="megaphone">{t("title")}</CardHead>
        <p className="mt-1 text-sm text-ink-muted">{t("to")}</p>
        <dl className="mt-4 grid grid-cols-3 divide-x divide-border border-t border-border pt-3">
          {counts.map((item) => (
            <div key={item.label} className="px-3 first:ps-0">
              <dt className="text-xs text-ink-muted">{item.label}</dt>
              <dd className={cn("mk-step num text-2xl font-semibold text-ink", item.at)}>
                {item.value}
              </dd>
            </div>
          ))}
        </dl>
      </Card>
      <div className="mk-app mk-float mk-step mk-at-5 ms-auto -mt-3 w-[88%] rounded-xl rounded-tr-sm border border-positive-border bg-positive-soft p-4">
        <p className="text-sm font-semibold text-ink">{t("from")}</p>
        <p className="mt-1 text-sm leading-relaxed text-ink">{t("body")}</p>
        <p className="num mt-1 flex items-center justify-end gap-1 text-xs text-ink-muted">
          4:10 pm
          <Icon name="check" className="size-3.5 text-primary" />
        </p>
        <p className="mt-2 border-t border-positive-border pt-2.5 text-center text-sm font-semibold text-positive-ink">
          {t("button")}
        </p>
      </div>
    </div>
  );
}

/** The owner's Monday page: counts only, as the real brief (FA-05). */
export function BriefPage({ className }: { className?: string | undefined }) {
  const t = useTranslations("marketing.mock.brief");
  const ready = [
    { label: t("board"), of: "96 / 104", width: "w-11/12", at: "mk-at-4" },
    { label: t("udise"), of: "533 / 640", width: "w-10/12", at: "mk-at-5" },
  ];
  return (
    <Card className={cn("mx-auto w-full max-w-md rounded-md sm:p-7", className)}>
      <CardHead>{t("title")}</CardHead>
      <p className="num text-sm text-ink-muted">23 Nov 2026 – 29 Nov 2026</p>
      <p className="mt-5 text-sm text-ink-muted">{t("collected")}</p>
      <p className="mk-step mk-at-1 num text-4xl font-semibold tracking-tight text-ink">
        {rupees(SAMPLE.collected)}
      </p>
      <dl className="mt-4 grid grid-cols-2 gap-4 border-y border-border py-3">
        <div className="mk-step mk-at-2">
          <dt className="text-sm text-ink-muted">{t("waiting")}</dt>
          <dd className="num text-2xl font-semibold text-ink">3</dd>
        </div>
        <div className="mk-step mk-at-3">
          <dt className="text-sm text-ink-muted">{t("certificates")}</dt>
          <dd className="num text-2xl font-semibold text-ink">18</dd>
        </div>
      </dl>
      <p className="mt-4 text-sm font-semibold text-ink">{t("ready")}</p>
      <ul className="mt-2 space-y-3 text-sm">
        {ready.map((item) => (
          <li key={item.label}>
            <p className="num flex justify-between gap-3 text-ink">
              <span>{item.label}</span>
              <span>{item.of}</span>
            </p>
            <span className="mt-1 block h-1.5 rounded-full bg-surface-sunken">
              <span
                className={cn(
                  "mk-step mk-step-draw block h-full rounded-full bg-primary",
                  item.width,
                  item.at,
                )}
              />
            </span>
          </li>
        ))}
      </ul>
      <p className="mk-step mk-at-7 mt-5 flex items-center gap-2 text-sm text-ink">
        <Icon name="calendar" className="size-4 text-ink-muted" />
        {t("closes")}
      </p>
    </Card>
  );
}

export function AuditCard({ className }: { className?: string | undefined }) {
  const t = useTranslations("marketing.mock.audit");
  const events = [
    { label: t("e1"), time: "11:52", icon: "clipboard", at: "mk-at-4" },
    { label: t("e2"), time: "11:15", icon: "upload", at: "mk-at-3" },
    { label: t("e3"), time: "10:58", icon: "sparkles", at: "mk-at-2" },
    { label: t("e4"), time: "08:46", icon: "key", at: "mk-at-1" },
  ] as const;
  return (
    <Card className={cn("mx-auto w-full max-w-md", className)}>
      <CardHead icon="activity">{t("title")}</CardHead>
      <ol className="relative mt-4 space-y-3 before:absolute before:inset-y-2 before:start-[0.8125rem] before:w-px before:bg-border">
        {events.map((event) => (
          <li
            key={event.label}
            className={cn("mk-step relative flex items-center gap-3 text-sm", event.at)}
          >
            <span className="z-10 flex size-7 shrink-0 items-center justify-center rounded-full border border-border bg-surface text-ink-muted">
              <Icon name={event.icon} className="size-3.5" />
            </span>
            <span className="min-w-0 flex-1 text-ink">{event.label}</span>
            <span className="num text-ink-muted">{event.time}</span>
          </li>
        ))}
      </ol>
      <p className="mk-step mk-at-6 mt-4 flex items-center gap-2 rounded-lg bg-success-soft px-3 py-2 text-sm font-semibold text-success-ink">
        <Icon name="shieldCheck" className="size-4" />
        {t("check")}
      </p>
    </Card>
  );
}

export function CertificateCard({ className }: { className?: string | undefined }) {
  const t = useTranslations("marketing.mock.certificate");
  const ts = useTranslations("marketing");
  const rows = [
    { label: t("name"), value: SAMPLE.student },
    { label: t("class"), value: "10" },
  ];
  return (
    <Card className={cn("relative mx-auto w-full max-w-sm rounded-md p-6 sm:p-8", className)}>
      <div className="flex justify-end">
        <SampleTag label={ts("sample")} />
      </div>
      <p className="mt-4 text-center text-sm text-ink-muted">{SAMPLE.school}</p>
      <p className="text-center font-display text-3xl text-ink">{t("title")}</p>
      <p className="num text-center text-sm text-ink-muted">{t("serial")}</p>
      <dl className="mt-6 space-y-3 pb-14 text-sm">
        {rows.map((row, index) => (
          <div key={row.label} className="flex items-end gap-2">
            <dt className="shrink-0 text-ink-muted">{row.label}</dt>
            <dd className="num min-w-0 flex-1 border-b border-dashed border-border-control text-ink">
              <span className={cn("mk-step block truncate", index === 0 ? "mk-at-1" : "mk-at-2")}>
                {row.value}
              </span>
            </dd>
          </div>
        ))}
      </dl>
      <p className="text-xs text-ink-muted">{t("draft")}</p>
    </Card>
  );
}

export function AccessRequestCard({ className }: { className?: string | undefined }) {
  const t = useTranslations("marketing.mock.access");
  return (
    <Card className={className}>
      <CardHead icon="key">{t("title")}</CardHead>
      <ul className="mt-3 space-y-1.5 text-sm text-ink-muted">
        <li>{t("reason")}</li>
        <li>{t("scope")}</li>
        <li className="flex items-center gap-1.5">
          <Icon name="clock" className="size-3.5" />
          {t("time")}
        </li>
      </ul>
      <div className="mt-4 flex gap-2">
        <span className={cn(buttonClasses("primary", "md"), "flex-1")}>{t("approve")}</span>
        <span className={cn(buttonClasses("secondary", "md"), "flex-1")}>{t("decline")}</span>
      </div>
    </Card>
  );
}

/** The record the access table is about: a child's card as the school sees it. */
export function StudentChip({ className }: { className?: string | undefined }) {
  const t = useTranslations("marketing");
  return (
    <div aria-hidden="true" className={cn("flex items-center gap-3 select-none", className)}>
      <Avatar name="Kavya Reddy" size="lg" decorative />
      <div className="min-w-0 flex-1">
        <p className="font-semibold text-ink">Kavya Reddy, 7-B</p>
        <p className="text-sm text-ink-muted">{t("mock.record")}</p>
      </div>
      <SampleTag label={t("sample")} />
    </div>
  );
}

/** Mumbai → Hyderabad: where records live and where backups go. Inline SVG, decorative. */
export function RegionDiagram({
  primary,
  primaryNote,
  backup,
  backupNote,
}: {
  primary: string;
  primaryNote: string;
  backup: string;
  backupNote: string;
}) {
  return (
    <div className="mk-desk mk-desk-blue rounded-2xl p-5 sm:p-8">
      <svg viewBox="0 0 400 96" className="h-auto w-full" fill="none" aria-hidden="true">
        <path
          d="M60 76 C 140 4, 260 4, 340 76"
          stroke="#211f1a"
          strokeWidth="1.6"
          strokeDasharray="5 6"
          strokeLinecap="round"
        />
        <circle cx="60" cy="76" r="9" fill="#0e6549" />
        <circle cx="340" cy="76" r="9" fill="#8a5619" />
        <path
          d="m196 17 8 5 -8 5"
          stroke="#211f1a"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      <div className="mt-4 grid grid-cols-2 gap-3">
        <div className="rounded-lg bg-surface p-4">
          <p className="font-semibold text-ink">{primary}</p>
          <p className="text-sm text-ink-muted">{primaryNote}</p>
        </div>
        <div className="rounded-lg bg-surface p-4">
          <p className="font-semibold text-ink">{backup}</p>
          <p className="text-sm text-ink-muted">{backupNote}</p>
        </div>
      </div>
    </div>
  );
}
