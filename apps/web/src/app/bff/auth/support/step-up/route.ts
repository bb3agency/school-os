import { handleSupportStepUp } from "@/server/auth/support";
import { withRuntime } from "@/server/bff/route";

/** Step-up re-authentication of a support session (ADR-0023). */
export const dynamic = "force-dynamic";

export const GET = withRuntime(handleSupportStepUp);
