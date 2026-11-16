import { TrainingsScreen } from "@/features/staff/TrainingsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("staffRegister.trainings.title"));

/** ADR-0067 (FR-STF-021): the staff training log. */
export default function StaffTrainingsPage() {
  return <TrainingsScreen />;
}
