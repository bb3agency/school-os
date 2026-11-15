import { CondonationsScreen } from "@/features/attendance-eligibility/CondonationsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("attendanceEligibility.registerTitle"));

/** FT-07 (FR-ATT-047..FR-ATT-055): the condonation request register. */
export default function CondonationsPage() {
  return <CondonationsScreen />;
}
