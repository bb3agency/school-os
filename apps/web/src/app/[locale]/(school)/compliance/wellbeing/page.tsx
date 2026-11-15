import { WellbeingScreen } from "@/features/compliance/WellbeingScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("wellbeing.title"));

/** FR-WEL-002: the student wellbeing guidelines checklist (owner, principal, office, auditor). */
export default function WellbeingPage() {
  return <WellbeingScreen />;
}
