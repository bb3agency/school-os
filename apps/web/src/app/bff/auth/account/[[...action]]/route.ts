import { handleAccount } from "@/server/auth/account";
import { withRuntime } from "@/server/bff/route";

/** "Your account" (FR-ACC-039): an allowlist of the API's own-account routes. */
export const dynamic = "force-dynamic";

const handler = withRuntime(handleAccount);

export const GET = handler;
export const POST = handler;
export const DELETE = handler;
