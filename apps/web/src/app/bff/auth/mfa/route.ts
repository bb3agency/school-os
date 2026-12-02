import { handleMfa } from "@/server/auth/sign-in";
import { withRuntime } from "@/server/bff/route";

/** The second step: a code from the app, or a recovery code (FR-ACC-033). */
export const dynamic = "force-dynamic";

export const POST = withRuntime(handleMfa);
