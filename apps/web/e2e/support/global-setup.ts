import { startStandIns } from "./stand-in";

/** E2E_STAND_IN=1: start the canned API; stop it after the run. */
export default async function globalSetup(): Promise<() => Promise<void>> {
  return startStandIns();
}
