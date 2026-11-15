import { SeniorPrecheckScreen } from "@/features/senior-secondary/SeniorPrecheckScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("seniorSecondary.precheck.pageTitle"));

/** ADR-0071 (FR-SNR-031..035): the Class XI registration and Class XII LOC subject pre-check. */
export default function SeniorPrecheckPage() {
  return <SeniorPrecheckScreen />;
}
