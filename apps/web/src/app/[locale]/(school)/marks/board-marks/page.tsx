import { BoardMarksScreen } from "@/features/board-marks/BoardMarksScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("boardMarks.title"));

/** FT-10 (FR-EXP-031..040): board internal-assessment pre-check and check sheets. */
export default function BoardMarksPage() {
  return <BoardMarksScreen />;
}
