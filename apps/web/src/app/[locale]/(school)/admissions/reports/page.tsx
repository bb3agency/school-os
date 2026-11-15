import { ReportsScreen } from "@/features/admissions/ReportsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("admissions.reportsPage.title"));

/** ADR-0061 (FR-ENQ-032): admission counts for the owner and principal. */
export default function AdmissionsReportsPage() {
  return <ReportsScreen />;
}
