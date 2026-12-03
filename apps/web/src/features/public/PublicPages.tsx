import type { components } from "@schoolos/api-client";
import type { AutopayError, PayError } from "@/server/public/actions";
import {
  parentDate,
  parentDay,
  parentRupees,
  parentTranslator,
  publicTranslator,
  PUBLIC_TELUGU_STYLESHEET_HREF,
  type ParentLanguage,
} from "@/server/public/messages";
import type {
  LinkPage,
  ParentAutopay,
  ParentClosure,
  ParentReportCard,
} from "@/server/public/view";
import { PublicIcon } from "./PublicIcon";

/**
 * Parent pages (ADR-0046 decision 2; docs/17 §5.8; wave R2-3H). Server components without client
 * JavaScript, in Direction B "Register paper" (public.css): the school's name as the masthead
 * over a double rule, one ruled sheet with the page's content, and at the bottom "From <school>,
 * sent through SchoolOS", the link's expiry and the forwarding warning, in the parent language.
 * Forms are plain HTML posts (`/p/pay`, `/p/optin`) with the CSRF token bound to the cookie;
 * the PDF is a plain link (`/p/document`). Designed at 360 px for cheap phones on 2G/3G.
 */

export type LinkEnvelope = LinkPage;
type Notice = components["schemas"]["ParentNoticeOut"];
type Receipt = components["schemas"]["ParentReceiptOut"];
type Dues = components["schemas"]["ParentDuesOut"];
type Optin = components["schemas"]["ParentOptinOut"];
type Payment = components["schemas"]["ParentPaymentStatusOut"];
type T = ReturnType<typeof parentTranslator>;
/**
 * FM-06 (FR-FEE-057): the "Tax certificate FY ..." button block of the receipt and dues pages
 * (`tax_certificate` on ParentReceiptOut and ParentDuesOut); null or absent = no button.
 */
type TaxCertificateButton = components["schemas"]["ParentTaxCertificateOut"] | null | undefined;

/** A one-line message from the page's own forms (reason codes from the query). */
export type PageNotice =
  | { kind: "pay"; error: PayError }
  | { kind: "pdf" }
  | { kind: "pdfPreparing"; minutes?: number }
  | { kind: "tax" }
  | { kind: "taxPreparing" }
  | { kind: "saved"; ok: boolean }
  | { kind: "autopay"; error: AutopayError }
  | { kind: "autopayStopped" };

/** The self-hosted Telugu font, only on Telugu pages (ADR-0044 decision 3). */
function TeluguFont({ language }: { language: ParentLanguage }) {
  if (language !== "te") return null;
  return <link rel="stylesheet" href={PUBLIC_TELUGU_STYLESHEET_HREF} precedence="default" />;
}

/** The first letter of the school's name as a reader sees it (a Telugu letter with its signs). */
export function schoolInitial(name: string): string {
  const [first] = new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(name.trim());
  return first?.segment.toUpperCase() ?? "";
}

function Frame({ envelope, children }: { envelope: LinkEnvelope; children: React.ReactNode }) {
  const { language } = envelope;
  // An API of the release before gave it on the fee pages only.
  const phone =
    envelope.office_phone ?? envelope.dues?.office_phone ?? envelope.autopay?.office_phone;
  const t = publicTranslator(language);
  const tp = parentTranslator(language);
  return (
    <main className="public-page" lang={language}>
      <TeluguFont language={language} />
      <title>{t("meta.title")}</title>
      <header className="public-masthead public-masthead-school">
        <span className="public-seal" aria-hidden="true">
          {schoolInitial(envelope.school_name)}
        </span>
        <div>
          <p className="public-school">{envelope.school_name}</p>
          <p className="public-kicker">{t(`kind.${envelope.kind}`)}</p>
        </div>
      </header>
      {children}
      {phone ? (
        // FR-FIT-090: a parent with a question calls the office; the number is on every page.
        <p className="public-call">
          <a href={`tel:${phone.replace(/[^\d+]/g, "")}`}>
            {tp("common.callOffice")} <span className="public-call-number">{phone}</span>
          </a>
        </p>
      ) : null}
      <footer className="public-footer">
        <p>{t("footer.fromSchool", { school: envelope.school_name })}</p>
        <p>{t("view.validUntil", { date: parentDate(envelope.expires_at, language) })}</p>
        <p className="public-warning">{t("footer.doNotForward")}</p>
      </footer>
    </main>
  );
}

