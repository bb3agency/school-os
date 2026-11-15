import { HpcScreen } from "@/features/hpc/HpcScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("hpc.title"));

/** ADR-0066 (FR-HPC-007..FR-HPC-030): key in progress card entries, generate and print. */
export default function HpcPage() {
  return <HpcScreen />;
}
