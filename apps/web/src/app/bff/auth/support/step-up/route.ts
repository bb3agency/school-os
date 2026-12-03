import { handleSupportStepUp } from "@/server/auth/support";
import { withRuntime } from "@/server/bff/route";

/** "Confirm it's you" in a support session: the hand-over again (FR-ACC-091). */
export const dynamic = "force-dynamic";

export const GET = withRuntime(handleSupportStepUp);