function Banner({
  tone,
  icon,
  children,
}: {
  tone: "green" | "amber" | "red";
  icon: "valid" | "alert" | "cancelled" | "clock";
  children: React.ReactNode;
}) {
  return (
    <p
      className={`public-banner public-banner-${tone}`}
      role={tone === "green" ? "status" : "alert"}
    >
      <PublicIcon name={icon} />
      <span>{children}</span>
    </p>
  );
}

function Csrf({ value }: { value: string }) {
  return <input type="hidden" name="csrf" value={value} />;
}

// --- notice ------------------------------------------------------------------------------------

function NoticeSheet({ notice, t, flash }: { notice: Notice; t: T; flash: PageNotice | null }) {
  const paragraphs = notice.body.split(/\n\s*\n/).filter((p) => p.trim() !== "");
  return (
    <section className="public-card" aria-labelledby="public-heading">
      <h1 id="public-heading">{notice.title}</h1>
      {notice.date ? (
        <p className="public-muted">{t("notice.dated", { date: parentDay(notice.date) })}</p>
      ) : null}
      <div className="public-prose">
        {paragraphs.map((p, i) => (
          <p key={i}>{p}</p>
        ))}
      </div>
      {flash?.kind === "pdf" ? (
        <Banner tone="amber" icon="alert">
          {t("common.pdfUnavailable")}
        </Banner>
      ) : null}
      {flash?.kind === "pdfPreparing" ? (
        // D71: the worker is making the expired PDF again; a polite status, not an alert.
        <p className="public-banner public-banner-amber" role="status" aria-live="polite">
          <PublicIcon name="clock" />
          <span>
            {flash.minutes && flash.minutes > 1
              ? t("common.pdfPreparingMinutes", { minutes: flash.minutes })
              : t("common.pdfPreparing")}
          </span>
        </p>
      ) : null}
      {notice.has_pdf ? (
        // eslint-disable-next-line @next/next/no-html-link-for-pages -- a plain link: the parent pages ship no client router (docs/17 §5.8)
        <a className="public-button" href="/p/document">
          {flash?.kind === "pdfPreparing" ? t("common.tryAgain") : t("common.openPdf")}
        </a>
      ) : null}
    </section>
  );
}

// --- tuition fee certificate (FM-06) -----------------------------------------------------------

function TaxCertificate({
  button,
  t,
  flash,
}: {
  button: TaxCertificateButton;
  t: T;
  flash: PageNotice | null;
}) {
  if (!button) return null;
  const year = button.financial_year;
  return (
    <div className="public-tax" id="tax">
      {flash?.kind === "tax" ? (
        <Banner tone="amber" icon="alert">
          {t("common.pdfUnavailable")}
        </Banner>
      ) : null}
      {flash?.kind === "taxPreparing" ? (
        <p className="public-banner public-banner-amber" role="status" aria-live="polite">
          <PublicIcon name="clock" />
          <span>{t("common.pdfPreparing")}</span>
        </p>
      ) : null}
      {button.issued ? (
        // eslint-disable-next-line @next/next/no-html-link-for-pages -- a plain link (no client router)
        <a className="public-button" href="/p/tax-certificate">
          {t("tax.button", { year })}
        </a>
      ) : (
        <p className="public-muted">{t("tax.notIssued", { year })}</p>
      )}
      <p className="public-muted">{t("tax.note")}</p>
    </div>
  );
}

// --- receipt -----------------------------------------------------------------------------------

const MODES = new Set([
  "cash",
  "cheque",
  "bank_transfer",
  "upi_qr",
  "card",
  "razorpay",
  "upi_autopay",
  "financing",
]);

