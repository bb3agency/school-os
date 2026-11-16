import { ExamsScreen } from "@/features/exam-schedule/ExamsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("examSchedule.title"));

/** Wave F10 (ADR-0074; FR-EXM-002, FR-EXM-036): the year's exams and your duties. */
export default function ExamSchedulePage() {
  return <ExamsScreen />;
}
