import { ReportCardsScreen } from "@/features/report-cards/ReportCardsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("reportCards.title"));

/** FT-03 / FT-04 (FR-MRK-047, FR-RC-008..FR-RC-022): results, remarks and report cards. */
export default function ReportCardsPage() {
  return <ReportCardsScreen />;
}
