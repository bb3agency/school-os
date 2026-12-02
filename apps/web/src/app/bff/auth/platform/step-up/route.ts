import { handleStepUpPage } from "@/server/auth/handlers";
import { handleStepUp } from "@/server/auth/sign-in";
import { withRuntime } from "@/server/bff/route";

/** "Confirm it's you" for operators (SEC-005): POST from the dialog, GET leads to the whole page. */
export const dynamic = "force-dynamic";

export const GET = withRuntime((request, runtime) =>
  handleStepUpPage(request, runtime, "operator"),
);
export const POST = withRuntime((request, runtime) => handleStepUp(request, runtime, "operator"));
