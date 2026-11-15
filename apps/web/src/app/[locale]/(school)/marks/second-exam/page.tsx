import { SecondExamScreen } from "@/features/board-marks/SecondExamScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("boardMarks.second.title"));

/** FT-10 (FR-EXP-041..047): CBSE Class X second board exam list. */
export default function SecondExamPage() {
  return <SecondExamScreen />;
}
