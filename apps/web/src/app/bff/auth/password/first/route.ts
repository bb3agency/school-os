import { handleFirstPassword } from "@/server/auth/sign-in";
import { withRuntime } from "@/server/bff/route";

/** Replace a one-time password (FR-ACC-035). */
export const dynamic = "force-dynamic";

export const POST = withRuntime(handleFirstPassword);
