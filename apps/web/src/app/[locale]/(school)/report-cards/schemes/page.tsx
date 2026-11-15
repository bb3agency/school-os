import { SchemesScreen } from "@/features/report-cards/SchemesScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("reportCards.schemes.title"));

/** FT-03 (FR-MRK-041..FR-MRK-043, FR-MRK-048) and FT-04 settings (FR-RC-004, FR-RC-005). */
export default function AssessmentSchemesPage() {
  return <SchemesScreen />;
}
