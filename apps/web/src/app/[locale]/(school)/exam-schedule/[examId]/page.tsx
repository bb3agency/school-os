import { notFound } from "next/navigation";
import { ScheduleScreen } from "@/features/exam-schedule/ScheduleScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("examSchedule.scheduleMeta"));

type Props = { params: Promise<{ locale: string; examId: string }> };

/** Wave F10 (FR-EXM-002..FR-EXM-031): one exam's date sheet, sessions and hall tickets. */
export default async function ExamSchedulePage({ params }: Props) {
  const { examId } = await params;
  if (!UUID_PATTERN.test(examId)) notFound();
  return <ScheduleScreen examId={examId} />;
}
