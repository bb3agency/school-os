import { autopayStopFromForm } from "@/server/public/actions";
import { getPublicRuntime } from "@/server/public/runtime";

/**
 * POST /p/autopay-stop: "Stop UPI Autopay" from the Autopay page (ADR-0064; FR-FEE-191). A plain form post (parent cookie, CSRF token, public origin).
 */
export const dynamic = "force-dynamic";

export async function POST(request: Request): Promise<Response> {
  return autopayStopFromForm(await getPublicRuntime(), request);
}