function ReceiptSheet({
  receipt,
  heading,
  t,
  flash,
}: {
  receipt: Receipt;
  heading: string;
  t: T;
  flash: PageNotice | null;
}) {
  const mode = MODES.has(receipt.mode) ? receipt.mode : "other";
  return (
    <section className="public-card" aria-labelledby="public-heading">
      <h1 id="public-heading">{heading}</h1>
      {receipt.cancelled_on ? (
        <Banner tone="red" icon="cancelled">
          {t("receipt.cancelled", { date: parentDay(receipt.cancelled_on) })}
        </Banner>
      ) : null}
      <dl className="public-facts">
        <div>
          <dt>{t("receipt.number")}</dt>
          <dd className="public-figure">{receipt.receipt_number}</dd>
        </div>
        <div>
          <dt>{t("receipt.date")}</dt>
          <dd className="public-figure">{parentDay(receipt.receipt_date)}</dd>
        </div>
        <div>
          <dt>{t("receipt.child")}</dt>
          <dd>{receipt.student_name}</dd>
        </div>
        <div>
          <dt>{t("receipt.class")}</dt>
          <dd>{receipt.class_section}</dd>
        </div>
        <div>
          <dt>{t("receipt.admissionNo")}</dt>
          <dd className="public-figure">{receipt.admission_no}</dd>
        </div>
        <div>
          <dt>{t("receipt.mode")}</dt>
          <dd>
            {receipt.financing_partner
              ? t("receipt.financedBy", { partner: receipt.financing_partner })
              : t(`receipt.modes.${mode}` as "receipt.modes.cash")}
          </dd>
        </div>
      </dl>
      <table className="public-table">
        <thead>
          <tr>
            <th scope="col">{t("receipt.item")}</th>
            <th scope="col" className="public-num">
              {t("receipt.amount")}
            </th>
          </tr>
        </thead>
        <tbody>
          {receipt.lines.map((line, i) => (
            <tr key={i}>
              <td>
                {line.head_name}
                <span className="public-muted"> · {line.label}</span>
              </td>
              <td className="public-num public-figure">{parentRupees(line.amount)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">{t("receipt.total")}</th>
            <td className="public-num public-figure">{parentRupees(receipt.amount)}</td>
          </tr>
        </tfoot>
      </table>
      {receipt.amount_in_words ? (
        <p className="public-muted">{t("receipt.inWords", { words: receipt.amount_in_words })}</p>
      ) : null}
      {flash?.kind === "pdf" ? (
        <Banner tone="amber" icon="alert">
          {t("common.pdfUnavailable")}
        </Banner>
      ) : null}
      {receipt.has_pdf ? (
        // eslint-disable-next-line @next/next/no-html-link-for-pages -- a plain link (no client router)
        <a className="public-button" href="/p/document">
          {t("receipt.savePdf")}
        </a>
      ) : receipt.cancelled_on ? null : (
        <p className="public-muted">{t("common.pdfNotReady")}</p>
      )}
      <p className="public-note">{t("receipt.keep")}</p>
      <TaxCertificate button={receipt.tax_certificate} t={t} flash={flash} />
    </section>
  );
}

// --- dues --------------------------------------------------------------------------------------

function DueRow({ due, t }: { due: Dues["instalments"][number]; t: T }) {
  return (
    <>
      <span className="public-due-label">
        {due.label}
        {due.overdue ? <span className="public-tag">{t("dues.overdue")}</span> : null}
      </span>
      <span className="public-muted">
        {due.due_on ? t("dues.dueOn", { date: parentDay(due.due_on) }) : t("dues.noDate")}
        {Number(due.late_fee) > 0
          ? ` · ${t("dues.lateFee", { amount: parentRupees(due.late_fee) })}`
          : ""}
      </span>
      <span className="public-due-amount public-figure">{parentRupees(due.due)}</span>
    </>
  );
}

/**
 * FM-01 (FR-FEE-039): what the same child still owes for earlier school years, oldest first
 * (one total per year: label and amount only). Paid at the school office: "Pay online" and the
 * total above cover this year's fees only.
 */
function EarlierYears({ years, t }: { years: Dues["earlier_years"]; t: T }) {
  if (years.length === 0) return null;
  return (
    <section className="public-earlier" aria-labelledby="public-earlier-heading">
      <h2 id="public-earlier-heading">{t("dues.earlierTitle")}</h2>
      <ul className="public-dues">
        {years.map((year) => (
          <li key={year.label} className="public-due">
            <span className="public-due-label">{year.label}</span>
            <span className="public-muted">{t("dues.earlierPayAtOffice")}</span>
            <span className="public-due-amount public-figure">{parentRupees(year.due)}</span>
          </li>
        ))}
      </ul>
      <p className="public-muted">{t("dues.earlierNote")}</p>
    </section>
  );
}

function DuesSheet({
  dues,
  csrf,
  t,
  flash,
}: {
  dues: Dues;
  csrf: string;
  t: T;
  flash: PageNotice | null;
}) {
  const heading = dues.child_first_name
    ? t("dues.title", { name: dues.child_first_name })
    : t("dues.titleNoName");
  const many = dues.instalments.length > 1;
  return (
    <section className="public-card" aria-labelledby="public-heading">
      <h1 id="public-heading">{heading}</h1>
      <p className="public-muted">
        {dues.class_name ? `${dues.class_name} · ` : ""}
        {t("dues.asOf", { date: parentDay(dues.as_of) })}
      </p>
      {flash?.kind === "pay" ? (
        <Banner tone="red" icon="alert">
          {t(`dues.errors.${flash.error}`)}
        </Banner>
      ) : null}
      <EarlierYears years={dues.earlier_years} t={t} />
      {dues.instalments.length === 0 ? (
        <Banner tone="green" icon="valid">
          {dues.earlier_years.length > 0 ? t("dues.nothingDueThisYear") : t("dues.nothingDue")}
        </Banner>
      ) : dues.pay_online ? (
        <form className="public-form" method="post" action="/p/pay" id="pay">
          <Csrf value={csrf} />
          <fieldset className="public-dues">
            <legend className={many ? undefined : "public-visually-hidden"}>
              {t("dues.choose")}
            </legend>
            {dues.instalments.map((due) =>
              many ? (
                <label key={due.instalment_no} className="public-due public-due-check">
                  <input
                    type="checkbox"
                    name="instalment"
                    value={due.instalment_no}
                    defaultChecked
                  />
                  <DueRow due={due} t={t} />
                </label>
              ) : (
                <div key={due.instalment_no} className="public-due">
                  <input type="hidden" name="instalment" value={due.instalment_no} />
                  <DueRow due={due} t={t} />
                </div>
              ),
            )}
          </fieldset>
          <Total dues={dues} t={t} />
          <button type="submit" className="public-button">
            {many
              ? t("dues.payOnlineChosen")
              : t("dues.payOnline", { amount: parentRupees(dues.total_due) })}
          </button>
          <p className="public-muted">{t("dues.payOnlineNote")}</p>
        </form>
      ) : (
        <>
          <ul className="public-dues">
            {dues.instalments.map((due) => (
              <li key={due.instalment_no} className="public-due">
                <DueRow due={due} t={t} />
              </li>
            ))}
          </ul>
          <Total dues={dues} t={t} />
        </>
      )}
      {dues.upi && dues.instalments.length > 0 ? (
        <details className="public-details" open={!dues.pay_online}>
          <summary>{t("dues.upiTitle")}</summary>
          {/* eslint-disable-next-line @next/next/no-img-element -- an inline data: SVG, nothing to optimise */}
          <img
            className="public-qr"
            src={`data:image/svg+xml;base64,${Buffer.from(dues.upi.qr_svg).toString("base64")}`}
            alt={t("dues.upiQrAlt", { payee: dues.upi.payee_name })}
            width={220}
            height={220}
          />
          <p>{t("dues.upiPayee", { payee: dues.upi.payee_name })}</p>
          <p className="public-code">{t("dues.upiId", { id: dues.upi.upi_id })}</p>
          <p className="public-muted">{t("dues.upiHow")}</p>
        </details>
      ) : null}
      <p className="public-note">{t("dues.paidAlready")}</p>
      <p className="public-muted">{t("dues.noCard")}</p>
      <TaxCertificate button={dues.tax_certificate} t={t} flash={flash} />
    </section>
  );
}

function Total({ dues, t }: { dues: Dues; t: T }) {
  return (
    <p className="public-total">
      <span>{t("dues.total")}</span>
      <span className="public-figure">{parentRupees(dues.total_due)}</span>
      {Number(dues.late_fee_total) > 0 ? (
        <span className="public-muted public-total-note">
          {t("dues.lateTotal", { amount: parentRupees(dues.late_fee_total) })}
        </span>
      ) : null}
      {/* FM-11 (FR-FEE-222): a sponsor's share is not asked of the family; no sponsor name. */}
      {Number(dues.sponsored_total ?? "0") > 0 ? (
        <span className="public-muted public-total-note">
          {t("dues.sponsoredTotal", { amount: parentRupees(dues.sponsored_total ?? "0") })}
        </span>
      ) : null}
    </p>
  );
}

// --- opt-in ------------------------------------------------------------------------------------

function OptinSheet({
  optin,
  school,
  csrf,
  t,
  flash,
}: {
  optin: Optin;
  school: string;
  csrf: string;
  t: T;
  flash: PageNotice | null;
}) {
  const stopped = optin.categories.some((c) => c.stopped_by_parent);
  const schoolLanguage = t(`optin.languageNames.${optin.school_language}`);
  return (
    <section className="public-card" aria-labelledby="public-heading">
      <h1 id="public-heading">{t("optin.title")}</h1>
      <p>{t("optin.intro", { school })}</p>
      {flash?.kind === "saved" ? (
        <Banner tone={flash.ok ? "green" : "red"} icon={flash.ok ? "valid" : "alert"}>
          {flash.ok ? t("optin.saved") : t("optin.saveFailed")}
        </Banner>
      ) : null}
      <dl className="public-facts">
        {optin.categories.map((c) => (
          <div key={c.category}>
            <dt>{t(`optin.categories.${c.category}`)}</dt>
            <dd>{t(`optin.status.${c.status}`)}</dd>
          </div>
        ))}
      </dl>
      {stopped ? <p className="public-muted">{t("optin.stoppedByYou")}</p> : null}
      <p className="public-muted">{t("optin.howToJoin")}</p>
      <form className="public-form" method="post" action="/p/optin">
        <Csrf value={csrf} />
        <fieldset className="public-choices">
          <legend>{t("optin.languageTitle")}</legend>
          {(
            [
              ["en", t("optin.languageEn")],
              ["te", t("optin.languageTe")],
              ["school", t("optin.languageSchool", { language: schoolLanguage })],
            ] as const
          ).map(([value, label]) => (
            <label key={value} className="public-choice">
              <input
                type="radio"
                name="language"
                value={value}
                defaultChecked={optin.language_choice === value}
              />
              <span lang={value === "te" ? "te" : undefined}>{label}</span>
            </label>
          ))}
        </fieldset>
        <button type="submit" className="public-button">
          {t("optin.save")}
        </button>
      </form>
    </section>
  );
}

// --- report card (ADR-0046 amendment of 2026-11-15; FR-PUB-018, FR-PUB-021) --------------------

/**
 * An approved report card, read-only: what is printed on it (never a rank or the admission
 * number), and the PDF as a plain link when the school stored one without a rank. The marks
 * table scrolls on its own at 360 px so the page never scrolls sideways.
 */
function ReportCardSheet({
  card,
  t,
  flash,
}: {
  card: ParentReportCard;
  t: T;
  flash: PageNotice | null;
}) {
  const remark = (card.remark ?? "").split(/\n\s*\n/).filter((p) => p.trim() !== "");
  return (
    <section className="public-card" aria-labelledby="public-heading">
      <h1 id="public-heading">{card.title}</h1>
      <dl className="public-facts">
        <div>
          <dt>{t("reportCard.child")}</dt>
          <dd>{card.student_name}</dd>
        </div>
        <div>
          <dt>{t("reportCard.class")}</dt>
          <dd>{card.class_label}</dd>
        </div>
        <div>
          <dt>{t("reportCard.roll")}</dt>
          <dd className="public-figure">{card.roll_no}</dd>
        </div>
        <div>
          <dt>{t("reportCard.term")}</dt>
          <dd>
            {card.period_name} · {card.year_label}
          </dd>
        </div>
      </dl>
      <div
        className="public-table-scroll"
        role="region"
        aria-label={t("reportCard.marks")}
        tabIndex={0}
      >
        <table className="public-table">
          <thead>
            <tr>
              <th scope="col">{t("reportCard.subject")}</th>
              {card.columns.map((c) => (
                <th key={c.key} scope="col" className="public-num">
                  {c.label}
                  {c.max ? <span className="public-muted"> /{c.max}</span> : null}
                </th>
              ))}
              <th scope="col" className="public-num">
                {t("reportCard.percent")}
              </th>
              <th scope="col" className="public-num">
                {t("reportCard.grade")}
              </th>
            </tr>
          </thead>
          <tbody>
            {card.subjects.map((s, i) => (
              <tr key={i}>
                <th scope="row">{s.name}</th>
                {s.cells.map((cell, j) => (
                  <td key={j} className="public-num public-figure">
                    {cell}
                  </td>
                ))}
                <td className="public-num public-figure">{s.percent ?? "—"}</td>
                <td className="public-num">{s.grade ?? "—"}</td>
              </tr>
            ))}
          </tbody>
          {card.overall_percent !== null || card.overall_grade ? (
            <tfoot>
              <tr>
                <th scope="row" colSpan={card.columns.length + 1}>
                  {t("reportCard.overall")}
                </th>
                <td className="public-num public-figure">{card.overall_percent ?? "—"}</td>
                <td className="public-num">{card.overall_grade ?? "—"}</td>
              </tr>
            </tfoot>
          ) : null}
        </table>
      </div>
      {card.attendance ? (
        <p>
          {card.attendance.working_days !== null
            ? t("reportCard.attendance", {
                present: card.attendance.present,
                days: card.attendance.working_days,
              })
            : t("reportCard.attendancePresent", { present: card.attendance.present })}
        </p>
      ) : null}
      {remark.length > 0 ? (
        <>
          <h2>{t("reportCard.remark")}</h2>
          <div className="public-prose">
            {remark.map((p, i) => (
              <p key={i}>{p}</p>
            ))}
          </div>
        </>
      ) : null}
      {card.grades.length > 0 ? (
        <p className="public-muted">
          {t("reportCard.gradeKey")}{" "}
          {card.grades.map((g) => `${g.grade} ${g.min}-${g.max}%`).join(", ")}
        </p>
      ) : null}
      {card.approved_on ? (
        <p className="public-muted">
          {t("reportCard.approvedOn", { date: parentDay(card.approved_on) })}
        </p>
      ) : null}
      {flash?.kind === "pdf" ? (
        <Banner tone="amber" icon="alert">
          {t("common.pdfUnavailable")}
        </Banner>
      ) : null}
      {card.has_pdf ? (
        // eslint-disable-next-line @next/next/no-html-link-for-pages -- a plain link: the parent pages ship no client router (docs/17 §5.8)
        <a className="public-button" href="/p/document">
          {t("common.openPdf")}
        </a>
      ) : null}
      <p className="public-muted">{t("reportCard.contact")}</p>
    </section>
  );
}

// --- closure (FP-02 follow-up, FR-PUB-013) ------------------------------------------------------

/** The closure message's page: read-only, no form, no PDF; nothing about a child. */
function ClosureSheet({ closure, t }: { closure: ParentClosure; t: T }) {
  const paragraphs = (closure.notice_text ?? "").split(/\n\s*\n/).filter((p) => p.trim() !== "");
  const from = parentDay(closure.closed_from);
  const to = parentDay(closure.closed_to);
  return (
    <section className="public-card" aria-labelledby="public-heading">
      <h1 id="public-heading">{t("closure.title")}</h1>
      <Banner tone="amber" icon="alert">
        {closure.closed_from === closure.closed_to
          ? t("closure.closedOn", { date: from })
          : t("closure.closedRange", { from, to })}
      </Banner>
      <p>{t("closure.reason", { reason: closure.reason })}</p>
      {paragraphs.length > 0 ? (
        <>
          <h2>{t("closure.orderTitle")}</h2>
          <div className="public-prose">
            {paragraphs.map((p, i) => (
              <p key={i}>{p}</p>
            ))}
          </div>
        </>
      ) : null}
      {closure.reopens_on ? (
        <Banner tone="green" icon="valid">
          {t("closure.reopensOn", { date: parentDay(closure.reopens_on) })}
        </Banner>
      ) : null}
      <p className="public-muted">{t("closure.contact")}</p>
    </section>
  );
}

// --- UPI Autopay (ADR-0064 amends ADR-0046; FR-FEE-182..184, FR-FEE-191) ------------------------

const AUTOPAY_STATUS = {
  created: "autopay.statusCreated",
  active: "autopay.statusActive",
  paused: "autopay.statusPaused",
  cancelled: "autopay.statusCancelled",
  rejected: "autopay.statusRejected",
  expired: "autopay.statusExpired",
} as const;

const AUTOPAY_TONE = {
  created: ["amber", "clock"],
  active: ["green", "valid"],
  paused: ["amber", "clock"],
  cancelled: ["amber", "cancelled"],
  rejected: ["red", "alert"],
  expired: ["amber", "clock"],
} as const;

/**
 * The Autopay page: what Autopay would take (per instalment, never a late fee), the bank's notice
 * before each debit, and one form: "Start UPI Autopay" (303 to the provider's mandate page) or
 * "Stop UPI Autopay". Nothing about the parent's bank or UPI ID.
 */
function AutopaySheet({
  autopay,
  csrf,
  t,
  flash,
}: {
  autopay: ParentAutopay;
  csrf: string;
  t: T;
  flash: PageNotice | null;
}) {
  const heading = autopay.child_first_name
    ? t("autopay.title", { name: autopay.child_first_name })
    : t("autopay.titleNoName");
  const stopped = flash?.kind === "autopayStopped";
  return (
    <section className="public-card" aria-labelledby="public-heading" id="autopay">
      <h1 id="public-heading">{heading}</h1>
      {autopay.class_name ? <p className="public-muted">{autopay.class_name}</p> : null}
      {flash?.kind === "autopay" ? (
        <Banner tone="red" icon="alert">
          {t(`autopay.errors.${flash.error}`)}
        </Banner>
      ) : null}
      {stopped ? (
        <Banner tone="green" icon="valid">
          {t("autopay.stopped")}
        </Banner>
      ) : autopay.status !== "none" ? (
        <Banner tone={AUTOPAY_TONE[autopay.status][0]} icon={AUTOPAY_TONE[autopay.status][1]}>
          {t(AUTOPAY_STATUS[autopay.status])}
        </Banner>
      ) : null}
      <p>{t("autopay.intro")}</p>
      <p className="public-muted">
        {t("autopay.how", {
          hours: String(autopay.notice_hours),
          limit: parentRupees(autopay.limit),
        })}
      </p>
      {autopay.upcoming.length > 0 ? (
        <>
          <h2>{t("autopay.upcomingTitle")}</h2>
          <ul className="public-dues">
            {autopay.upcoming.map((due) => (
              <li key={due.instalment_no} className="public-due">
                <span className="public-due-label">
                  {due.label}
                  <span className="public-muted">
                    {" "}
                    · {t("autopay.due", { date: parentDay(due.due_on) })}
                  </span>
                </span>
                <span className="public-due-amount public-figure">{parentRupees(due.amount)}</span>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="public-muted">{t("autopay.nothingUpcoming")}</p>
      )}
      {autopay.can_start && !stopped ? (
        <form className="public-form" method="post" action="/p/autopay">
          <Csrf value={csrf} />
          <button type="submit" className="public-button">
            {t("autopay.start")}
          </button>
          <p className="public-muted">{t("autopay.startNote")}</p>
        </form>
      ) : null}
      {autopay.can_stop && !stopped ? (
        <form className="public-form" method="post" action="/p/autopay-stop">
          <Csrf value={csrf} />
          <button type="submit" className="public-button public-button-secondary">
            {t("autopay.stop")}
          </button>
          <p className="public-muted">{t("autopay.stopNote")}</p>
        </form>
      ) : null}
    </section>
  );
}

// --- the page ----------------------------------------------------------------------------------

export function LinkFrame({
  envelope,
  csrf = "",
  notice = null,
}: {
  envelope: LinkEnvelope;
  csrf?: string;
  notice?: PageNotice | null;
}) {
  const t = parentTranslator(envelope.language);
  const heading = publicTranslator(envelope.language)(`kind.${envelope.kind}`);
  let sheet: React.ReactNode = null;
  if (envelope.kind === "parent_notice" && envelope.notice) {
    sheet = <NoticeSheet notice={envelope.notice} t={t} flash={notice} />;
  } else if (envelope.kind === "parent_receipt" && envelope.receipt) {
    sheet = <ReceiptSheet receipt={envelope.receipt} heading={heading} t={t} flash={notice} />;
  } else if (envelope.kind === "parent_dues" && envelope.dues) {
    sheet = <DuesSheet dues={envelope.dues} csrf={csrf} t={t} flash={notice} />;
  } else if (envelope.kind === "parent_optin" && envelope.optin) {
    sheet = (
      <OptinSheet
        optin={envelope.optin}
        school={envelope.school_name}
        csrf={csrf}
        t={t}
        flash={notice}
      />
    );
  } else if (envelope.kind === "parent_closure" && envelope.closure) {
    sheet = <ClosureSheet closure={envelope.closure} t={t} />;
  } else if (envelope.kind === "parent_autopay" && envelope.autopay) {
    sheet = <AutopaySheet autopay={envelope.autopay} csrf={csrf} t={t} flash={notice} />;
  } else if (envelope.kind === "parent_report_card" && envelope.report_card) {
    sheet = <ReportCardSheet card={envelope.report_card} t={t} flash={notice} />;
  }
  return <Frame envelope={envelope}>{sheet}</Frame>;
}

/**
 * Razorpay's return page (`/p/paid`): the status read through the dues link. While Razorpay has
 * not confirmed, the page reloads itself every 5 seconds (a meta refresh, no JavaScript) up to
 * `maxChecks` times, then offers "Check again".
 */
export function PaidPage({
  envelope,
  payment,
  refValue,
  checks,
  maxChecks,
}: {
  envelope: LinkEnvelope;
  payment: Payment | null;
  refValue: string | null;
  checks: number;
  maxChecks: number;
}) {
  const t = parentTranslator(envelope.language);
  const ref = refValue ? `ref=${refValue}&` : "";
  let body: React.ReactNode;
  if (payment === null) {
    body = <p>{t("paid.unknown")}</p>;
  } else if (payment.status === "paid") {
    body = (
      <>
        <Banner tone="green" icon="valid">
          {t("paid.thanks", { amount: parentRupees(payment.amount) })}
        </Banner>
        <p>{payment.receipt_issued ? t("paid.receiptReady") : t("paid.receipt")}</p>
      </>
    );
  } else if (payment.status === "created") {
    body =
      checks < maxChecks ? (
        <>
          <meta httpEquiv="refresh" content={`5;url=/p/paid?${ref}n=${checks + 1}`} />
          <Banner tone="amber" icon="clock">
            {t("paid.waiting", { amount: parentRupees(payment.amount) })}
          </Banner>
          <p className="public-muted">{t("paid.waitingNote")}</p>
        </>
      ) : (
        <>
          <Banner tone="amber" icon="clock">
            {t("paid.stillWaiting")}
          </Banner>
          <a className="public-button" href={`/p/paid?${ref}n=0`}>
            {t("paid.checkAgain")}
          </a>
        </>
      );
  } else {
    body = (
      <Banner tone="red" icon="cancelled">
        {t("paid.notPaid")}
      </Banner>
    );
  }
  return (
    <Frame envelope={envelope}>
      <section className="public-card" aria-labelledby="public-heading">
        <h1 id="public-heading">{t("paid.title")}</h1>
        {body}
        <p className="public-note">
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- a plain link (no client router) */}
          <a href="/p/view">{t("paid.backToDues")}</a>
        </p>
      </section>
    </Frame>
  );
}

/**
 * The one page for every link that does not open (unknown, expired, revoked, suspended school):
 * no school name, the same words for all (ADR-0046 decision 7; docs/17 §5.8). English, because
 * nothing says which school or language the link belonged to.
 */
export function ExpiredLink() {
  return <Notice variant="expired" />;
}

/** Too many tries from this address, or the API is unavailable: try again later. */
export function BusyLink() {
  return <Notice variant="busy" />;
}

function Notice({ variant }: { variant: "expired" | "busy" }) {
  const t = publicTranslator("en");
  return (
    <main className="public-page" lang="en">
      <title>{t("meta.title")}</title>
      <section className="public-card" aria-labelledby="public-heading">
        <p className="public-muted">
          <PublicIcon name={variant === "expired" ? "unlinked" : "clock"} />
        </p>
        <h1 id="public-heading">{t(`${variant}.title`)}</h1>
        <p>{t(`${variant}.body`)}</p>
      </section>
    </main>
  );
}
