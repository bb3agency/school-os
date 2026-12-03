import { handleSupportStart } from "@/server/auth/support";
import { withRuntime } from "@/server/bff/route";

/** Break-glass: this browser gets its secret and goes to the operator console (FR-ACC-086). */
export const dynamic = "force-dynamic";

export const GET = withRuntime(handleSupportStart);
