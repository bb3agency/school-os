import { handleSupportRedeem } from "@/server/auth/support";
import { withRuntime } from "@/server/bff/route";

/** Break-glass: a signed hand-over starts the support session, once (FR-ACC-087). */
export const dynamic = "force-dynamic";

export const POST = withRuntime(handleSupportRedeem);
