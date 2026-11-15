import { SettingsScreen } from "@/features/admissions/SettingsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("admissions.settings.title"));

/** ADR-0061 (FR-ENQ-001, FR-ENQ-031): the desk's switch and seats per class. */
export default function AdmissionsSettingsPage() {
  return <SettingsScreen />;
}
