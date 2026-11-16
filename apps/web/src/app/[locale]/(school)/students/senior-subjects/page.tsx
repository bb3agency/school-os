import { SeniorSubjectsScreen } from "@/features/senior-secondary/SeniorSubjectsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("seniorSecondary.grid.pageTitle"));

/** ADR-0071 (FR-SNR-018..023): each Class XI and XII student's stream and subjects in order. */
export default function SeniorSubjectsPage() {
  return <SeniorSubjectsScreen />;
}
