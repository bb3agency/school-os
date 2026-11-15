import { BeforeExamsScreen } from "@/features/fees/BeforeExamsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("fees.beforeExams.title"));

/** FR-FEE-143..159 (D89): fees due before an exam, prints and the polite reminder wave. */
export default function FeeBeforeExamsPage() {
  return <BeforeExamsScreen />;
}
