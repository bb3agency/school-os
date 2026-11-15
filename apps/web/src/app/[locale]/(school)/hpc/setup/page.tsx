import { SetupScreen } from "@/features/hpc/SetupScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("hpc.settings.title"));

/** ADR-0066 (FR-HPC-003, FR-HPC-004, FR-HPC-031): the switch and the format per class. */
export default function HpcSetupPage() {
  return <SetupScreen />;
}
