import { BoardScreen } from "@/features/admissions/BoardScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("admissions.board.title"));

/** ADR-0061 (FR-ENQ-006): open enquiries by stage. */
export default function AdmissionsBoardPage() {
  return <BoardScreen />;
}
