import { headers } from "next/headers";
import { notFound } from "next/navigation";
import { BusyLink, LinkFrame, type PageNotice } from "@/features/public/PublicPages";
import {
  AUTOPAY_ERRORS,
  PAY_ERRORS,
  type AutopayError,
  type PayError,
} from "@/server/public/actions";
import { getPublicRuntime } from "@/server/public/runtime";
import { loadLinkView } from "@/server/public/view";

/**
 * `/p/view`: the parent page for the link in the parent cookie (ADR-0046 decisions 2 and 6,
 * FR-PUB-008..010): notice, receipt, dues or opt-in. The API re-resolves the link on every
 * request and counts the view; a dead link is the uniform expired page with status 404. The
 * query carries only reason codes from the page's own forms (`pay`, `pdf`, `tax`, `saved`).
 */
export const dynamic = "force-dynamic";

function notice(query: Record<string, string | string[] | undefined>): PageNotice | null {
  const pay = query.pay;
  if (typeof pay === "string" && (PAY_ERRORS as readonly string[]).includes(pay)) {
    return { kind: "pay", error: pay as PayError };
  }
  // ADR-0064: back from /p/autopay or /p/autopay-stop.
  const autopay = query.autopay;
  if (autopay === "stopped") return { kind: "autopayStopped" };
  if (typeof autopay === "string" && (AUTOPAY_ERRORS as readonly string[]).includes(autopay)) {
    return { kind: "autopay", error: autopay as AutopayError };
  }
  if (query.pdf === "0") return { kind: "pdf" };
  if (query.pdf === "preparing") {
    // AZ-02 (WP-02): the wait the API asked for, in whole minutes (2..60); else "a minute".
    const wait =
      typeof query.wait === "string" && /^\d{1,2}$/.test(query.wait) ? Number(query.wait) : 0;
    return wait > 1 && wait <= 60
      ? { kind: "pdfPreparing", minutes: wait }
      : { kind: "pdfPreparing" };
  }
  // FM-06 (FR-FEE-058): back from /p/tax-certificate.
  if (query.tax === "0") return { kind: "tax" };
  if (query.tax === "preparing") return { kind: "taxPreparing" };
  if (query.saved === "1") return { kind: "saved", ok: true };
  if (query.saved === "0") return { kind: "saved", ok: false };
  return null;
}

export default async function ParentLinkPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const runtime = await getPublicRuntime();
  const view = await loadLinkView(runtime, new Headers(await headers()));
  if (view.state === "expired") notFound();
  if (view.state === "busy") return <BusyLink />;
  return (
    <LinkFrame envelope={view.envelope} csrf={view.csrf} notice={notice(await searchParams)} />
  );
}
