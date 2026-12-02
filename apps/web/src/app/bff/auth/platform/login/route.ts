import { handleLogin } from "@/server/auth/handlers";
import { withRuntime } from "@/server/bff/route";

/** Every operator "sign in" link: on to /platform/sign-in (FR-PLT-028, FR-ACC-032). */
export const dynamic = "force-dynamic";

export const GET = withRuntime((request, runtime) => handleLogin(request, runtime, "operator"));
