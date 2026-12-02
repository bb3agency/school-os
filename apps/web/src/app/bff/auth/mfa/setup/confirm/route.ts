import { handleMfaSetupConfirm } from "@/server/auth/sign-in";
import { withRuntime } from "@/server/bff/route";

/** Two-step set-up: the first code; answers the recovery codes once. */
export const dynamic = "force-dynamic";

export const POST = withRuntime(handleMfaSetupConfirm);
