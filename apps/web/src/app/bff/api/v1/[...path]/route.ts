import { problemAsPage } from "@/server/bff/problem-page";
import { proxyToApi } from "@/server/bff/proxy";
import { withRuntime } from "@/server/bff/route";

/**
 * BFF proxy (docs/09 §1): browser -> /bff/api/v1/* -> API /api/v1/* with the session's
 * access token and a short-lived service token (SEC-004). See src/server/bff/proxy.ts.
 * A refusal opened as a page of its own (a print view in a new tab) is shown as one (FR-DDA-186).
 */
export const dynamic = "force-dynamic";

const handler = withRuntime(async (request, runtime) =>
  problemAsPage(request, await proxyToApi(request, runtime), runtime.config.appBaseUrl.origin),
);

export const GET = handler;
export const POST = handler;
export const PUT = handler;
export const PATCH = handler;
export const DELETE = handler;
