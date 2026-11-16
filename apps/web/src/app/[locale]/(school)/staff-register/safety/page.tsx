import { SafetyScreen } from "@/features/staff/SafetyScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("staffRegister.safety.title"));

/** ADR-0067 (FR-STF-017): staff verification status, who works with children without a check. */
export default function StaffSafetyPage() {
  return <SafetyScreen />;
}
