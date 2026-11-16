import { RoomsScreen } from "@/features/exam-schedule/ExamsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("examSchedule.rooms.title"));

/** Wave F10 (FR-EXM-009, FR-EXM-010): the school's exam rooms. */
export default function ExamRoomsPage() {
  return <RoomsScreen />;
}
